-- ============================================================
-- Starboard CRM — PostgreSQL Schema
-- ============================================================

-- ENUMS -------------------------------------------------------

CREATE TYPE entity_type AS ENUM ('Customer', 'Vendor');

CREATE TYPE service_type AS ENUM (
    'Ocean FCL',
    'Ocean LCL',
    'Air',
    'Drayage',
    'Cartage'
);

CREATE TYPE direction AS ENUM ('Export', 'Import', 'Both');

-- TABLES ------------------------------------------------------

CREATE TABLE company (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT        NOT NULL,
    entity_type entity_type NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Every person seen in any email thread, linked to a company.
CREATE TABLE contact (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id       UUID        NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    name             TEXT        NOT NULL,
    email            TEXT        NOT NULL,
    is_pricing_agent BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, email)
);

-- Reference table; upsert on iso_code to avoid duplicates across ingestion runs.
CREATE TABLE country (
    id                UUID    PRIMARY KEY DEFAULT gen_random_uuid(),
    iso_code          CHAR(2) NOT NULL UNIQUE,   -- ISO 3166-1 alpha-2
    name              TEXT    NOT NULL,
    requires_province BOOLEAN NOT NULL DEFAULT FALSE
);

-- Only populated for countries where requires_province = TRUE (US, CA).
CREATE TABLE province (
    id         UUID    PRIMARY KEY DEFAULT gen_random_uuid(),
    country_id UUID    NOT NULL REFERENCES country(id) ON DELETE CASCADE,
    code       TEXT    NOT NULL,                 -- e.g. 'NY', 'ON', 'BC'
    name       TEXT    NOT NULL,
    UNIQUE (country_id, code)
);

-- One row per (vendor, service, country, direction) combination.
-- province_id is NULL for countries other than US/CA.
CREATE TABLE vendor_coverage (
    id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    vendor_id       UUID         NOT NULL REFERENCES company(id) ON DELETE CASCADE,
    service_type    service_type NOT NULL,
    country_id      UUID         NOT NULL REFERENCES country(id),
    province_id     UUID         REFERENCES province(id),
    direction       direction    NOT NULL,
    has_direct_rate BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- PROVENANCE --------------------------------------------------
-- Deterministic links (no AI) from CRM rows to the source email threads.

-- One row per cleaned email thread.
CREATE TABLE email_source (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id  TEXT NOT NULL UNIQUE,   -- cleaned-file stem, e.g. '0042'
    subject    TEXT,
    email_date TEXT,                    -- raw header date string
    from_email TEXT,
    from_name  TEXT,
    job_id     TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE contact_source (
    contact_id      UUID NOT NULL REFERENCES contact(id)      ON DELETE CASCADE,
    email_source_id UUID NOT NULL REFERENCES email_source(id) ON DELETE CASCADE,
    PRIMARY KEY (contact_id, email_source_id)
);

CREATE TABLE coverage_source (
    vendor_coverage_id UUID NOT NULL REFERENCES vendor_coverage(id) ON DELETE CASCADE,
    email_source_id    UUID NOT NULL REFERENCES email_source(id)    ON DELETE CASCADE,
    PRIMARY KEY (vendor_coverage_id, email_source_id)
);

-- UNIQUENESS --------------------------------------------------
-- province_id is nullable; PostgreSQL treats NULLs as distinct in a standard
-- UNIQUE constraint, so two partial indexes handle the two cases cleanly.

-- Country-level coverage (no province).
CREATE UNIQUE INDEX uq_vc_no_province
    ON vendor_coverage (vendor_id, service_type, country_id, direction)
    WHERE province_id IS NULL;

-- Province-level coverage (US / Canada).
CREATE UNIQUE INDEX uq_vc_with_province
    ON vendor_coverage (vendor_id, service_type, country_id, province_id, direction)
    WHERE province_id IS NOT NULL;

-- SUPPORTING INDICES ------------------------------------------

CREATE INDEX idx_contact_company      ON contact        (company_id);
CREATE INDEX idx_contact_email        ON contact        (email);
CREATE INDEX idx_contact_pricing      ON contact        (is_pricing_agent) WHERE is_pricing_agent = TRUE;
CREATE INDEX idx_province_country     ON province       (country_id);
CREATE INDEX idx_vc_vendor            ON vendor_coverage (vendor_id);
CREATE INDEX idx_vc_country           ON vendor_coverage (country_id);
CREATE INDEX idx_vc_service           ON vendor_coverage (service_type);
CREATE INDEX idx_contact_source_src   ON contact_source  (email_source_id);
CREATE INDEX idx_coverage_source_src  ON coverage_source (email_source_id);

-- SEED: pre-populate US and Canada so agents can upsert provinces immediately.

INSERT INTO country (iso_code, name, requires_province) VALUES
    ('US', 'United States', TRUE),
    ('CA', 'Canada',        TRUE)
ON CONFLICT (iso_code) DO NOTHING;
