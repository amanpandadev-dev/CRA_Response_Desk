#!/usr/bin/env python3
"""Creates the fictional manufacturer Brevaria Motion with every company role and fills it from an ERP on Supabase.

  python scripts/new_company.py                                       the local mock (see "Connect an ERP" in docs/runbook.md)
  SUPABASE_KEY=... python scripts/new_company.py --erp https://REF.supabase.co   a real project with the two files from supabase/

It ends with an early warning that waits for an approver, so two people in two browsers can watch each other's work. Demo mode
only. Everyone uses the shared demo password. It runs once per database: a second run stops because the company exists.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
from datetime import timedelta

from walkthrough import PASSWORD, ROOT, Person, settled

SLUG = "brevaria"
ADMIN = ("elena.conti", "Elena Conti")
PEOPLE = [
    ("marco.riva", "Marco Riva", "analyst", []),
    ("chiara.fontana", "Chiara Fontana", "analyst", ["backup_analyst"]),
    ("giulia.ferri", "Giulia Ferri", "approver", ["representative"]),
    ("paolo.greco", "Paolo Greco", "approver", ["backup_approver"]),
    ("sara.vitale", "Sara Vitale", "approver", ["manager"]),
    ("luca.moretti", "Luca Moretti", "auditor", []),
]
CVE = "CVE-2021-44228"
BY_HAND = {
    "title": f"{CVE}: exploited vulnerability in log4j-core, affecting DR-40 2.3",
    "summary": "Brevaria Motion became aware of an exploited vulnerability in log4j-core, a part of the drive controller DR-40 2.3. A device at a customer opened an unknown connection to the internet.",
    "general_information": f"{CVE} is a flaw in log4j-core that lets an attacker run code on the device.",
}


def mail(name: str) -> str:
    return f"{name}@brevaria.example"


def mock_key() -> str:
    """The secret key of the local mock: a token for its read role, signed with ERP_MOCK_SECRET from .env."""
    lines = (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []
    secret = os.environ.get("ERP_MOCK_SECRET") or next((x.split("=", 1)[1].strip() for x in lines if x.startswith("ERP_MOCK_SECRET=")), "")
    if not secret:
        raise SystemExit("ERP_MOCK_SECRET is not set in .env.")

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    head = b64(b'{"alg":"HS256","typ":"JWT"}') + "." + b64(b'{"role":"service_role"}')
    return head + "." + b64(hmac.new(secret.encode(), head.encode(), hashlib.sha256).digest())


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--url", default="http://localhost:8080")
    a.add_argument("--erp", default="http://erp-api:3000", help="address of the ERP, as the Desk sees it")
    args = a.parse_args()
    url, real = args.url.rstrip("/"), args.erp.startswith("https://")
    key = os.environ.get("SUPABASE_KEY", "") if real else mock_key()
    if not key:
        raise SystemExit("Put the secret key of the Supabase project in SUPABASE_KEY.")

    boss = Person(url, "platform", "admin@platform.example")
    new = boss.post("/companies", name="Brevaria Motion", slug=SLUG, timezone="Europe/Rome", person=ADMIN[1], email=mail(ADMIN[0]))
    boss.post("/password/set", code=new["code"], password=PASSWORD)
    print("Company created by the product admin.", flush=True)

    admin = Person(url, SLUG, mail(ADMIN[0]))
    admin.patch("/admin/settings", legal_name="Brevaria Motion S.r.l.", address="Via dei Torni 12, 40100 Bologna, Italy", contact_email="psirt@brevaria.example",
                main_establishment="IT", establishment_basis="Decisions on product cybersecurity are taken in Bologna, Italy.")
    for name, full, role, duties in PEOPLE:
        admin.post("/admin/users", email=mail(name), name=full, role=role, duties=duties, password=PASSWORD)
    admin.put("/admin/integrations/servicenow", enabled=True)
    print(f"{len(PEOPLE) + 1} people added.", flush=True)

    admin.put("/admin/integrations/supabase", enabled=True, url=args.erp, token=key)
    got = admin.post("/installed-base/sync")
    print("Read from the ERP:", json.dumps(got["new"]), flush=True)
    if got["problems"]:
        print("Not used:", *got["problems"], sep="\n  ")

    analyst = Person(url, SLUG, mail("marco.riva"))
    same = [s["id"] for s in analyst.get("/signals") if s["status"] == "new" and s["cve"] == CVE]
    cid = analyst.post("/cases", title="Log4Shell in the DR-40 log service", cve=CVE, signals=same)["id"]
    for m in settled(analyst, cid)["matches"]:
        if m["status"] == "suggested":
            analyst.post(f"/matches/{m['id']}/decide", accept=m["component_name"].endswith("log4j-core"), reason="Compared with the build record of the DR-40.")
    analyst.post(f"/cases/{cid}/classify", kind="vulnerability", in_scope=True, reason="Exploited part in a product on the EU market, with signs of an attack at a customer.")
    analyst.post(f"/cases/{cid}/awareness", aware_at=(analyst.now() - timedelta(minutes=30)).isoformat(), evidence="The vulnerability list and the customer's report show that a DR-40 was attacked.")
    analyst.post(f"/cases/{cid}/csirt", country="IT")
    analyst.post(f"/cases/{cid}/reports/early_warning")
    report = next(r for r in settled(analyst, cid)["report_list"] if r["stage"] == "early_warning")
    for k, f in report["fields"].items():
        if k in BY_HAND and (not f["value"] or f["stale"]):
            analyst.put(f"/reports/{report['id']}/fields/{k}", value=BY_HAND[k])
    analyst.post(f"/reports/{report['id']}/submit")
    print(f"The early warning waits for an approver: {url}/approvals\n\nOrganisation: {SLUG}. Everyone uses the shared demo password.")
    for name, role in [(ADMIN[0], "company admin"), *((n, f"{r}{', ' + ', '.join(d).replace('_', ' ') if d else ''}") for n, _, r, d in PEOPLE)]:
        print(f"  {mail(name):<34}{role}")


if __name__ == "__main__":
    main()
