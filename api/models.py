"""SQLAlchemy 2.0 ORM models for the Starboard CRM database.

Usage:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from models import Base, Company, Contact, Country, Province, VendorCoverage

    engine = create_engine("postgresql+psycopg2://...")
    Base.metadata.create_all(engine)   # or apply schema.sql directly
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ── Enums ────────────────────────────────────────────────────────────────────

class EntityType(str, enum.Enum):
    Customer = "Customer"
    Vendor   = "Vendor"


class ServiceType(str, enum.Enum):
    OceanFCL = "Ocean FCL"
    OceanLCL = "Ocean LCL"
    Air      = "Air"
    Drayage  = "Drayage"
    Cartage  = "Cartage"


class Direction(str, enum.Enum):
    Export = "Export"
    Import = "Import"
    Both   = "Both"


# ── Tables ───────────────────────────────────────────────────────────────────

class Company(Base):
    __tablename__ = "company"
    __table_args__ = (Index("ix_company_canonical_name", "canonical_name"),)

    id:             Mapped[uuid.UUID]  = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    name:           Mapped[str]        = mapped_column(Text, nullable=False)
    # Deduplication key: name lowercased with punctuation/legal suffixes stripped.
    canonical_name: Mapped[str]        = mapped_column(Text, nullable=False, default="")
    entity_type:    Mapped[EntityType] = mapped_column(Enum(EntityType, name="entity_type"), nullable=False)
    created_at:     Mapped[datetime]   = mapped_column(server_default=func.now(), nullable=False)

    contacts: Mapped[list[Contact]]        = relationship(back_populates="company", cascade="all, delete-orphan")
    coverage: Mapped[list[VendorCoverage]] = relationship(back_populates="vendor",  cascade="all, delete-orphan")


class Contact(Base):
    __tablename__ = "contact"
    __table_args__ = (UniqueConstraint("company_id", "email"),)

    id:               Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    company_id:       Mapped[uuid.UUID] = mapped_column(ForeignKey("company.id", ondelete="CASCADE"), nullable=False)
    name:             Mapped[str]       = mapped_column(Text, nullable=False)
    email:            Mapped[str]       = mapped_column(Text, nullable=False)
    is_pricing_agent: Mapped[bool]      = mapped_column(Boolean, nullable=False, default=False)
    created_at:       Mapped[datetime]  = mapped_column(server_default=func.now(), nullable=False)
    updated_at:       Mapped[datetime]  = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    company: Mapped[Company]               = relationship(back_populates="contacts")
    sources: Mapped[list[ContactSource]]   = relationship(back_populates="contact", cascade="all, delete-orphan")


class Country(Base):
    __tablename__ = "country"

    id:                Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    iso_code:          Mapped[str]       = mapped_column(String(2), unique=True, nullable=False)
    name:              Mapped[str]       = mapped_column(Text, nullable=False)
    requires_province: Mapped[bool]      = mapped_column(Boolean, nullable=False, default=False)

    provinces: Mapped[list[Province]]      = relationship(back_populates="country", cascade="all, delete-orphan")
    coverage:  Mapped[list[VendorCoverage]] = relationship(back_populates="country")


class Province(Base):
    __tablename__ = "province"
    __table_args__ = (UniqueConstraint("country_id", "code"),)

    id:         Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    country_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("country.id", ondelete="CASCADE"), nullable=False)
    code:       Mapped[str]       = mapped_column(String(10), nullable=False)
    name:       Mapped[str]       = mapped_column(Text, nullable=False)

    country:  Mapped[Country]              = relationship(back_populates="provinces")
    coverage: Mapped[list[VendorCoverage]] = relationship(back_populates="province")


class VendorCoverage(Base):
    __tablename__ = "vendor_coverage"
    __table_args__ = (
        # province_id is nullable; PostgreSQL treats NULLs as distinct in a
        # standard UNIQUE constraint, so use two partial unique indexes instead.
        Index(
            "uq_vc_no_province",
            "vendor_id", "service_type", "country_id", "direction",
            unique=True,
            postgresql_where=text("province_id IS NULL"),
            sqlite_where=text("province_id IS NULL"),
        ),
        Index(
            "uq_vc_with_province",
            "vendor_id", "service_type", "country_id", "province_id", "direction",
            unique=True,
            postgresql_where=text("province_id IS NOT NULL"),
            sqlite_where=text("province_id IS NOT NULL"),
        ),
    )

    id:              Mapped[uuid.UUID]        = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    vendor_id:       Mapped[uuid.UUID]        = mapped_column(ForeignKey("company.id",  ondelete="CASCADE"), nullable=False)
    service_type:    Mapped[ServiceType]      = mapped_column(Enum(ServiceType, name="service_type"), nullable=False)
    country_id:      Mapped[uuid.UUID]        = mapped_column(ForeignKey("country.id"),  nullable=False)
    province_id:     Mapped[uuid.UUID | None] = mapped_column(ForeignKey("province.id"), nullable=True)
    direction:       Mapped[Direction]        = mapped_column(Enum(Direction, name="direction"), nullable=False)
    has_direct_rate: Mapped[bool]             = mapped_column(Boolean, nullable=False, default=False)
    rate_amount:     Mapped[float | None]     = mapped_column(Float, nullable=True)
    rate_currency:   Mapped[str | None]       = mapped_column(String(8), nullable=True)
    rate_unit:       Mapped[str | None]       = mapped_column(Text, nullable=True)
    created_at:      Mapped[datetime]         = mapped_column(server_default=func.now(), nullable=False)
    updated_at:      Mapped[datetime]         = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    vendor:   Mapped[Company]          = relationship(back_populates="coverage")
    country:  Mapped[Country]          = relationship(back_populates="coverage")
    province: Mapped[Province | None]  = relationship(back_populates="coverage")
    sources:  Mapped[list[CoverageSource]] = relationship(back_populates="coverage", cascade="all, delete-orphan")


# ── Provenance ────────────────────────────────────────────────────────────────
# Deterministic links (no AI) from CRM rows back to the source email threads they
# were extracted from. email_source is one row per cleaned thread; the two join
# tables associate contacts and coverage rows with those threads.

class EmailSource(Base):
    __tablename__ = "email_source"

    id:         Mapped[uuid.UUID]    = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    thread_id:  Mapped[str]          = mapped_column(Text, unique=True, nullable=False)  # cleaned-file stem, e.g. "0042"
    subject:    Mapped[str | None]   = mapped_column(Text, nullable=True)
    email_date: Mapped[str | None]   = mapped_column(Text, nullable=True)  # raw header date string
    from_email: Mapped[str | None]   = mapped_column(Text, nullable=True)
    from_name:  Mapped[str | None]   = mapped_column(Text, nullable=True)
    job_id:     Mapped[str | None]   = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime]     = mapped_column(server_default=func.now(), nullable=False)


class ContactSource(Base):
    __tablename__ = "contact_source"

    contact_id:       Mapped[uuid.UUID] = mapped_column(ForeignKey("contact.id", ondelete="CASCADE"), primary_key=True)
    email_source_id:  Mapped[uuid.UUID] = mapped_column(ForeignKey("email_source.id", ondelete="CASCADE"), primary_key=True)

    contact: Mapped[Contact]     = relationship(back_populates="sources")
    source:  Mapped[EmailSource] = relationship()


class CoverageSource(Base):
    __tablename__ = "coverage_source"

    vendor_coverage_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vendor_coverage.id", ondelete="CASCADE"), primary_key=True)
    email_source_id:    Mapped[uuid.UUID] = mapped_column(ForeignKey("email_source.id", ondelete="CASCADE"), primary_key=True)

    coverage: Mapped[VendorCoverage] = relationship(back_populates="sources")
    source:   Mapped[EmailSource]    = relationship()


class PipelineRun(Base):
    __tablename__ = "pipeline_run"

    id:          Mapped[str]            = mapped_column(String(36), primary_key=True)
    status:      Mapped[str]            = mapped_column(String(20), nullable=False, default="pending")
    stage:       Mapped[str | None]     = mapped_column(Text, nullable=True)
    log:         Mapped[str]            = mapped_column(Text, nullable=False, default="[]")
    metrics:     Mapped[str]            = mapped_column(Text, nullable=False, default="{}")
    corpus_path: Mapped[str | None]     = mapped_column(Text, nullable=True)
    created_at:  Mapped[datetime]       = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
