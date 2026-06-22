"""Starboard CRM — Flask REST API."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from flask import Flask, jsonify, request
from flask_cors import CORS
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.db.session import get_engine, get_session
from api.db.init_db import init_db
from api.models import (
    Company,
    Contact,
    ContactSource,
    Country,
    CoverageSource,
    EmailSource,
    EntityType,
    Province,
    VendorCoverage,
)
from api.pipeline import JOBS_DIR, run_pipeline_job

# ── DB setup ──────────────────────────────────────────────────────────────────

DB_URL = os.environ.get("DATABASE_URL", f"sqlite:///{PROJECT_ROOT}/starboard_crm.db")
_raw_path = DB_URL.replace("sqlite:///", "")
DB_PATH: str = (
    str(PROJECT_ROOT / _raw_path[2:]) if _raw_path.startswith("./") else _raw_path
)

engine = get_engine(DB_URL)
init_db(engine)  # creates all SQLAlchemy-managed tables
JOBS_DIR.mkdir(parents=True, exist_ok=True)

# pipeline_run is managed via raw sqlite3 to avoid cross-thread SQLAlchemy issues
def _ensure_run_table() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pipeline_run (
            id          TEXT PRIMARY KEY,
            status      TEXT NOT NULL DEFAULT 'pending',
            stage       TEXT,
            log         TEXT NOT NULL DEFAULT '[]',
            metrics     TEXT NOT NULL DEFAULT '{}',
            corpus_path TEXT,
            created_at  TEXT NOT NULL,
            finished_at TEXT
        )
    """)
    # Additive migration for DBs created before the metrics column existed.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(pipeline_run)").fetchall()}
    if "metrics" not in cols:
        conn.execute("ALTER TABLE pipeline_run ADD COLUMN metrics TEXT NOT NULL DEFAULT '{}'")
    conn.commit()
    conn.close()

_ensure_run_table()

# ── App ───────────────────────────────────────────────────────────────────────

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}})


# ── Upload ────────────────────────────────────────────────────────────────────

@app.post("/api/upload")
def upload():
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "No file provided"}), 400
    if not (f.filename or "").endswith(".zip"):
        return jsonify({"error": "Expected a .zip file containing .eml files"}), 400

    job_id = str(uuid.uuid4())
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True)
    zip_path = job_dir / "corpus.zip"
    f.save(str(zip_path))

    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO pipeline_run (id, status, stage, log, corpus_path, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (job_id, "pending", "Queued", "[]", str(zip_path), datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    conn.close()

    threading.Thread(
        target=run_pipeline_job,
        args=(job_id, str(zip_path), DB_URL),
        daemon=True,
    ).start()

    return jsonify({"job_id": job_id}), 202


# ── Jobs ──────────────────────────────────────────────────────────────────────

@app.get("/api/jobs")
def list_jobs():
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        "SELECT id, status, stage, created_at, finished_at FROM pipeline_run ORDER BY created_at DESC"
    ).fetchall()
    conn.close()
    return jsonify(
        [{"id": r[0], "status": r[1], "stage": r[2], "created_at": r[3], "finished_at": r[4]} for r in rows]
    )


@app.get("/api/jobs/<job_id>")
def get_job(job_id: str):
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute(
        "SELECT id, status, stage, log, metrics, created_at, finished_at FROM pipeline_run WHERE id = ?",
        (job_id,),
    ).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "Not found"}), 404
    return jsonify({
        "id": row[0],
        "status": row[1],
        "stage": row[2],
        "log": json.loads(row[3]),
        "metrics": json.loads(row[4] or "{}"),
        "created_at": row[5],
        "finished_at": row[6],
    })


# ── Stats ─────────────────────────────────────────────────────────────────────

@app.get("/api/stats")
def stats():
    with get_session(engine) as session:
        total     = session.execute(select(func.count(Company.id))).scalar_one()
        vendors   = session.execute(select(func.count(Company.id)).where(Company.entity_type == EntityType.Vendor)).scalar_one()
        customers = session.execute(select(func.count(Company.id)).where(Company.entity_type == EntityType.Customer)).scalar_one()
        contacts  = session.execute(select(func.count(Contact.id))).scalar_one()
        coverage  = session.execute(select(func.count(VendorCoverage.id))).scalar_one()
    return jsonify({
        "companies": total,
        "vendors": vendors,
        "customers": customers,
        "contacts": contacts,
        "coverage_rows": coverage,
    })


# ── Companies ─────────────────────────────────────────────────────────────────

@app.get("/api/companies")
def list_companies():
    entity_type = request.args.get("entity_type")
    with get_session(engine) as session:
        q = select(Company).order_by(Company.name)
        if entity_type:
            q = q.where(Company.entity_type == EntityType(entity_type))
        companies = session.execute(q).scalars().all()
        return jsonify([
            {
                "id": str(c.id),
                "name": c.name,
                "entity_type": c.entity_type.value,
                "contact_count": len(c.contacts),
                "coverage_count": len(c.coverage) if c.entity_type == EntityType.Vendor else 0,
                "created_at": c.created_at.isoformat(),
            }
            for c in companies
        ])


