from __future__ import annotations
import argparse
import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from openai import AsyncOpenAI

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = PROJECT_ROOT / "cleaned_corpus"
CHECKPOINT_DIR = PROJECT_ROOT / "checkpoints"
EXTRACTION_PATH = CHECKPOINT_DIR / "thread_extractions.json"
TELEMETRY_PATH = CHECKPOINT_DIR / "run_telemetry.json"


def _get_client() -> AsyncOpenAI:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        sys.exit("OPENAI_API_KEY not set — add it to .env or the environment")
    return AsyncOpenAI(api_key=key)


def _append_telemetry(summary: dict, stage_label: str) -> None:
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        existing = json.loads(TELEMETRY_PATH.read_text()) if TELEMETRY_PATH.exists() else {"runs": []}
    except Exception:
        existing = {"runs": []}

    existing["runs"].append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "stage": stage_label,
        **summary,
    })
    tmp = TELEMETRY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(existing, indent=2))
    os.replace(tmp, TELEMETRY_PATH)


async def _run_extraction(client: AsyncOpenAI, corpus_dir: Path, resume: bool, limit: int | None) -> list[dict]:
    from .extract import run_extraction
    from .telemetry import TelemetryTracker

    tracker = TelemetryTracker()
    logger.info("=== Phase A: Per-thread extraction ===")
    results = await run_extraction(corpus_dir, EXTRACTION_PATH, client, tracker, resume=resume, limit=limit)
    tracker.print_summary("Extraction")
    _append_telemetry(tracker.summary(), "extract")
    return results


def _load_extractions() -> list[dict]:
    from .checkpoints import load_checkpoint
    data = load_checkpoint(EXTRACTION_PATH)
    if not data:
        sys.exit(f"thread_extractions.json not found at {EXTRACTION_PATH} — run extraction first")
    return data["results"]


def _run_merge_upsert(results: list[dict], db_url: str, corpus_dir: Path) -> None:
    from .merge import merge_extractions
    from .stage3_upsert import run_stage3

    logger.info("=== Phase B: Deterministic merge + DB upsert ===")
    companies, coverage_rows = merge_extractions(results)
    run_stage3(companies, coverage_rows, db_url, corpus_dir=corpus_dir)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Starboard CRM single-shot ETL pipeline")
    parser.add_argument("--stage", choices=["extract", "merge", "all"], default="all")
    parser.add_argument("--resume", action="store_true", help="Skip already-extracted threads")
    parser.add_argument("--corpus-dir", default=str(CORPUS_DIR), help="Cleaned corpus directory")
    parser.add_argument("--limit", type=int, default=None, help="Cap threads extracted (debugging)")
    parser.add_argument(
        "--db-url",
        default=os.environ.get("DATABASE_URL", "sqlite:///./starboard_crm.db"),
        help="DB connection URL (default: sqlite:///./starboard_crm.db)",
    )
    args = parser.parse_args()

    corpus_dir = Path(args.corpus_dir)
    client = _get_client() if args.stage in ("extract", "all") else None
    wall_start = time.monotonic()

    if args.stage in ("extract", "all"):
        results = await _run_extraction(client, corpus_dir, resume=args.resume, limit=args.limit)
    else:
        results = _load_extractions()

    if args.stage in ("merge", "all"):
        _run_merge_upsert(results, args.db_url, corpus_dir)

    wall = time.monotonic() - wall_start
    logger.info("Pipeline finished in %.1fs (%.1f min)", wall, wall / 60)


if __name__ == "__main__":
    asyncio.run(main())
