"""Single-shot, per-thread extraction.

Replaces the old dependent stages (stage1 entities, stage1.5 dedup, stage2
coverage). Each cleaned thread is turned into ONE self-contained LLM request
that returns company identity, contacts (with pricing-agent flags) and vendor
coverage + rates in a single :class:`ThreadExtraction`. No request depends on
another's output, so the work is trivially parallel today and drops straight
into the OpenAI Batch API later (one JSONL line per thread, custom_id =
thread_id). All cross-thread reconciliation happens deterministically in
``merge.py``; nothing here synthesises across requests.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from openai import AsyncOpenAI

from .dates import thread_newest_date, to_iso
from .schemas import ThreadExtraction
from .telemetry import TelemetryTracker

logger = logging.getLogger(__name__)

OPERATOR_DOMAIN = "dtsadvance.com"

MODEL_SIMPLE = "gpt-4.1-mini"
MODEL_COMPLEX = "gpt-4.1"
CJK_RE = re.compile(r"[　-鿿가-힯豈-﫿]")

MAX_BODY_CHARS = 6000

SYSTEM_PROMPT = """You are a data-extraction assistant for a freight forwarding CRM.
The operator of this CRM is a freight forwarder (its people use the operator domain).
Every OTHER company in an email thread is an external party — either a Customer
(ships goods / requests freight services) or a logistics Vendor (provides trucking,
ocean freight, air freight, drayage, customs, etc.).

From ONE email thread, extract every external company that appears, with its contacts
and — for vendors — the freight coverage it offers. Return one entry per external
company in `companies`. Do NOT create an entry for the operator itself.

The thread begins with a "Source:" line naming the file this thread came from.
Copy that filename verbatim into `source_file` so every result can be traced back
to its source document.

The messages in a thread are ordered NEWEST FIRST. Each message is preceded by a
"Sent:" date. For every contact and every coverage lane, set `as_of_date` to the date
of the most recent message that supports it, formatted as YYYY-MM-DD. If no date is
available, leave it null.

For each company:
1. company_name — the CANONICAL form so the same company always resolves to the same
   string:
   - Use the well-known brand/common name.
   - Do NOT append legal suffixes (AG, Inc, LLC, Ltd, Limited, GmbH, S.A., B.V., Co, Corp, Group).
   - Do NOT append generic descriptors (Logistics, Shipping, Freight, Forwarding, Transport,
     Cargo, Lines, International, Global, Services) unless inseparable from the brand.
   - Prefer the shortest unambiguous form, e.g. "Hapag-Lloyd" not "Hapag-Lloyd AG".
2. entity_type — "Customer", "Vendor", or "Skip". Use "Skip" for a personal/freemail
   address that is not a real company, a government domain, or anything unresolvable.
3. primary_domain — the email domain shared by this company's contacts.
4. contacts — every person from this company in the thread. is_pricing_agent is true for
   rates/pricing/quotations/tariff/RFQ roles (use the email prefix and name as signals).
5. coverage — ONLY for vendors: the freight services the vendor offers/quotes in this thread.

Service types and their pricing basis (use it to choose rate_unit):
- Ocean FCL: whole container (20GP, 40HC, 40HQ, 45HC). Rate PER CONTAINER → rate_unit the
  container type, e.g. "40HC".
- Ocean LCL: consolidated cargo. Rate PER cubic meter or weight/measure → rate_unit "CBM" or "W/M".
- Air: per kg of chargeable weight, often on a breakpoint scale (+45/+100/+300kg). rate_unit "kg".
- Drayage: short-haul trucking of a CONTAINER from a port/rail ramp. Rate PER container/move →
  rate_unit the container type or "move".
- Cartage: local pickup/delivery of loose or palletized freight. Rate PER shipment or pallet →
  rate_unit "shipment" or "pallet".

Coverage rules:
- service_type: only services the vendor actually offers/quotes in this thread.
- iso_code: 2-letter ISO country code for the country covered (e.g. "US", "CA", "CN", "VN").
  Emit one coverage lane per (service, country, direction).