@app.get("/api/companies/<company_id>")
def get_company(company_id: str):
    try:
        cid = uuid.UUID(company_id)
    except ValueError:
        return jsonify({"error": "Invalid company id"}), 400
    with get_session(engine) as session:
        company = session.execute(
            select(Company).where(Company.id == cid)
        ).scalar_one_or_none()
        if not company:
            return jsonify({"error": "Not found"}), 404

        contacts_data = [
            {
                "id": str(c.id),
                "name": c.name,
                "email": c.email,
                "is_pricing_agent": c.is_pricing_agent,
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
            for c in company.contacts
        ]

        coverage_data: list[dict] = []
        if company.entity_type == EntityType.Vendor:
            for vc in company.coverage:
                country = session.get(Country, vc.country_id)
                province = session.get(Province, vc.province_id) if vc.province_id else None
                coverage_data.append({
                    "id": str(vc.id),
                    "service_type": vc.service_type.value,
                    "country": country.name if country else None,
                    "country_code": country.iso_code if country else None,
                    "province": province.name if province else None,
                    "province_code": province.code if province else None,
                    "direction": vc.direction.value,
                    "has_direct_rate": vc.has_direct_rate,
                    "rate_amount": vc.rate_amount,
                    "rate_currency": vc.rate_currency,
                    "rate_unit": vc.rate_unit,
                    "updated_at": vc.updated_at.isoformat() if vc.updated_at else None,
                })

        return jsonify({
            "id": str(company.id),
            "name": company.name,
            "entity_type": company.entity_type.value,
            "created_at": company.created_at.isoformat(),
            "contacts": contacts_data,
            "coverage": coverage_data,
        })


# ── Contacts ──────────────────────────────────────────────────────────────────

@app.get("/api/contacts")
def list_contacts():
    search = (request.args.get("q") or "").strip().lower()
    with get_session(engine) as session:
        rows = session.execute(
            select(Contact, Company.name.label("company_name"), Company.entity_type)
            .join(Company, Contact.company_id == Company.id)
            .order_by(Company.name, Contact.name)
        ).all()
        result = [
            {
                "id": str(r.Contact.id),
                "name": r.Contact.name,
                "email": r.Contact.email,
                "is_pricing_agent": r.Contact.is_pricing_agent,
                "company_id": str(r.Contact.company_id),
                "company_name": r.company_name,
                "entity_type": r.entity_type.value,
                "updated_at": r.Contact.updated_at.isoformat() if r.Contact.updated_at else None,
            }
            for r in rows
        ]
        if search:
            result = [
                c for c in result
                if search in c["name"].lower()
                or search in c["email"].lower()
                or search in c["company_name"].lower()
            ]
        return jsonify(result)


# ── Provenance / sources ───────────────────────────────────────────────────────

def _sources_for(session: Session, link_model, fk_field: str, owner_id: uuid.UUID) -> list[dict]:
    rows = session.execute(
        select(EmailSource)
        .join(link_model, link_model.email_source_id == EmailSource.id)
        .where(getattr(link_model, fk_field) == owner_id)
        .order_by(EmailSource.email_date)
    ).scalars().all()
    return [
        {
            "thread_id": s.thread_id,
            "subject": s.subject,
            "date": s.email_date,
            "from_name": s.from_name,
            "from_email": s.from_email,
        }
        for s in rows
    ]


@app.get("/api/contacts/<contact_id>/sources")
def contact_sources(contact_id: str):
    try:
        cid = uuid.UUID(contact_id)
    except ValueError:
        return jsonify({"error": "Invalid contact id"}), 400
    with get_session(engine) as session:
        return jsonify(_sources_for(session, ContactSource, "contact_id", cid))


# ── Coverage ──────────────────────────────────────────────────────────────────

@app.get("/api/coverage")
def list_coverage():
    service_type  = request.args.get("service_type")
    country_code  = request.args.get("country")
    vendor_id     = request.args.get("vendor_id")

    with get_session(engine) as session:
        q = (
            select(
                VendorCoverage,
                Company.name.label("vendor_name"),
                Country.name.label("country_name"),
                Country.iso_code,
                Province.name.label("province_name"),
                Province.code.label("province_code"),
            )
            .join(Company, VendorCoverage.vendor_id == Company.id)
            .join(Country, VendorCoverage.country_id == Country.id)
            .outerjoin(Province, VendorCoverage.province_id == Province.id)
            .order_by(Company.name, VendorCoverage.service_type)
        )
        if service_type:
            q = q.where(VendorCoverage.service_type == service_type)
        if country_code:
            q = q.where(Country.iso_code == country_code.upper())
        if vendor_id:
            try:
                q = q.where(VendorCoverage.vendor_id == uuid.UUID(vendor_id))
            except ValueError:
                return jsonify({"error": "Invalid vendor id"}), 400

        return jsonify([
            {
                "id": str(r.VendorCoverage.id),
                "vendor_id": str(r.VendorCoverage.vendor_id),
                "vendor_name": r.vendor_name,
                "service_type": r.VendorCoverage.service_type.value,
                "country": r.country_name,
                "country_code": r.iso_code,
                "province": r.province_name,
                "province_code": r.province_code,
                "direction": r.VendorCoverage.direction.value,
                "has_direct_rate": r.VendorCoverage.has_direct_rate,
                "rate_amount": r.VendorCoverage.rate_amount,
                "rate_currency": r.VendorCoverage.rate_currency,
                "rate_unit": r.VendorCoverage.rate_unit,
                "updated_at": r.VendorCoverage.updated_at.isoformat() if r.VendorCoverage.updated_at else None,
            }
            for r in session.execute(q).all()
        ])


@app.get("/api/coverage/<coverage_id>/sources")
def coverage_sources(coverage_id: str):
    try:
        vid = uuid.UUID(coverage_id)
    except ValueError:
        return jsonify({"error": "Invalid coverage id"}), 400
    with get_session(engine) as session:
        return jsonify(_sources_for(session, CoverageSource, "vendor_coverage_id", vid))


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=8000, threaded=True)
