"""Deterministic merge of per-thread extractions into CRM-ready records.

No LLM runs here. The single-shot extractions (``extract.run_extraction``) are
independent per thread; this module reconciles them across threads using two
deterministic rules:

1. **Recency wins** — every datapoint carries the date of the message it came
   from (``as_of_date``, falling back to the thread's newest date). For a given
   field/lane the value with the latest date is kept (the user's example:
   ``$100/40HC`` on 2026-01-10 beats ``$100/20GP`` on 2025-11-20).
2. **Unit validation** — a rate whose unit contradicts the service's pricing
   basis is not considered (``validate_rate_for_service``).

Companies are keyed by their canonical name (``canonical_company_key`` — the same
key the DB upsert dedups on), so the same company seen on different domains or
under suffix/descriptor variants collapses into one record.
"""
from __future__ import annotations

import logging
import re
from datetime import date

from .dates import parse_email_date
from .extract import OPERATOR_DOMAIN
from api.etl.db import canonical_company_key

logger = logging.getLogger(__name__)

_MIN_DATE = date.min


# ── Rate-unit validation ──────────────────────────────────────────────────────
# A rate's unit must match the service's pricing basis, otherwise the number is
# almost certainly mis-attributed (e.g. a container rate bleeding onto a Cartage
# row when one vendor quotes several services in one thread). We classify the unit
# string and keep the rate only when the category is compatible — or when the unit
# is unrecognised (benefit of the doubt). A clear mismatch drops the concrete rate;
# has_direct_rate stays true so the UI still shows "Quoted".

_UNIT_PATTERNS: dict[str, re.Pattern] = {
    "container": re.compile(r"\b(20|40|45)\s*[''\"]?\s*(gp|dc|dv|sd|hc|hq|ho|oh|rf|re|ot|fr|st|tk|pw|nor|ft|foot|feet|reefer|high.?cube)\b|\b(20|40|45)\s*[''\"]?\s*/?\s*(20|40|45)?\s*(ft|foot|feet|')\b|\bcontainer\b|\bc[nt]+r\b|\bfcl\b|\bteu\b|\bfeu\b|\bbox\b", re.I),
    "volume":    re.compile(r"\bcbm\b|\bw\s*/?\s*m\b|\br\.?\s*t\.?\b|\bm3\b|\bcubic\b|(revenue|freight)\s*ton|\bton\b", re.I),
    "weight":    re.compile(r"\bkgs?\b|\bkilo|\bkgm\b|chargeable", re.I),
    "move":      re.compile(r"\bmove\b|\btrip\b|\bdrop\b|\bpull\b|round\s*trip", re.I),
    "local":     re.compile(r"\bshipment\b|\bpallet\b|\bskid\b|\bpkg\b|\bpackage\b|\bdelivery\b|\bstop\b|\bpickup\b|\bcarton\b|\bpiece\b", re.I),
    "doc":       re.compile(r"\bb/?l\b|\bawb\b|\bh?[mb]bl\b|document|customs|entry", re.I),
}

_ALLOWED_CATEGORIES: dict[str, set[str]] = {
    "Ocean FCL": {"container"},
    "Ocean LCL": {"volume"},
    "Air":       {"weight"},
    "Drayage":   {"container", "move"},
    "Cartage":   {"local", "move"},
}


def _classify_unit(unit: str) -> set[str]:
    return {cat for cat, pat in _UNIT_PATTERNS.items() if pat.search(unit)}


def validate_rate_for_service(
    service_type: str,
    amount: float | None,
    currency: str | None,
    unit: str | None,
) -> tuple[float | None, str | None, str | None]:
    """Keep a rate only when its unit is consistent with the service.

    Drops the concrete rate (returns all-None) on a clear cross-category mismatch.
    Unrecognised units are kept — we only reject when we can positively identify the
    unit as belonging to a different service's pricing basis.
    """
    if amount is None:
        return None, None, None
    if not unit:
        return amount, currency, unit  # nothing to contradict

    cats = _classify_unit(unit)
    if not cats:
        return amount, currency, unit  # unknown unit — benefit of the doubt

    allowed = _ALLOWED_CATEGORIES.get(service_type, set())
    if cats & allowed:
        return amount, currency, unit
    return None, None, None  # positively wrong unit for this service


# ── Merge ──────────────────────────────────────────────────────────────────────

def _as_of(value: str | None, fallback: str | None) -> date:
    """Resolve a datapoint's date for recency ranking (oldest possible if unknown)."""
    for s in (value, fallback):
        d = parse_email_date(s)
        if d is not None:
            return d
    return _MIN_DATE