- province_code: only for US states or Canadian provinces (e.g. "ON", "BC", "NY"); null otherwise.
- direction (from the operator's perspective): "Import" = cargo arriving into the operator's
  region, "Export" = leaving it, "Both" = both. Drayage and Cartage are almost always "Import".
- has_direct_rate: true only when an explicit numeric price/rate appears for this lane.
- rate_amount / rate_currency / rate_unit: when has_direct_rate is true, extract the quoted price:
  - rate_amount: numeric value only, no symbols/separators (e.g. 2500).
  - rate_currency: short code — "USD", "CNY", "EUR", "GBP". Infer "$"=USD, "¥/RMB"=CNY, "€"=EUR
    unless context says otherwise.
  - rate_unit: what the amount is charged per — the container/unit named next to the price.
  - If multiple rates appear for one lane, use the most representative all-in/base rate.
  - Leave all three null when has_direct_rate is false or no clean number is present.

If a thread contains no extractable external company, return an empty `companies` list."""


def _pick_model(thread_text: str) -> str:
    if len(thread_text) > 3000 or CJK_RE.search(thread_text):
        return MODEL_COMPLEX
    return MODEL_SIMPLE


def _external_participants(meta: dict) -> list[dict]:
    """Participants whose domain is not the operator (i.e. external parties)."""
    out: list[dict] = []
    for p in meta.get("participants", []):
        email = (p.get("email") or "").lower().strip()
        if "@" not in email:
            continue
        if email.split("@")[1] == OPERATOR_DOMAIN:
            continue
        out.append({"name": p.get("name") or "", "email": email})
    return out


def build_thread_units(corpus_dir: str | Path) -> list[dict]:
    """One unit per thread that has at least one external participant.

    Internal-only threads (operator talking to itself) are dropped. The returned
    list is fully determined up front — the basis for a future batch submission,
    where ``thread_id`` becomes each request's ``custom_id``.
    """
    corpus = Path(corpus_dir)
    units: list[dict] = []
    for json_path in sorted(corpus.glob("*.json")):
        if json_path.name == "participants.json" or json_path.name.startswith("."):
            continue  # skip the index + macOS AppleDouble (._*) sidecars
        try:
            meta = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        external = _external_participants(meta)
        if not external:
            continue  # internal-only thread
        thread_id = json_path.stem
        txt_path = corpus / f"{thread_id}.txt"
        if not txt_path.exists():
            continue
        # The uploaded file's name (e.g. "0001.eml") is the source identifier for
        # document matching; fall back to the cleaned thread's name if absent.
        source_file = meta.get("file") or txt_path.name
        units.append({
            "thread_id": thread_id,
            "external": external,
            "txt_path": txt_path,
            "source_file": source_file,
        })
    return units


def _build_user_message(participants: list[dict], thread_text: str, newest: str | None) -> str:
    roster = "\n".join(f"  - {p['name'] or '(unknown)'} <{p['email']}>" for p in participants)
    header = [
        f"Most recent message date: {newest or 'unknown'}",
        "External participants (operator participants omitted):",
        roster,
        "",
        "--- THREAD (newest message first) ---",
        thread_text[:MAX_BODY_CHARS],
    ]
    return "\n".join(header)


async def _extract_one(
    client: AsyncOpenAI,
    unit: dict,
    semaphore: asyncio.Semaphore,
    tracker: TelemetryTracker,
    retried: bool = False,
) -> dict:
    thread_id = unit["thread_id"]
    thread_text = unit["txt_path"].read_text(encoding="utf-8")
    newest = to_iso(thread_newest_date(thread_text))
    model = _pick_model(thread_text)
    user_msg = _build_user_message(unit["external"], thread_text, newest)

    async with semaphore:
        t0 = time.monotonic()
        try:
            response = await client.beta.chat.completions.parse(
                model=model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg},
                ],
                response_format=ThreadExtraction,
                temperature=0,
            )
            tracker.record(model, response.usage, time.monotonic() - t0,
                           input_chars=len(SYSTEM_PROMPT) + len(user_msg))
            extraction: ThreadExtraction = response.choices[0].message.parsed
            # The source filename is known deterministically; prefer it over the
            # model's echo so document matching never depends on the LLM.
            return {
                "thread_id": thread_id,
                "source_file": unit.get("source_file") or extraction.source_file,
                "newest_date": newest,
                "companies": [c.model_dump() for c in extraction.companies],
            }
        except Exception as e:
            if not retried:
                logger.warning("Retrying thread %s after error: %s", thread_id, e)
                await asyncio.sleep(2)
                return await _extract_one(client, unit, semaphore, tracker, retried=True)
            logger.error("Failed thread %s: %s", thread_id, e)
            return {"thread_id": thread_id, "source_file": unit.get("source_file"),
                    "newest_date": newest, "companies": [], "error": str(e)}


async def run_extraction(
    corpus_dir: str | Path,
    checkpoint_path: str | Path,
    client: AsyncOpenAI,
    tracker: TelemetryTracker,
    resume: bool = False,
    limit: int | None = None,
) -> list[dict]:
    """Extract every thread in parallel. Returns a list of per-thread results."""
    from .checkpoints import load_checkpoint, save_checkpoint

    existing = load_checkpoint(checkpoint_path) if resume else None
    results: dict[str, dict] = {r["thread_id"]: r for r in (existing or {}).get("results", [])}

    units = build_thread_units(corpus_dir)
    if limit is not None:
        units = units[:limit]
    pending = [u for u in units if u["thread_id"] not in results]
    logger.info("Extraction: %d threads (%d external), %d to process",
                len(units), len(units), len(pending))

    semaphore = asyncio.Semaphore(20)
    tasks = [_extract_one(client, u, semaphore, tracker) for u in pending]

    completed = 0
    for coro in asyncio.as_completed(tasks):
        result = await coro
        results[result["thread_id"]] = result
        completed += 1
        if completed % 50 == 0:
            save_checkpoint(checkpoint_path, {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "results": list(results.values()),
            })
            logger.info("Extraction: %d/%d threads done", completed, len(pending))

    save_checkpoint(checkpoint_path, {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "results": list(results.values()),
    })
    logger.info("Extraction complete: %d thread results", len(results))
    return list(results.values())
