"""Versioned rules and field lists. ENISA has changed its glossary several times, so these are data, not code."""

import json
from pathlib import Path

HERE = Path(__file__).parent
OBLIGATIONS = json.loads((HERE / "obligations.json").read_text())
SCHEMA = json.loads((HERE / "report_schema.json").read_text())
CSIRTS = json.loads((HERE / "csirts.json").read_text())
HELP = json.loads((HERE / "help.json").read_text())["articles"]

STAGES = ("early_warning", "notification", "final_report", "user_advisory")
FILED_STAGES = STAGES[:3]
FACTS = SCHEMA["facts"]
COUNTRIES = {code: v[0] for code, v in CSIRTS["countries"].items()}


def stage_label(stage: str) -> str:
    return OBLIGATIONS["stages"].get(stage, {"label": "User advisory"})["label"]


def fields_for(stage: str, kind: str) -> list[dict]:
    return [f for f in SCHEMA["stages"][stage] if f.get("only") in (None, kind)]


def country_name(code: str) -> str:
    return COUNTRIES.get(code, code)


def suggest_csirt(tenant: dict, by_country: list[dict]) -> dict | None:
    """Article 14(7) order: main establishment first, then where most users are. Always confirmed by a person."""
    country = tenant["main_establishment"]
    if country in COUNTRIES:
        why = tenant["establishment_basis"] or f"{country_name(country)} is recorded as the manufacturer's main establishment."
        return {"country": country, "csirt": CSIRTS["countries"][country][1], "why": why, "basis": "main_establishment"}
    users = [r for r in by_country if r["country"] in COUNTRIES]
    if users:
        top = max(users, key=lambda r: r["units"])
        return {"country": top["country"], "csirt": CSIRTS["countries"][top["country"]][1], "basis": "most_users",
                "why": f"No main establishment in the EU is recorded. {country_name(top['country'])} has the most installed units ({top['units']}). "
                       "An authorised representative, importer or distributor would come first, so check those."}
    return None