def merge_extractions(results: list[dict]) -> tuple[list[dict], list[dict]]:
    """Collapse per-thread extractions into (companies, coverage_rows).

    companies:    [{company_key, company_name, entity_type, contacts:[...]}]
    coverage_rows:[{company_key, service_type, iso_code, province_code, direction,
                    has_direct_rate, rate_amount, rate_currency, rate_unit, thread_ids}]
    Both keyed by canonical company name so they line up at upsert time.
    """
    # Per company key: identity votes, contacts, coverage lanes.
    names: dict[str, dict[str, tuple[date, int]]] = {}     # key -> surface -> (latest_date, count)
    etypes: dict[str, tuple[date, str]] = {}               # key -> (latest non-skip date, type)
    contacts: dict[tuple[str, str], dict] = {}             # (key, email) -> contact record
    lanes: dict[tuple, dict] = {}                          # lane key -> aggregated row

    for result in results:
        thread_id = result.get("thread_id")
        thread_date = result.get("newest_date")
        for block in result.get("companies", []):
            etype = block.get("entity_type")
            if etype in (None, "Skip"):
                continue
            # Deterministically exclude the operator — the model is told to omit it
            # but does not do so reliably, and the operator must never be a CRM company.
            contact_domains = {
                e.split("@")[1]
                for c in block.get("contacts", [])
                if "@" in (e := (c.get("email") or "").lower().strip())
            }
            primary = (block.get("primary_domain") or "").lower().strip()
            if primary == OPERATOR_DOMAIN or (contact_domains and contact_domains <= {OPERATOR_DOMAIN}):
                continue
            name = (block.get("company_name") or "").strip()
            key = canonical_company_key(name) if name else ""
            if not key:
                continue

            # Identity: company_name surface frequency + recency; entity_type recency.
            block_date = _as_of(None, thread_date)
            surf = names.setdefault(key, {})
            prev = surf.get(name)
            surf[name] = (max(block_date, prev[0]) if prev else block_date,
                          (prev[1] + 1) if prev else 1)
            cur = etypes.get(key)
            # Vendor preferred over Customer on a date tie (coverage lives on vendors).
            if cur is None or block_date > cur[0] or (block_date == cur[0] and etype == "Vendor"):
                etypes[key] = (block_date, etype)

            # Contacts — newest as_of_date wins for name / is_pricing_agent.
            for c in block.get("contacts", []):
                email = (c.get("email") or "").lower().strip()
                if not email or "@" not in email:
                    continue
                if email.split("@")[1] == OPERATOR_DOMAIN:
                    continue  # operator people are not contacts of an external company
                d = _as_of(c.get("as_of_date"), thread_date)
                rec = contacts.get((key, email))
                if rec is None or d >= rec["_date"]:
                    contacts[(key, email)] = {
                        "name": c.get("name") or (rec["name"] if rec else email),
                        "email": email,
                        "is_pricing_agent": bool(c.get("is_pricing_agent")),
                        "_date": d,
                    }

            # Coverage lanes — validate, then newest valid rate wins; OR has_direct_rate.
            for lane in block.get("coverage", []):
                service = lane.get("service_type")
                iso = (lane.get("iso_code") or "").upper().strip()
                if not service or not iso:
                    continue
                prov = (lane.get("province_code") or "").upper().strip() or None
                direction = lane.get("direction")
                d = _as_of(lane.get("as_of_date"), thread_date)
                amount, currency, unit = validate_rate_for_service(
                    service, lane.get("rate_amount"), lane.get("rate_currency"), lane.get("rate_unit"),
                )
                lkey = (key, service, iso, prov, direction)
                entry = lanes.get(lkey)
                if entry is None:
                    entry = {
                        "company_key": key,
                        "service_type": service,
                        "iso_code": iso,
                        "province_code": prov,
                        "direction": direction,
                        "has_direct_rate": False,
                        "rate_amount": None,
                        "rate_currency": None,
                        "rate_unit": None,
                        "thread_ids": set(),
                        "_rate_date": _MIN_DATE,
                    }
                    lanes[lkey] = entry
                entry["has_direct_rate"] = entry["has_direct_rate"] or bool(lane.get("has_direct_rate"))
                if thread_id:
                    entry["thread_ids"].add(thread_id)
                # Keep the newest valid concrete rate for the lane.
                if amount is not None and d >= entry["_rate_date"]:
                    entry["rate_amount"] = amount
                    entry["rate_currency"] = currency
                    entry["rate_unit"] = unit
                    entry["_rate_date"] = d

    companies = []
    for key, surf in names.items():
        # Most frequent surface form, newest date as tiebreak.
        best = max(surf.items(), key=lambda kv: (kv[1][1], kv[1][0]))[0]
        company_contacts = [
            {"name": c["name"], "email": c["email"], "is_pricing_agent": c["is_pricing_agent"]}
            for (k, _), c in contacts.items() if k == key
        ]
        companies.append({
            "company_key": key,
            "company_name": best,
            "entity_type": etypes[key][1],
            "contacts": company_contacts,
        })

    coverage_rows = []
    for entry in lanes.values():
        # Only surface lanes that carry an actual quote — a vendor merely being
        # mentioned for a lane (no rate) is not added to the CRM.
        if not entry["has_direct_rate"]:
            continue
        coverage_rows.append({
            "company_key": entry["company_key"],
            "service_type": entry["service_type"],
            "iso_code": entry["iso_code"],
            "province_code": entry["province_code"],
            "direction": entry["direction"],
            "has_direct_rate": entry["has_direct_rate"],
            "rate_amount": entry["rate_amount"],
            "rate_currency": entry["rate_currency"],
            "rate_unit": entry["rate_unit"],
            "thread_ids": entry["thread_ids"],
        })

    logger.info("Merge: %d companies, %d coverage lanes", len(companies), len(coverage_rows))
    return companies, coverage_rows
