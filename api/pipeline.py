"""Background pipeline runner — executes in a daemon thread per upload job."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from openai import AsyncOpenAI

from api.etl.extract import run_extraction
from api.etl.merge import merge_extractions
from api.etl.stage3_upsert import run_stage3
from api.etl.telemetry import TelemetryTracker

logger = logging.getLogger(__name__)

JOBS_DIR = Path(__file__).parent / "jobs"


def _db_path(db_url: str) -> str:
    path = db_url.replace("sqlite:///", "")
    if path.startswith("./"):
        path = str(PROJECT_ROOT / path[2:])
    return path


class StatusReporter:
    """Writes stage/log updates directly to SQLite (safe from any thread)."""

    def __init__(self, job_id: str, db_path: str) -> None:
        self.job_id = job_id
        self.db_path = db_path

    def update(self, stage: str, message: str, status: str = "running") -> None:
        try:
            conn = sqlite3.connect(self.db_path)
            row = conn.execute(
                "SELECT log FROM pipeline_run WHERE id = ?", (self.job_id,)
            ).fetchone()
            log: list = json.loads(row[0]) if row else []
            log.append(
                {"ts": datetime.now(timezone.utc).isoformat(), "message": message}
            )
            finished_at = (
                datetime.now(timezone.utc).isoformat()
                if status in ("complete", "failed")
                else None
            )
            if finished_at:
                conn.execute(
                    "UPDATE pipeline_run SET status=?, stage=?, log=?, finished_at=? WHERE id=?",
                    (status, stage, json.dumps(log), finished_at, self.job_id),
                )
            else:
                conn.execute(
                    "UPDATE pipeline_run SET status=?, stage=?, log=? WHERE id=?",
                    (status, stage, json.dumps(log), self.job_id),
                )
            conn.commit()
            conn.close()
        except Exception:
            logger.exception("StatusReporter.update failed")

    def set_metrics(self, metrics: dict) -> None:
        """Persist the per-step observability metrics as JSON on the run row."""
        try:
            conn = sqlite3.connect(self.db_path)
            conn.execute(
                "UPDATE pipeline_run SET metrics=? WHERE id=?",
                (json.dumps(metrics), self.job_id),
            )
            conn.commit()
            conn.close()
        except Exception:
            logger.exception("StatusReporter.set_metrics failed")


def run_pipeline_job(job_id: str, zip_path: str, db_url: str) -> None:
    """Entry point called from background thread."""
    try:
        asyncio.run(_async_pipeline(job_id, zip_path, db_url))
    except Exception as exc:
        logger.exception("Pipeline job %s failed", job_id)
        reporter = StatusReporter(job_id, _db_path(db_url))
        reporter.update(f"Failed", f"Pipeline error: {exc}", status="failed")


def _sum_chars(paths) -> int:
    """Total character count across a set of text files (decode-tolerant)."""
    total = 0
    for p in paths:
        try:
            total += len(p.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
    return total


def _stage_metrics(tracker: TelemetryTracker) -> dict:
    """Flatten an LLM stage's telemetry total into the observability shape."""
    t = tracker.summary()["total"]
    return {
        "chars_processed": t["input_chars"],
        "input_tokens": t["input_tokens"],
        "output_tokens": t["output_tokens"],
        "cost_usd": t["cost_usd"],
        "calls": t["calls"],
    }


async def _async_pipeline(job_id: str, zip_path: str, db_url: str) -> None:
    db = _db_path(db_url)
    reporter = StatusReporter(job_id, db)
    job_dir = JOBS_DIR / job_id
    metrics: dict = {}

    # ── Unpack ──────────────────────────────────────────────────────────────
    reporter.update("Unpacking corpus", "Extracting uploaded archive...")
    raw_dir = job_dir / "raw"
    cleaned_dir = job_dir / "cleaned"
    checkpoint_dir = job_dir / "checkpoints"
    raw_dir.mkdir(parents=True, exist_ok=True)
    cleaned_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(raw_dir)

    # macOS Finder zips add a __MACOSX/ tree of AppleDouble resource-fork stubs
    # (._NNNN.eml) — one per real file. They end in .eml but are not emails, so
    # exclude them (otherwise every email is counted/processed twice).
    def _real_emls(root: Path) -> list[Path]:
        return [
            f
            for f in root.rglob("*.eml")
            if not f.name.startswith("._") and "__MACOSX" not in f.parts
        ]

    # Flatten one level of nesting produced by macOS Finder zips
    eml_files = _real_emls(raw_dir)
    if eml_files and eml_files[0].parent != raw_dir:
        flat = job_dir / "raw_flat"
        flat.mkdir(exist_ok=True)
        for f in eml_files:
            f.rename(flat / f.name)
        raw_dir = flat

    raw_files = _real_emls(raw_dir)
    eml_count = len(raw_files)
    raw_chars = _sum_chars(raw_files)
    metrics["unpack"] = {"eml_files": eml_count, "raw_chars": raw_chars}
    reporter.set_metrics(metrics)
    reporter.update("Unpacking corpus", f"Extracted {eml_count} .eml files ({raw_chars:,} chars)")

    # ── Clean emails ─────────────────────────────────────────────────────────
    reporter.update("Cleaning emails", f"Parsing and normalising {eml_count} email threads...")
    from api.clean_emails import process_corpus

    process_corpus(raw_dir, cleaned_dir)
    txt_files = list(cleaned_dir.glob("*.txt"))
    txt_count = len(txt_files)
    cleaned_chars = _sum_chars(txt_files)
    metrics["clean"] = {"txt_files": txt_count, "cleaned_chars": cleaned_chars}
    reporter.set_metrics(metrics)
    reporter.update("Cleaning emails", f"Produced {txt_count} cleaned thread files ({cleaned_chars:,} chars)")

    # ── Phase A: Per-thread extraction ───────────────────────────────────────
    reporter.update(
        "Extracting companies, contacts & coverage",
        "Calling AI once per thread to extract companies, contacts and vendor coverage...",
    )
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY not set in environment")

    client = AsyncOpenAI(api_key=api_key)
    extract_tracker = TelemetryTracker()
    results = await run_extraction(
        cleaned_dir,
        checkpoint_dir / "thread_extractions.json",
        client,
        extract_tracker,
        resume=False,
    )
    metrics["extract"] = _stage_metrics(extract_tracker)
    reporter.set_metrics(metrics)
    ex = metrics["extract"]
    reporter.update(
        "Extracting companies, contacts & coverage",
        f"Extracted {len(results)} threads — {ex['input_tokens']:,} in / {ex['output_tokens']:,} out tokens, ${ex['cost_usd']:.4f}",
    )

    # ── Totals ────────────────────────────────────────────────────────────────
    metrics["totals"] = {
        "raw_chars": raw_chars,
        "cleaned_chars": cleaned_chars,
        "chars_processed": ex["chars_processed"],
        "input_tokens": ex["input_tokens"],
        "output_tokens": ex["output_tokens"],
        "cost_usd": round(ex["cost_usd"], 4),
    }
    reporter.set_metrics(metrics)

    # ── Phase B: Deterministic merge + DB upsert ──────────────────────────────
    reporter.update("Merging & writing CRM", "Reconciling extractions (recency wins) and writing to the CRM...")
    companies, coverage_rows = merge_extractions(results)
    run_stage3(companies, coverage_rows, db_url, corpus_dir=cleaned_dir, job_id=job_id)
    reporter.update(
        "Complete",
        f"Pipeline finished — {len(companies)} companies, {len(coverage_rows)} coverage lanes written",
        status="complete",
    )
