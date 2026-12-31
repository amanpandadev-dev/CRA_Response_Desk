"""Reads a CSV file: customers and units here, the vulnerability list in intake.py. It only reads, others decide and save.
A value that could mean two things, such as 1.200 units, is refused with its line, never guessed."""

import csv
import io
import re
from collections.abc import Callable

from .errors import DeskError

MAX_BYTES, MAX_ROWS = 5 * 1024 * 1024, 50_000
NEEDED = ("id", "product", "customer", "country", "units")
COLUMNS = (*NEEDED, "version", "contact", "confidence")
CONFIDENCE = ("confirmed", "likely", "unknown")


def text_of(raw: bytes) -> str:
    if len(raw) > MAX_BYTES:
        raise DeskError("This file is larger than 5 MB. Split it.")
    if raw[:4] == b"PK\x03\x04":
        raise DeskError("This is an Excel workbook. In Excel, choose Save As and then CSV UTF-8.")
    for encoding in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):  # the second is what older Excel writes
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise DeskError("This file is not text the Desk can read. Save it as CSV UTF-8.")


def parse(raw: bytes) -> dict:
    f = read(raw, COLUMNS, NEEDED, problem, MAX_ROWS)
    return f | {"rows": [{"line": r["line"]} | row(r) for r in f["rows"]]}


def read(raw: bytes, columns: tuple[str, ...], needed: tuple[str, ...], check: Callable[[dict, bool], str | None], most: int) -> dict:
    """Returns good rows as text, refused lines with the reason, and column names that were not used."""
    text = text_of(raw).lstrip("\r\n")
    first = text.split("\n", 1)[0]
    mark = max(";,\t", key=first.count)
    lines = csv.reader(io.StringIO(text, newline=""), delimiter=mark)
    rows, refused, seen = [], [], {}
    try:
        head = [h.strip().lower() for h in next(lines, [])]
        if missing := [c for c in needed if c not in head]:
            raise DeskError(f"The first line must name the columns. Missing: {', '.join(missing)}.")
        if twice := [c for c in columns if head.count(c) > 1]:
            raise DeskError(f"This column is there twice: {', '.join(twice)}.")
        for cells in lines:
            if not any(c.strip() for c in cells):
                continue
            if len(rows) + len(refused) >= most:
                raise DeskError(f"This file has more than {most:,} records. Split it.")
            r = {h: c.strip() for h, c in zip(head, cells, strict=False) if h in columns}
            why = check(r, len(cells) > len(head) and any(c.strip() for c in cells[len(head):]))
            if not why and r["id"] in seen:
                why = f"The id is already on line {seen[r['id']]}."
            if why:
                refused.append({"line": lines.line_num, "id": r.get("id", ""), "why": why})
                continue
            seen[r["id"]] = lines.line_num
            rows.append({"line": lines.line_num} | r)
    except csv.Error as e:
        raise DeskError(f"Line {lines.line_num} is not valid CSV.") from e
    if not rows and not refused:
        raise DeskError("This file has no records under its first line.")
    return {"rows": rows, "refused": refused, "ignored": [h for h in head if h and h not in columns]}


def row(r: dict) -> dict:
    """The record of a line in which problem() found nothing."""
    return {"id": r["id"], "product": r["product"], "version": r.get("version") or None, "customer": r["customer"], "contact": r.get("contact") or None,
            "country": r["country"].upper(), "units": int(r["units"]), "confidence": (r.get("confidence") or "likely").lower()}


def common(r: dict, needed: tuple[str, ...], too_many: bool) -> str | None:
    if too_many:
        return "This line has more values than there are columns."
    if empty := [c for c in needed if not r.get(c)]:
        return f"Empty: {', '.join(empty)}."
    return "A value holds a character that is not text." if any("\x00" in v for v in r.values()) else None


def problem(r: dict, too_many: bool) -> str | None:
    if why := common(r, NEEDED, too_many):
        return why
    if len(r["id"]) > 100 or len(r["customer"]) > 200 or len(r.get("contact", "")) > 200:
        return "A value is too long. The id may have 100 characters, customer and contact 200."
    if not re.fullmatch(r"[A-Za-z]{2}", r["country"]):
        return "Write the country as two letters, such as DE."
    if right := {"EL": "GR", "UK": "GB"}.get(r["country"].upper()):
        return f"Write {right} for this country."
    if not re.fullmatch(r"[0-9]{1,7}", r["units"]):
        return "Write units as a whole number without points, commas or spaces, up to 9999999."
    if r.get("confidence") and r["confidence"].lower() not in CONFIDENCE:
        return "Confidence is confirmed, likely or unknown."
    return None
