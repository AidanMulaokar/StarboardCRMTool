from __future__ import annotations
from typing import Literal
from pydantic import BaseModel

# One self-contained extraction per email thread. A single request yields
# everything the CRM needs — company identity, contacts, and vendor coverage +
# rates — so no second LLM stage is required (batch-friendly). Every datapoint
# carries ``as_of_date`` (the ``Sent:`` date of the message it came from) so the
# deterministic merge can keep the most up-to-date value per field.

ServiceType = Literal["Ocean FCL", "Ocean LCL", "Air", "Drayage", "Cartage"]
Direction = Literal["Export", "Import", "Both"]


class ContactBlock(BaseModel):
    name: str
    email: str
    is_pricing_agent: bool
    as_of_date: str | None = None      # ISO date (YYYY-MM-DD) of the supporting message


class CoverageLane(BaseModel):
    service_type: ServiceType
    iso_code: str
    province_code: str | None = None   # only for US states / CA provinces
    direction: Direction
    has_direct_rate: bool
    # Populated only when has_direct_rate is true and an explicit number appears.
    rate_amount: float | None = None
    rate_currency: str | None = None   # ISO-ish code, e.g. "USD", "CNY", "EUR"
    rate_unit: str | None = None       # what the amount is per, e.g. "40HC", "kg", "CBM"
    as_of_date: str | None = None      # ISO date (YYYY-MM-DD) of the message the rate came from


class CompanyBlock(BaseModel):
    company_name: str
    entity_type: Literal["Customer", "Vendor", "Skip"]
    primary_domain: str                # main email domain — merge anchor hint
    contacts: list[ContactBlock]
    coverage: list[CoverageLane]       # only meaningful when entity_type == "Vendor"


class ThreadExtraction(BaseModel):
    # The source document this extraction came from — echoed back from the
    # thread's "Source:" line so every result can be matched to its file.
    source_file: str | None = None
    companies: list[CompanyBlock]
