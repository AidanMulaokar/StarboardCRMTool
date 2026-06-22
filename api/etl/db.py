"""ETL domain helpers: get-or-create entities and name canonicalization.

Connection/session management and schema startup live in ``api.db`` — this
module only contains upsert logic the pipeline stages run against an
already-open session.
"""
from __future__ import annotations
import re
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from api.models import Company, Country, Province, EntityType

# ── US states + Canadian provinces/territories ────────────────────────────────

US_STATES: dict[str, str] = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}

CA_PROVINCES: dict[str, str] = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba",
    "NB": "New Brunswick", "NL": "Newfoundland and Labrador",
    "NS": "Nova Scotia", "NT": "Northwest Territories", "NU": "Nunavut",
    "ON": "Ontario", "PE": "Prince Edward Island", "QC": "Quebec",
    "SK": "Saskatchewan", "YT": "Yukon",
}

PROVINCE_NAMES: dict[str, dict[str, str]] = {"US": US_STATES, "CA": CA_PROVINCES}


def get_or_create_country(session: Session, iso_code: str, cache: dict[str, uuid.UUID]) -> uuid.UUID:
    iso_code = iso_code.upper()
    if iso_code in cache:
        return cache[iso_code]

    row = session.execute(select(Country.id).where(Country.iso_code == iso_code)).scalar_one_or_none()
    if row:
        cache[iso_code] = row
        return row

    try:
        import pycountry
        country_obj = pycountry.countries.get(alpha_2=iso_code)
        name = country_obj.name if country_obj else iso_code
    except ImportError:
        name = iso_code

    requires_province = iso_code in ("US", "CA")
    new_country = Country(
        id=uuid.uuid4(),
        iso_code=iso_code,
        name=name,
        requires_province=requires_province,
    )
    session.add(new_country)
    session.flush()
    cache[iso_code] = new_country.id
    return new_country.id


def get_or_create_province(
    session: Session,
    country_id: uuid.UUID,
    iso_code: str,
    province_code: str,
    cache: dict[tuple, uuid.UUID],
) -> uuid.UUID:
    key = (iso_code.upper(), province_code.upper())
    if key in cache:
        return cache[key]

    row = session.execute(
        select(Province.id).where(Province.country_id == country_id, Province.code == province_code.upper())
    ).scalar_one_or_none()
    if row:
        cache[key] = row
        return row

    province_map = PROVINCE_NAMES.get(iso_code.upper(), {})
    name = province_map.get(province_code.upper(), province_code.upper())

    new_province = Province(
        id=uuid.uuid4(),
        country_id=country_id,
        code=province_code.upper(),
        name=name,
    )
    session.add(new_province)
    session.flush()
    cache[key] = new_province.id
    return new_province.id


# Legal-entity suffixes are stripped for deduplication so "Hapag-Lloyd" and
# "Hapag-Lloyd AG" collapse to one company.
_LEGAL_SUFFIXES = {
    "inc", "incorporated", "llc", "ltd", "limited", "co", "corp", "corporation",
    "company", "gmbh", "ag", "sa", "sas", "srl", "bv", "nv", "plc", "pty", "spa",
    "kg", "oy", "ab", "as", "aps", "kk", "pte", "llp", "lp",
}

# Generic industry descriptors. With the LLM dedup pass removed, we strip these
# deterministically so "HIYA" and "HIYA Logistics" collapse. Only dropped when at
# least one non-descriptor token remains, so a company literally named "Logistics"
# (or "Global Shipping") is never reduced to an empty key.
_GENERIC_DESCRIPTORS = {
    "logistics", "shipping", "freight", "forwarding", "forwarders", "transport",
    "transportation", "cargo", "lines", "line", "international", "intl", "global",
    "services", "service", "group", "worldwide", "express", "trucking", "trans",
}


def canonical_company_key(name: str) -> str:
    """Lowercase, strip punctuation, drop legal suffixes + generic descriptors for dedup."""
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    tokens = cleaned.split()
    while tokens and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    # Drop generic descriptors anywhere, but keep at least one distinctive token.
    core = [t for t in tokens if t not in _GENERIC_DESCRIPTORS]
    if core:
        tokens = core
    key = " ".join(tokens).strip()
    return key or name.strip().lower()


def get_or_create_company(
    session: Session,
    name: str,
    entity_type: str,
    cache: dict[str, uuid.UUID],
) -> uuid.UUID:
    key = canonical_company_key(name)
    if key in cache:
        return cache[key]

    row = session.execute(
        select(Company.id).where(Company.canonical_name == key)
    ).scalar_one_or_none()
    if row:
        cache[key] = row
        return row

    new_company = Company(
        id=uuid.uuid4(),
        name=name.strip(),
        canonical_name=key,
        entity_type=EntityType(entity_type),
    )
    session.add(new_company)
    session.flush()
    cache[key] = new_company.id
    return new_company.id


def upsert_contact(
    session: Session,
    company_id: uuid.UUID,
    name: str,
    email: str,
    is_pricing_agent: bool,
) -> None:
    session.execute(
        text("""
            INSERT INTO contact (id, company_id, name, email, is_pricing_agent)
            VALUES (:id, :company_id, :name, :email, :ipa)
            ON CONFLICT (company_id, email) DO UPDATE
              SET name = EXCLUDED.name,
                  is_pricing_agent = EXCLUDED.is_pricing_agent
        """),
        {
            "id": str(uuid.uuid4()),
            "company_id": str(company_id),
            "name": name,
            "email": email.lower().strip(),
            "ipa": is_pricing_agent,
        },
    )
