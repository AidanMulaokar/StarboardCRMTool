from __future__ import annotations
import json
import logging
import uuid
from pathlib import Path

from sqlalchemy.orm import Session
from sqlalchemy import delete, select

from api.db.session import DEFAULT_DB_URL, get_engine, get_session
from api.db.init_db import init_db
from .dates import thread_newest_date, to_iso
from .db import (
    get_or_create_country,
    get_or_create_province,
    get_or_create_company,
)

from api.models import (
    Contact,
    ContactSource,
    CoverageSource,
    EmailSource,
    VendorCoverage,
    ServiceType,
    Direction,
)

logger = logging.getLogger(__name__)


def _upsert_contact(session: Session, company_id: uuid.UUID, name: str, email: str, is_pricing_agent: bool) -> uuid.UUID:
    email = email.lower().strip()
    row = session.execute(
        select(Contact).where(Contact.company_id == company_id, Contact.email == email)
    ).scalar_one_or_none()
    if row:
        row.name = name
        row.is_pricing_agent = is_pricing_agent
        return row.id
    new_id = uuid.uuid4()
    session.add(Contact(
        id=new_id,
        company_id=company_id,
        name=name,
        email=email,
        is_pricing_agent=is_pricing_agent,
    ))
    return new_id


def _upsert_vendor_coverage(
    session: Session,
    vendor_id: uuid.UUID,
    service_type: str,
    country_id: uuid.UUID,
    province_id: uuid.UUID | None,
    direction: str,
    has_direct_rate: bool,
    rate_amount: float | None = None,
    rate_currency: str | None = None,
    rate_unit: str | None = None,
) -> uuid.UUID:
    q = select(VendorCoverage).where(
        VendorCoverage.vendor_id == vendor_id,
        VendorCoverage.service_type == ServiceType(service_type),
        VendorCoverage.country_id == country_id,
        VendorCoverage.direction == Direction(direction),
    )
    if province_id is None:
        q = q.where(VendorCoverage.province_id.is_(None))
    else:
        q = q.where(VendorCoverage.province_id == province_id)

    row = session.execute(q).scalar_one_or_none()
    if row:
        row.has_direct_rate = row.has_direct_rate or has_direct_rate
        # Authoritative: the aggregated value already reflects the validated,
        # first-concrete-rate-wins choice for this lane, so reconcile the row to it
        # (this also clears a previously-stored rate that validation now rejects).
        row.rate_amount = rate_amount
        row.rate_currency = rate_currency
        row.rate_unit = rate_unit
        return row.id
    new_id = uuid.uuid4()
    session.add(VendorCoverage(
        id=new_id,
        vendor_id=vendor_id,
        service_type=ServiceType(service_type),
        country_id=country_id,
        province_id=province_id,
        direction=Direction(direction),
        has_direct_rate=has_direct_rate,
        rate_amount=rate_amount,
        rate_currency=rate_currency,
        rate_unit=rate_unit,
    ))
    return new_id


# ── Provenance helpers ────────────────────────────────────────────────────────

def _build_email_sources(
    session: Session,
    corpus_dir: str | Path | None,
    job_id: str | None,
) -> dict[str, uuid.UUID]:
    """Upsert one email_source row per cleaned thread sidecar; return stem -> id."""
    stem_to_id: dict[str, uuid.UUID] = {}
    if not corpus_dir:
        return stem_to_id

    corpus = Path(corpus_dir)
    for json_path in sorted(corpus.glob("*.json")):
        if json_path.name == "participants.json" or json_path.name.startswith("."):
            continue  # skip the index + macOS AppleDouble (._*) sidecars
        try:
            meta = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        stem = Path(meta.get("file", json_path.name)).stem
        frm = meta.get("from") or {}
        # The cleaned top-level `date` header is empty in this corpus; derive the
        # thread's date from the newest `Sent:` line in the rendered body instead.
        email_date = meta.get("date") or None
        if not email_date:
            txt_path = corpus / f"{stem}.txt"
            if txt_path.exists():
                email_date = to_iso(thread_newest_date(txt_path.read_text(encoding="utf-8")))
        row = session.execute(
            select(EmailSource).where(EmailSource.thread_id == stem)
        ).scalar_one_or_none()
        if row:
            row.subject = meta.get("subject")
            row.email_date = email_date
            row.from_email = frm.get("email")
            row.from_name = frm.get("name")
            row.job_id = job_id
            stem_to_id[stem] = row.id
        else:
            new_id = uuid.uuid4()
            session.add(EmailSource(
                id=new_id,
                thread_id=stem,
                subject=meta.get("subject"),
                email_date=email_date,
                from_email=frm.get("email"),
                from_name=frm.get("name"),
                job_id=job_id,
            ))
            stem_to_id[stem] = new_id
    session.flush()
    logger.info("Stage 3: %d email_source rows", len(stem_to_id))
    return stem_to_id


