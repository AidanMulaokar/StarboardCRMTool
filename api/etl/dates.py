"""Date parsing for the cleaned corpus.

The cleaned threads carry no usable top-level ``Date`` header; the only dates
that survive cleaning are the human-readable ``Sent:`` lines inside the rendered
thread body, e.g. ``"Tuesday, March 17, 2026 4:29 PM"``. These are not RFC-2822,
so ``email.utils.parsedate_to_datetime`` alone is insufficient — we fall back to
a small set of ``strptime`` formats.

These helpers feed the deterministic recency merge (newest datapoint wins) and
the ``email_source.email_date`` provenance column.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime

# Ordered by how this corpus actually writes dates; first match wins.
_FORMATS = (
    "%A, %B %d, %Y %I:%M %p",   # Tuesday, March 17, 2026 4:29 PM
    "%B %d, %Y %I:%M %p",       # March 17, 2026 4:21 PM
    "%A, %B %d, %Y %H:%M",      # Tuesday, March 17, 2026 16:29
    "%B %d, %Y %H:%M",          # March 17, 2026 16:29
    "%A, %B %d, %Y",            # Tuesday, March 17, 2026
    "%B %d, %Y",                # March 17, 2026
    "%a, %b %d, %Y %I:%M %p",   # Tue, Mar 17, 2026 4:29 PM
    "%b %d, %Y %I:%M %p",       # Mar 17, 2026 4:29 PM
    "%m/%d/%Y %I:%M %p",        # 03/17/2026 4:29 PM
    "%m/%d/%Y %H:%M",           # 03/17/2026 16:29
    "%m/%d/%Y",                 # 03/17/2026
    "%d/%m/%Y",                 # 17/03/2026
    "%Y-%m-%d",                 # 2026-03-17
)

_SENT_RE = re.compile(r"^Sent:\s*(.+?)\s*$", re.MULTILINE)
# Trailing timezone tokens ("(UTC+8)", "GMT", "+0800") that defeat strptime.
_TZ_TAIL_RE = re.compile(r"\s*(\(?(utc|gmt)[+\-]?\d{0,4}\)?|[+\-]\d{4})\s*$", re.IGNORECASE)
# Mail clients write "Tuesday, April 7, 2026 at 1:18 PM" — drop the " at ".
_AT_RE = re.compile(r"\s+at\s+", re.IGNORECASE)
# CJK dates: "2025年5月14日" (optionally followed by a time we ignore).
_CJK_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


def parse_email_date(s: str | None) -> date | None:
    """Best-effort parse of one date string into a ``date`` (time discarded)."""
    if not s:
        return None
    raw = s.strip().strip(",")
    if not raw:
        return None

    # CJK numeric dates ("2025年5月14日") — handled before locale-specific strptime.
    m = _CJK_RE.search(raw)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None

    # RFC-2822 first (handles real header dates if any ever appear).
    try:
        dt = parsedate_to_datetime(raw)
        if dt is not None:
            return dt.date()
    except (TypeError, ValueError, IndexError):
        pass

    candidate = _AT_RE.sub(" ", _TZ_TAIL_RE.sub("", raw)).strip()
    for fmt in _FORMATS:
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def iter_sent_dates(thread_text: str) -> list[date]:
    """All parseable dates from the ``Sent:`` lines of a rendered thread."""
    out: list[date] = []
    for raw in _SENT_RE.findall(thread_text or ""):
        d = parse_email_date(raw)
        if d is not None:
            out.append(d)
    return out


def thread_newest_date(thread_text: str) -> date | None:
    """Newest ``Sent:`` date in a thread — the thread's recency anchor."""
    dates = iter_sent_dates(thread_text)
    return max(dates) if dates else None


def to_iso(d: date | None) -> str | None:
    return d.isoformat() if d is not None else None
