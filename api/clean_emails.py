#!/usr/bin/env python3
"""Clean freight-forwarder .eml files into LLM-ready text + structured metadata.

The raw corpus is full of MIME headers, base64 tracking-pixel attachments,
quoted-printable artifacts, repeated email signatures, and boilerplate footers.
This module strips all of that while preserving the actual conversation content
(including rate tables), and extracts who sent what to whom.

Because the CRM only cares about freight *rate/quote* data, each email is first
run through a deterministic relevance pre-filter (see RATE_SIGNAL_PATTERNS): an
email is cleaned and kept only if its subject/body matches freight-rate
vocabulary (LCL/FCL, drayage, per kg, container types, USD amounts, ...).
Everything else is skipped before any cleaning work happens.

For every *relevant* input file ``corpus2/NNNN.eml`` it produces:

    cleaned_corpus/NNNN.txt    cleaned, human-readable thread
    cleaned_corpus/NNNN.json   structured metadata (from / to / cc / messages)

and one corpus-wide index:

    cleaned_corpus/participants.json   every person seen, with counts

Run it on the whole corpus:

    python clean_emails.py                     # corpus2 -> cleaned_corpus
    python clean_emails.py --input DIR --output DIR

The signature / boilerplate heuristics are intentionally data-driven (see the
*_PATTERNS constants below) so they can be tuned as new senders appear.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field, asdict
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr
from pathlib import Path

# --------------------------------------------------------------------------- #
# Patterns
# --------------------------------------------------------------------------- #

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# A header field inside the body of a forwarded/quoted message, after markdown
# (** and >) has been stripped. e.g. "From: Kiki He <cn@dtsadvance.com>".
HEADER_FIELD_RE = re.compile(
    r"^(?P<key>From|Sent|Date|To|Cc|Bcc|Subject|Importance|Reply-To)\s*:\s*"
    r"(?P<value>.*)$",
    re.IGNORECASE,
)
# Fields that, appearing right after a "From:" line, confirm it really is the
# start of a quoted message rather than the word "from" in prose.
CONFIRMING_KEYS = {"sent", "date", "to", "cc", "subject"}

# Sign-off lines ("Regards,", "Thanks & Best Regards", ...). Everything from a
# sign-off to the end of that message segment is treated as the signature.
SIGNOFF_RE = re.compile(
    r"^\s*("
    r"regards|best regards|warm regards|kind regards|warmest regards|"
    r"thanks?(\s*(&|and)\s*best\s*regards)?|thanks?\s*(&|and)\s*regards|"
    r"thank you( very much)?|many thanks|sincerely|cheers|"
    r"b\.?\s*r\.?|yours (truly|sincerely|faithfully)|best"
    r")\s*[,.!:]*\s*$",
    re.IGNORECASE,
)

# Single-line noise: app footers, contact lines, office hours, promo footers.
CONTACT_RE = re.compile(
    r"^\s*("
    r"tel|phone|mobile|cell|fax|whatsapp|we\s*chat|wechat|qq|line|skype|viber|"
    r"e-?mail|web\s*site|website|web|add|address|office address|direct|dir"
    r")\s*[:#．。.：]",
    re.IGNORECASE,
)
NOISE_LINE_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"get (outlook|the new outlook) for",
        r"sent from my (iphone|ipad|android|mobile|samsung|galaxy|huawei|phone)",
        r"download outlook for",
        r"^\s*office hours",
        r"^\s*holiday notice",
        r"^\s*mon\.?\s*[-–]\s*fri",
        r"this (e-?mail|message) (and any attachments )?(is|are|may be) (confidential|intended)",
        r"please consider the environment before printing",
        r"wca\s*id",
        # recurring promotional footers in this corpus
        r"most of the spaces are overbooked",
        r"on may 12, china and the united states",
        r"^\s*china\s*:?\s*(minimum|maximum)",
        r"if you need further assistance in confirming the latest",
        r"we look forward to supporting your logistics needs",
        r"^\s*(with efficiency and )?excellence[.!]*\s*$",
        r"please ensure that the appropriate dts email addresses",
        r"^\s*\*?\s*(all rates inquiries|general inquiries, pre alert|customs entry & compliance)",
        # Link reference blocks appended by email clients ("Links:\n[1] <url>…")
        r"^\s*links\s*:\s*$",
        r"^\s*\[\d+\]\s*(<|https?://|www\.)",
        r"^\s*\\-{3,}",  # escaped separator before link lists
    )
]

# Multi-line boilerplate blocks: (start pattern, end pattern). Lines from start
# through end (inclusive) are dropped.
BOILERPLATE_BLOCKS = [
    (
        re.compile(r"please ensure that the appropriate dts email addresses", re.I),
        re.compile(r"excellence", re.I),
    ),
]

URL_RE = re.compile(
    r"(https?\s*:\s*/\s*/\s*\S*|https?\s*:|www\s*\.\s*\S+)", re.IGNORECASE
)
ANGLE_EMAIL_RE = re.compile(r"\s*<[^<>]*@[^<>]*>")
QUOTE_PREFIX_RE = re.compile(r"^(\s*>)+\s?")
MAILTO_LINK_RE = re.compile(r"\[([^\]]+)\]\(mailto:([^)]+)\)")
HTTP_LINK_RE = re.compile(r"\[([^\]]+)\]\(https?://[^)]+\)")
BOLD_RE = re.compile(r"\*\*")
ITALIC_RE = re.compile(r"(?<![A-Za-z0-9])_([^_]+)_(?![A-Za-z0-9])")
# A line carrying no real content: only punctuation / pipes / dashes / markdown.
HAS_CONTENT_RE = re.compile(r"[A-Za-z0-9$€£¥]")


# --------------------------------------------------------------------------- #
# Relevance pre-filter
# --------------------------------------------------------------------------- #
#
# The CRM is built around vendor *rate coverage*, so we only keep emails that
# actually carry freight rate/quote content. Before doing any (relatively
# expensive) cleaning + structuring, each email's subject + raw body is scored
# against this deterministic vocabulary. An email is kept only if it matches at
# least ``min_signals`` distinct patterns (default 1); everything else is
# skipped entirely.
#
# Patterns are grouped only for readability — every match counts the same. The
# set is intentionally data-driven (like the *_PATTERNS above) so it can be
# tuned as new phrasing shows up in the corpus. The matched labels are recorded
# in each email's metadata (``rate_signals``) to make tuning auditable.

RATE_SIGNAL_PATTERNS: list[tuple[str, re.Pattern]] = [
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        # --- Service / mode of transport ---
        ("fcl", r"\bFCL\b"),
        ("lcl", r"\bLCL\b"),
        ("full container load", r"\bfull[\s-]*container[\s-]*load\b"),
        ("less than container load", r"\bless[\s-]*than[\s-]*container[\s-]*load\b"),
        ("air freight", r"\bair\s*freight\b|\bairfreight\b|\bair\s*cargo\b"),
        ("ocean freight", r"\b(ocean|sea)\s*freight\b"),
        ("drayage", r"\bdrayage\b|\bdray\b"),
        ("cartage", r"\bcartage\b"),

        # --- Equipment / container types (20GP, 40HC, 45HQ, 20'DC, ...) ---
        ("container type", r"\b(20|40|45)\s?'?\s?(gp|hc|hq|dc|dv|rf|ot|fr|rh|st)\b"),
        ("container size", r"\b(20|40|45|48|53)\s?(ft|foot|feet|')"),
        ("teu", r"\bteus?\b"),

        # --- Rate units ---
        ("per kg", r"per\s*kg\b|/\s*kg\b|\bkgs?\s*rate\b"),
        ("per cbm", r"per\s*cbm\b|/\s*cbm\b|\bcbm\b"),
        ("cubic meter", r"\bcubic\s*met(?:er|re)s?\b"),
        ("weight/measure", r"\bw\s*/\s*m\b|\bweight\s*(?:or|/)\s*measure\b"),
        ("per container", r"per\s*(?:container|cntr|ctr|box)\b|/\s*(?:container|ctr)\b"),
        ("chargeable weight", r"\bchargeable\s*weight\b"),

        # --- Airfreight breakpoints (+45kg, +100 kg, +1000kg, ...) ---
        ("breakpoint", r"\+\s*\d{2,4}\s*kg\b"),

        # --- Pricing / quote verbiage ---
        ("quote", r"\bquot(?:e|es|ation|ations|ing)\b|\brfq\b|\brequest\s+for\s+quot"),
        # Bare "rate" is intentionally allowed: in this freight corpus it almost
        # always means a freight rate ("rate request", "air rate", "good rate"),
        # and missing a rate email is worse than keeping a borderline one.
        ("rate", r"\brates?\b"),
        ("tariff", r"\btariff\b"),
        ("all-in", r"\ball[\s-]*in\b"),
        ("surcharge", r"\bsurcharge\b|\b(?:thc|baf|caf|isps|ams|ens)\b"),

        # --- Currency amounts (USD 1,200 / $675 / 1200 usd) ---
        ("usd amount", r"\bUSD\b|\bus\$|\$\s*\d|\d\s*usd\b"),

        # --- Incoterms / routing that frame a price ---
        ("incoterm", r"\b(?:fob|exw|cif|cfr|ddp|ddu|dap|fca)\b"),
        ("port-to-port", r"\bport[\s-]*to[\s-]*port\b|\bdoor[\s-]*to[\s-]*door\b"),
    )
]


def rate_signals(text: str) -> list[str]:
    """Return the sorted distinct labels of every freight rate/quote signal
    matched in ``text`` (email subject + raw body)."""
    found = {label for label, pat in RATE_SIGNAL_PATTERNS if pat.search(text)}
    return sorted(found)


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

@dataclass
class Person:
    name: str
    email: str


@dataclass
class Message:
    """One message within a thread (the top message or a quoted reply)."""
    sender: Person | None = None
    sent: str = ""
    subject: str = ""
    to: list[Person] = field(default_factory=list)
    cc: list[Person] = field(default_factory=list)
    body: str = ""


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #

def clean_name(name: str, email: str) -> str:
    """Drop a 'name' that is really just the email address or its local part."""
    name = name.strip(" <>\"'")
    if not name:
        return ""
    low = name.lower()
    if email and (low == email.lower() or low == email.split("@")[0].lower()):
        return ""
    return name


def parse_person(raw: str) -> Person | None:
    """Parse a single 'Name <email>' / 'email' token into a Person."""
    raw = raw.strip().strip(";,").strip()
    if not raw:
        return None
    name, addr = parseaddr(raw)
    if not addr:
        m = EMAIL_RE.search(raw)
        addr = m.group(0) if m else ""
        name = raw.replace(addr, "").strip(" <>\"'") if addr else raw
    name = clean_name(name, addr)
    if not addr and not name:
        return None
    return Person(name=name, email=addr.lower())


def parse_people(value: str) -> list[Person]:
    """Parse a 'To:'/'Cc:' style value possibly holding several addresses."""
    people: list[Person] = []
    # Split on ';' first; only split on ',' between distinct address tokens so
    # we don't break names like "Last, First". Addresses here are '@'-bearing.
    chunks: list[str] = []
    for semi in value.split(";"):
        if semi.count("@") > 1 and "<" not in semi:
            chunks.extend(semi.split(","))
        else:
            chunks.append(semi)
    seen = set()
    for chunk in chunks:
        person = parse_person(chunk)
        if person and person.email and person.email not in seen:
            seen.add(person.email)
            people.append(person)
        elif person and not person.email and person.name:
            people.append(person)
    return people


def normalize_line(line: str) -> str:
    """Strip quote markers and markdown decoration from one body line."""
    line = line.rstrip()
    line = QUOTE_PREFIX_RE.sub("", line)            # leading >, >>, >>>
    line = MAILTO_LINK_RE.sub(r"\1 <\2>", line)     # [Name](mailto:x) -> Name <x>
    line = HTTP_LINK_RE.sub(r"\1", line)            # [label](http://x) -> label
    line = BOLD_RE.sub("", line)                    # ** -> (nothing)
    line = ITALIC_RE.sub(r"\1", line)               # _text_ -> text
    line = re.sub(r"\\([.\-#*_+()\[\]])", r"\1", line)  # 1\. -> 1.
    # Collapse "Name <x> <x>" duplicate produced by mailto links.
    line = re.sub(r"(<[^>]+>)\s*\1", r"\1", line)
    line = re.sub(r"([\w.+\-]+@[\w.\-]+)\s+<\1>", r"\1", line)
    return line.rstrip()


# --------------------------------------------------------------------------- #
# Body -> messages
# --------------------------------------------------------------------------- #

def split_messages(body: str, top: Message) -> list[Message]:
    """Split a decoded body into messages, parsing inline quote headers.

    `top` carries the header-derived metadata for the most recent message; its
    body is filled from the text preceding the first quoted header block.
    """
    lines = [normalize_line(l) for l in body.splitlines()]

    messages: list[Message] = [top]
    current_body: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        field_match = HEADER_FIELD_RE.match(line)
        if field_match and field_match.group("key").lower() == "from":
            parsed = _parse_header_block(lines, i)
            if parsed is not None:
                fields, end = parsed
                messages[-1].body = "\n".join(current_body)
                current_body = []
                messages.append(_message_from_fields(fields))
                i = end
                continue
        current_body.append(line)
        i += 1

    messages[-1].body = "\n".join(current_body)
    return messages


def _parse_header_block(lines: list[str], i: int):
    """Parse a quoted-message header block starting at a 'From:' line.

    Header values may wrap across several display lines; those continuations
    are folded back into the field value. The block ends at the first blank
    line. Returns ``(fields, end_index)`` or ``None`` if this is not actually a
    header block (e.g. the word "from" appearing in prose).
    """
    n = len(lines)
    fields: list[list[str]] = []
    j = i
    while j < n and (j - i) < 20:
        line = lines[j]
        if not line.strip():
            break  # blank line terminates the header block
        fm = HEADER_FIELD_RE.match(line)
        if fm:
            fields.append([fm.group("key").lower(), fm.group("value").strip()])
        elif fields:
            # Folded continuation of the previous field's value.
            cont = line.strip()
            prev = fields[-1][1]
            # Re-join an address split mid-token ("praput@met-" + "logs.com").
            joiner = "" if prev.endswith("-") else " "
            fields[-1][1] = (prev + joiner + cont).strip()
        else:
            break
        j += 1

    if not any(key in CONFIRMING_KEYS for key, _ in fields):
        return None  # a lone "From:" in prose, not a real quote header

    end = j
    if end < n and not lines[end].strip():
        end += 1  # consume the terminating blank line
    return fields, end


def _message_from_fields(fields: list[list[str]]) -> Message:
    msg = Message()
    for key, val in fields:
        if key == "from":
            msg.sender = parse_person(val)
        elif key in ("sent", "date"):
            msg.sent = val
        elif key == "subject":
            msg.subject = val
        elif key == "to":
            msg.to = parse_people(val)
        elif key == "cc":
            msg.cc = parse_people(val)
    return msg


# --------------------------------------------------------------------------- #
# Body cleaning
# --------------------------------------------------------------------------- #

def clean_body(text: str) -> str:
    """Remove signatures, boilerplate and separator noise from one message."""
    lines = text.splitlines()

    # 1) Drop multi-line boilerplate blocks.
    kept: list[str] = []
    skip_until: re.Pattern | None = None
    for line in lines:
        if skip_until is not None:
            if skip_until.search(line):
                skip_until = None
            continue
        started = False
        for start, end in BOILERPLATE_BLOCKS:
            if start.search(line):
                skip_until = end
                started = True
                break
        if not started:
            kept.append(line)
    lines = kept

    # 2) Cut the trailing signature at the first stand-alone sign-off line that
    #    has real content before it.
    signoff_idx = None
    for idx, line in enumerate(lines):
        if SIGNOFF_RE.match(line) and any(
            HAS_CONTENT_RE.search(l) for l in lines[:idx]
        ):
            signoff_idx = idx
            break
    if signoff_idx is not None:
        lines = lines[:signoff_idx]

    # 3) Drop single-line noise (contacts, app footers, promo) and pure
    #    separator lines; keep anything with real content (e.g. "$675").
    cleaned: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            cleaned.append("")
            continue
        if not HAS_CONTENT_RE.search(stripped):
            continue
        if CONTACT_RE.match(stripped):
            continue
        if any(p.search(stripped) for p in NOISE_LINE_PATTERNS):
            continue
        cleaned.append(line.rstrip())

    # 4) Collapse runs of blank lines and trim.
    out: list[str] = []
    for line in cleaned:
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    while out and not out[0]:
        out.pop(0)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# Email -> cleaned thread + metadata
# --------------------------------------------------------------------------- #

def extract_text_body(msg) -> str:
    """Return the decoded text/plain body, ignoring attachments."""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_maintype() != "text":
                continue
            if part.get_content_subtype() != "plain":
                continue
            if part.get_content_disposition() == "attachment":
                continue
            try:
                return part.get_content()
            except (LookupError, ValueError):
                payload = part.get_payload(decode=True) or b""
                return payload.decode("utf-8", errors="replace")
        return ""
    if msg.get_content_maintype() == "text":
        try:
            return msg.get_content()
        except (LookupError, ValueError):
            payload = msg.get_payload(decode=True) or b""
            return payload.decode("utf-8", errors="replace")
    return ""


def header_people(msg, name: str) -> list[Person]:
    raw = msg.get(name)
    if not raw:
        return []
    people = []
    for nm, addr in getaddresses([str(raw)]):
        if not addr and not nm:
            continue
        people.append(Person(name=clean_name(nm, addr), email=addr.lower()))
    return people


def process_email(path: Path, min_signals: int = 1) -> tuple[str, dict] | None:
    """Return ``(cleaned_text, metadata_dict)`` for one .eml file, or ``None``
    if the email lacks freight rate/quote content (the relevance pre-filter).

    The pre-filter runs on the raw subject + body before any cleaning, so
    non-rate emails are skipped without doing the structuring work.
    """
    with path.open("rb") as fh:
        msg = BytesParser(policy=policy.default).parse(fh)

    subject = str(msg.get("Subject", "")).strip()
    body = extract_text_body(msg)

    # Pre-filter: only keep emails that actually carry rate/quote vocabulary.
    signals = rate_signals(f"{subject}\n{body}")
    if len(signals) < min_signals:
        return None

    from_people = header_people(msg, "From")
    top = Message(
        sender=from_people[0] if from_people else None,
        subject=subject,
        sent=str(msg.get("Date", "")).strip(),
        to=header_people(msg, "To"),
        cc=header_people(msg, "Cc"),
    )

    messages = split_messages(body, top)
    for m in messages:
        m.body = clean_body(m.body)
    # Drop quoted messages that became empty after cleaning (keep the top one).
    messages = [m for i, m in enumerate(messages) if m.body or i == 0]

    text = render_thread(path.name, messages)
    meta = build_metadata(path.name, messages)
    meta["rate_signals"] = signals
    return text, meta


def render_thread(filename: str, messages: list[Message]) -> str:
    # Lead with the source filename so the cleaned thread is self-describing:
    # every datapoint the LLM extracts can be traced back to its source document.
    out: list[str] = [f"Source: {filename}", ""]
    for i, m in enumerate(messages):
        if i > 0:
            out.append("-" * 70)
        if m.sender:
            out.append(f"From: {format_person(m.sender)}")
        if m.sent:
            out.append(f"Sent: {m.sent}")
        # Full recipient list only for the top message (clean MIME headers);
        # repeating the To/Cc list on every quoted reply is just noise.
        if i == 0:
            if m.to:
                out.append("To: " + ", ".join(format_person(p) for p in m.to))
            if m.cc:
                out.append("Cc: " + ", ".join(format_person(p) for p in m.cc))
            if m.subject:
                out.append(f"Subject: {m.subject}")
        out.append("")
        out.append(strip_links(m.body) if m.body else "(no content)")
        out.append("")
    return "\n".join(out).strip() + "\n"


def format_person(p: Person) -> str:
    # Show the display name only; fall back to the email when there is no name
    # so attribution is never lost. (Full addresses live in the JSON sidecar.)
    return p.name or p.email


def strip_links(text: str) -> str:
    """Remove URLs and email addresses from rendered body text."""
    lines = []
    for line in text.splitlines():
        line = URL_RE.sub("", line)
        line = ANGLE_EMAIL_RE.sub("", line)     # "Name <a@b.com>" -> "Name"
        line = EMAIL_RE.sub("", line)           # bare addresses
        line = re.sub(r"@(?=\s|$)", "", line)   # dangling "@" from @mentions
        line = re.sub(r"<\s*>|\(\s*\)", "", line)
        line = re.sub(r"\s*\[\d+\]", "", line)    # inline link reference markers [1] [6] etc.
        line = re.sub(r"^\s*<\s*$", "", line)      # bare "<" left after URL removal
        line = re.sub(r"[ \t]{2,}", " ", line)
        line = re.sub(r"\s+([,.;:!?])", r"\1", line)
        lines.append(line.rstrip())
    return "\n".join(lines)


def build_metadata(filename: str, messages: list[Message]) -> dict:
    top = messages[0]
    # Union of everyone in the thread, keyed by email (or name when no email).
    participants: dict[str, Person] = {}
    for m in messages:
        for p in [m.sender, *m.to, *m.cc]:
            if not p:
                continue
            key = p.email or p.name.lower()
            if not key:
                continue
            if key not in participants or (p.name and not participants[key].name):
                participants[key] = p
    return {
        "file": filename,
        "subject": top.subject,
        "from": asdict(top.sender) if top.sender else None,
        "to": [asdict(p) for p in top.to],
        "cc": [asdict(p) for p in top.cc],
        "date": top.sent,
        "message_count": len(messages),
        "participants": [asdict(p) for p in participants.values()],
        "thread_senders": [
            asdict(m.sender) for m in messages if m.sender
        ],
    }


# --------------------------------------------------------------------------- #
# Corpus driver
# --------------------------------------------------------------------------- #

def build_participants_index(metas: list[dict]) -> dict:
    """Aggregate every person across the corpus, keyed by email address."""
    people: dict[str, dict] = {}

    def touch(email: str) -> dict:
        return people.setdefault(
            email,
            {"email": email, "names": [], "sent_count": 0, "appeared_in": []},
        )

    for meta in metas:
        fname = meta["file"]
        # Sender of the top message counts as "sent".
        if meta["from"] and meta["from"]["email"]:
            rec = touch(meta["from"]["email"])
            rec["sent_count"] += 1
        # Everyone appearing in the thread.
        for p in meta["participants"]:
            if not p["email"]:
                continue
            rec = touch(p["email"])
            if p["name"] and p["name"] not in rec["names"]:
                rec["names"].append(p["name"])
            if fname not in rec["appeared_in"]:
                rec["appeared_in"].append(fname)
        # Senders anywhere in the thread also gain a name credit.
        for s in meta["thread_senders"]:
            if s["email"]:
                rec = touch(s["email"])
                if s["name"] and s["name"] not in rec["names"]:
                    rec["names"].append(s["name"])

    ordered = sorted(
        people.values(),
        key=lambda r: (-r["sent_count"], -len(r["appeared_in"]), r["email"]),
    )
    return {"person_count": len(ordered), "people": ordered}


def process_corpus(input_dir: Path, output_dir: Path, min_signals: int = 1) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    eml_files = sorted(input_dir.glob("*.eml"))
    if not eml_files:
        print(f"No .eml files found in {input_dir}")
        return

    metas: list[dict] = []
    failures = 0
    skipped = 0
    for path in eml_files:
        try:
            result = process_email(path, min_signals=min_signals)
        except Exception as exc:  # keep going on a bad file, but report it
            failures += 1
            print(f"  ! failed {path.name}: {exc}")
            continue
        if result is None:  # no freight rate/quote content -> ignore
            skipped += 1
            continue
        text, meta = result
        stem = path.stem
        (output_dir / f"{stem}.txt").write_text(text, encoding="utf-8")
        (output_dir / f"{stem}.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        metas.append(meta)

    index = build_participants_index(metas)
    (output_dir / "participants.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"Cleaned {len(metas)} / {len(eml_files)} emails -> {output_dir}")
    if skipped:
        print(f"  ({skipped} skipped — no freight rate/quote content)")
    if failures:
        print(f"  ({failures} file(s) failed to parse)")
    print(f"Indexed {index['person_count']} unique people -> participants.json")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="corpus2", type=Path,
                        help="directory of .eml files (default: corpus2)")
    parser.add_argument("--output", default="cleaned_corpus", type=Path,
                        help="output directory (default: cleaned_corpus)")
    parser.add_argument("--min-signals", default=1, type=int,
                        help="min distinct freight rate/quote signals an email "
                             "must match to be kept (default: 1)")
    args = parser.parse_args()
    process_corpus(args.input, args.output, min_signals=args.min_signals)


if __name__ == "__main__":
    main()