def _load_appeared_in(corpus_dir: str | Path | None) -> dict[str, list[str]]:
    """email (lowercased) -> list of source thread stems, from participants.json."""
    if not corpus_dir:
        return {}
    p = Path(corpus_dir) / "participants.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, list[str]] = {}
    for person in data.get("people", []):
        email = (person.get("email") or "").lower().strip()
        if not email:
            continue
        out[email] = [Path(f).stem for f in person.get("appeared_in", [])]
    return out


def _link_sources(
    session: Session,
    link_model,
    fk_field: str,
    owner_id: uuid.UUID,
    stems: list[str],
    stem_to_id: dict[str, uuid.UUID],
) -> None:
    """Clear-then-add provenance links for one contact/coverage row."""
    source_ids = {stem_to_id[s] for s in stems if s in stem_to_id}
    if not source_ids:
        return
    session.execute(delete(link_model).where(getattr(link_model, fk_field) == owner_id))
    for sid in source_ids:
        session.add(link_model(**{fk_field: owner_id, "email_source_id": sid}))


# ── Entry points ──────────────────────────────────────────────────────────────

def run_stage3(
    companies: list[dict],
    coverage_rows: list[dict],
    db_url: str = DEFAULT_DB_URL,
    corpus_dir: str | Path | None = None,
    job_id: str | None = None,
) -> None:
    engine = get_engine(db_url)
    init_db(engine)

    with get_session(engine) as session:
        _upsert_all(session, companies, coverage_rows, corpus_dir, job_id)

    logger.info("Stage 3 complete")


def _upsert_all(
    session: Session,
    companies: list[dict],
    coverage_rows: list[dict],
    corpus_dir: str | Path | None = None,
    job_id: str | None = None,
) -> None:
    country_cache: dict[str, uuid.UUID] = {}
    province_cache: dict[tuple, uuid.UUID] = {}
    company_cache: dict[str, uuid.UUID] = {}

    # ── 0. Provenance sources ─────────────────────────────────────────────────
    stem_to_source = _build_email_sources(session, corpus_dir, job_id)
    appeared_in = _load_appeared_in(corpus_dir)

    # ── 1. Companies & contacts ───────────────────────────────────────────────
    # `companies` is already merged + deduped by canonical key in merge.py; map
    # each company_key to its row id so coverage can resolve its vendor.
    key_to_company_id: dict[str, uuid.UUID] = {}
    for company in companies:
        try:
            company_id = get_or_create_company(session, company["company_name"], company["entity_type"], company_cache)
            key_to_company_id[company["company_key"]] = company_id
            for contact in company.get("contacts", []):
                try:
                    contact_id = _upsert_contact(session, company_id, contact["name"], contact["email"], contact.get("is_pricing_agent", False))
                    stems = appeared_in.get((contact.get("email") or "").lower().strip(), [])
                    _link_sources(session, ContactSource, "contact_id", contact_id, stems, stem_to_source)
                except Exception as e:
                    logger.warning("Contact upsert failed %s: %s", contact.get("email"), e)
        except Exception as e:
            logger.error("Company upsert failed for %s: %s", company.get("company_name"), e)

    session.flush()
    logger.info("Stage 3: upserted %d companies", len(key_to_company_id))

    # ── 2. Vendor coverage ────────────────────────────────────────────────────
    logger.info("Stage 3: %d coverage rows to upsert", len(coverage_rows))

    inserted = skipped = 0
    for row in coverage_rows:
        company_key = row["company_key"]
        if company_key not in key_to_company_id:
            skipped += 1
            continue

        try:
            country_id = get_or_create_country(session, row["iso_code"], country_cache)
        except Exception as e:
            logger.warning("Country lookup failed %s: %s", row["iso_code"], e)
            skipped += 1
            continue

        province_id: uuid.UUID | None = None
        if row["province_code"]:
            try:
                province_id = get_or_create_province(session, country_id, row["iso_code"], row["province_code"], province_cache)
            except Exception as e:
                logger.warning("Province lookup failed %s/%s: %s", row["iso_code"], row["province_code"], e)

        try:
            with session.begin_nested():
                coverage_id = _upsert_vendor_coverage(
                    session,
                    vendor_id=key_to_company_id[company_key],
                    service_type=row["service_type"],
                    country_id=country_id,
                    province_id=province_id,
                    direction=row["direction"],
                    has_direct_rate=row["has_direct_rate"],
                    rate_amount=row.get("rate_amount"),
                    rate_currency=row.get("rate_currency"),
                    rate_unit=row.get("rate_unit"),
                )
                _link_sources(
                    session, CoverageSource, "vendor_coverage_id",
                    coverage_id, sorted(row.get("thread_ids", [])), stem_to_source,
                )
            inserted += 1
        except Exception as e:
            logger.warning("Coverage upsert failed %s %s %s: %s", company_key, row["service_type"], row["iso_code"], e)
            skipped += 1

    session.flush()
    logger.info("Stage 3: %d coverage rows inserted/updated, %d skipped", inserted, skipped)
