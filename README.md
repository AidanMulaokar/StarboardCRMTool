# Starboard CRM

AI-assisted freight-forwarding CRM. Ingests email threads through an LLM ETL
pipeline and surfaces structured company / contact / vendor-coverage data via a
REST API and a Next.js UI.

## Quick start

```bash
# 1. Python environment
python3 -m venv .venv
source .venv/bin/activate            # macOS/Linux  (.venv\Scripts\activate on Windows)
pip install -r requirements.txt

# 2. Configure secrets
cp .env.example .env                 # then edit: set OPENAI_API_KEY (and DATABASE_URL if not SQLite)

# 3. Run the whole stack
./start.sh
```

`start.sh` initializes the SQLite database, starts the Flask API on
`http://localhost:8000`, and the Next.js frontend on `http://localhost:3000`.
Press `Ctrl-C` to stop both.

**.env.example**
```
OPENAI_API_KEY=sk-...
# Optional — defaults to the bundled SQLite file
DATABASE_URL=postgresql://user:password@localhost:5432/starboard_crm
```

## Project structure

```
StarboardCRMTool/
├── start.sh                 # One command: init DB + backend + frontend
├── api/                     # Backend — self-contained API package
│   ├── server.py            # Flask REST API
│   ├── pipeline.py          # Background upload→ETL job runner
│   ├── models.py            # SQLAlchemy ORM models
│   ├── clean_emails.py      # .eml corpus → LLM-ready text + metadata
│   ├── db/                  # Database startup (separate from API + ETL)
│   │   ├── session.py       # Engine + session helpers
│   │   ├── init_db.py       # Schema create + migrations (CLI)
│   │   └── schema.sql       # PostgreSQL DDL
│   ├── etl/                 # OpenAI-powered extraction stages
│   │   ├── run_pipeline.py  # CLI entrypoint
│   │   ├── stage1_entities.py
│   │   ├── stage2_coverage.py
│   │   ├── stage3_upsert.py
│   │   ├── schemas.py       # Pydantic structured-output models
│   │   ├── db.py            # ETL get-or-create helpers
│   │   ├── checkpoints.py   # Atomic checkpoint I/O
│   │   └── telemetry.py     # Token/cost/latency tracking
│   └── jobs/                # Per-upload job output (gitignored)
├── frontend/                # Next.js 14 App Router UI
├── starboard_crm.db         # Local SQLite dev database
├── cleaned_corpus/          # Cleaned email threads (ETL input)
├── checkpoints/             # ETL runtime artifacts (gitignored)
├── requirements.txt
└── .env                     # Secrets (gitignored)
```

## Running pieces individually

```bash
python -m api.db.init_db                  # initialize / migrate the database
python -m api.server                      # backend only (http://localhost:8000)
(cd frontend && npm run dev)              # frontend only (http://localhost:3000)
```

## Running the ETL pipeline (CLI)

```bash
# All three stages end-to-end
python -m api.etl.run_pipeline --stage all

# Individual stages
python -m api.etl.run_pipeline --stage 1                 # Entity resolution
python -m api.etl.run_pipeline --stage 2                 # Coverage extraction (needs Stage 1)
python -m api.etl.run_pipeline --stage 3 --db-url <url>  # DB upsert (needs Stages 1 & 2)

# Resume Stage 2 after interruption
python -m api.etl.run_pipeline --stage 2 --resume
```

`DATABASE_URL` can be set in `.env` instead of passing `--db-url`.

### Pipeline stages

| Stage | Input | Output | Cost est. |
|-------|-------|--------|-----------|
| 1 — Entity Resolution | `cleaned_corpus/participants.json` | `checkpoints/company_registry.json` | ~$0.30 |
| 2 — Coverage Extraction | `cleaned_corpus/NNNN.txt` + registry | `checkpoints/coverage_signals.json` | ~$2–4 |
| 3 — DB Upsert | Both checkpoints | Populated tables | $0 |

Stage 2 tracks completed threads, so `--resume` picks up where it left off.
Stage 3 is fully idempotent — safe to re-run any number of times. Each run
appends token/cost/latency telemetry to `checkpoints/run_telemetry.json`.

## Using PostgreSQL instead of SQLite

```bash
psql $DATABASE_URL -f api/db/schema.sql   # apply the reference DDL
# uncomment psycopg2-binary in requirements.txt, set DATABASE_URL, then ./start.sh
```
