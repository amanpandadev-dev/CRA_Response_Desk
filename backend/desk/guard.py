"""Deterministic checks on wording. Every identifier, number, date, country and product must come from a fact."""

import re
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from .library import COUNTRIES, FACTS

IDENT = re.compile(r"\b(?:CVE-\d{4}-\d{4,}|GHSA(?:-[a-z0-9]{4}){3}|EUVD-\d{4}-\d+)\b", re.I)
URL = re.compile(r"(?:https?://|www\.)\S+|\b\S+@\S+\.\w+", re.I)
NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
OTHER_COUNTRIES = ["United Kingdom", "Switzerland", "Norway", "Iceland", "Liechtenstein", "United States", "China", "Russia", "Ukraine", "Turkey", "India", "Iran", "North Korea", "Israel", "Japan"]
FORBIDDEN = re.compile(r"exceptional circumstances", re.I)


def fact_text(key: str, value: Any) -> str:
    """How a fact reads in a report."""
    kind = FACTS.get(key, {}).get("type")
    if value is None:
        return ""
    if kind == "countries":
        return ", ".join(COUNTRIES.get(c, c) for c in value)
    if kind == "list":
        return ", ".join(value)
    if kind == "datetime":
        return datetime.fromisoformat(value).strftime("%-d %B %Y, %H:%M UTC")
    return str(value)


def _support(facts: dict[str, Any]) -> str:
    out = []
    for key, value in facts.items():
        out.append(fact_text(key, value))
        if FACTS.get(key, {}).get("type") == "datetime":
            d = datetime.fromisoformat(value)
            out += [d.strftime(f) for f in ("%Y-%m-%d", "%d %B %Y", "%-d %b %Y", "%B %-d, %Y", "%H:%M", "%H:%M:%S")]
    return " \n ".join(out).lower()


def unsupported(text: str, facts: dict[str, Any], known_names: Iterable[str] = ()) -> list[str]:
    """Things the text states that no given fact supports. known_names: every product code the tenant has."""
    base, bad = _support(facts), []
    rest = text
    for pattern in (IDENT, URL):
        for m in pattern.findall(rest):
            if m.lower().rstrip(".,;)") not in base:
                bad.append(m)
        rest = pattern.sub(" ", rest)
    names = [*COUNTRIES.values(), *OTHER_COUNTRIES, *known_names]
    for name in sorted(names, key=len, reverse=True):
        pat = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.I)
        if pat.search(rest):
            if not re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", base):
                bad.append(name)
            rest = pat.sub(" ", rest)
    numbers = {n.strip(".,:") for n in NUMBER.findall(base)}
    for n in NUMBER.findall(rest):
        if n.strip(".,:") not in numbers:
            bad.append(n)
    return list(dict.fromkeys(bad))
