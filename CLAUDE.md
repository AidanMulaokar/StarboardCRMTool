# Starboard CRM Tool

AI-assisted freight-forwarding CRM. Ingests email threads via an LLM ETL pipeline and surfaces structured company/contact/vendor-coverage data.

## Project layout

```
StarboardCRMTool/
  start.sh          # One command: init DB + start backend + start frontend
  api/              # Backend — clean, self-contained API package
    server.py       # Flask REST API (http://localhost:8000)
    pipeline.py     # Background upload→ETL job runner
    models.py       # SQLAlchemy ORM (Company, Contact, Country, Province, VendorCoverage)
    clean_emails.py # .eml corpus → LLM-ready text + metadata
    db/             # Database startup (separate from API + ETL logic)
      session.py    # Engine + session helpers (connection plumbing only)
      init_db.py    # Schema create + migrations; `python -m api.db.init_db`
      schema.sql    # PostgreSQL DDL (reference schema)
    etl/            # OpenAI-powered entity/coverage extraction stages
    jobs/           # Per-upload job output (gitignored)
  starboard_crm.db  # Local SQLite dev database
  frontend/         # Next.js 14 App Router UI (http://localhost:3000)
  docs/             # Agent-facing documentation
    component-registry.md   # Living component inventory — agents must read this
    atomic-design.md        # Atomic design tier rules
    conventions.md          # Naming, file structure, stack rules
  .claude/
    agents/         # Agent definitions (frontend-engineer)
    skills/         # Skill definitions (create-atom, create-molecule, create-organism, create-context)
    components/     # Component registry JSON (machine-readable)
```

## Running everything

```bash
./start.sh          # inits SQLite DB, starts Flask :8000 and Next.js :3000
```

## Frontend (Next.js)

- Root: `frontend/`
- All React UI work goes through the **frontend-engineer** agent
- Component docs live in `docs/` — agents always read them before building
- Stack: Next.js 14 (App Router), TypeScript strict, CSS Modules
- Backend API: Flask at `http://localhost:8000`

## Backend (`api/`)

- REST API: `api/server.py` (Flask) — run with `python -m api.server`
- Upload jobs: `api/pipeline.py` runs the ETL in a background thread per upload
- DB startup: `python -m api.db.init_db` (engine/session in `api/db/session.py`)
- ETL CLI: `python -m api.etl.run_pipeline` — three stages: entity extraction → coverage extraction → upsert
- Checkpoint/resume support via `api/etl/checkpoints.py`
- Uses OpenAI (`OPENAI_API_KEY` in `.env`)

## Domain model (abbreviated)

- **Company** — Customer or Vendor
- **Contact** — linked to a Company; `is_pricing_agent` flag
- **VendorCoverage** — (vendor, service_type, country, direction) with optional province for US/CA

## Key env vars

- `OPENAI_API_KEY` — LLM calls in ETL
- `DATABASE_URL` — defaults to `sqlite:///./starboard_crm.db`
