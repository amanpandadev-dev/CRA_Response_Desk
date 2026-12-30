#!/usr/bin/env python3
"""Onboards the fictional manufacturer Nordhaven Controls and takes one vulnerability from signal to closed case.

  python scripts/walkthrough.py            on http://localhost:8080
  python scripts/walkthrough.py --url URL  on another copy

Every step goes through the same web API as the browser, signed in as the person who does it. The first is the product admin
of the platform team, who must exist with the shared demo password: the demo seed adds that account. The people are in synthetic-data/walkthrough.json; they use the shared demo
password. Demo mode only. Standard library only. It runs once per database: a second run stops because the company exists.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import struct
import time
import urllib.error
import urllib.request
import uuid
import zlib
from datetime import datetime, timedelta

ROOT = pathlib.Path(__file__).parents[1]
DATA = ROOT / "synthetic-data"
CVE = "CVE-2022-22965"


def read(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


PLAN, PASSWORD = read("walkthrough.json"), read("demo-users.json")["password"]


def receipt_picture() -> bytes:
    """A small blank PNG that stands in for a screenshot of the platform's receipt."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress((b"\0" + b"\xff" * 8) * 8)) + chunk(b"IEND", b"")


class Person:
    """One signed-in person."""

    def __init__(self, url: str, organisation: str, email: str):
        self.url, self.cookie, self.csrf = url + "/api", "", ""
        self.post("/login", organisation=organisation, email=email, password=PASSWORD)
        self.csrf = self.get("/me")["csrf"]

    def send(self, method: str, path: str, data: bytes | None = None, kind: str = "application/json"):
        ask = urllib.request.Request(self.url + path, data, {"Cookie": self.cookie, "X-CSRF-Token": self.csrf, "Content-Type": kind}, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(ask, timeout=60) as r:  # noqa: S310
                self.cookie = (r.headers.get("Set-Cookie") or self.cookie).split(";")[0]
                raw = r.read()
                return json.loads(raw) if "json" in r.headers.get("Content-Type", "") else raw
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{method} {path} was refused with {e.code}: {e.read().decode(errors='replace')[:600]}") from None

    def get(self, path: str):
        return self.send("GET", path)

    def post(self, path: str, **body):
        return self.send("POST", path, json.dumps(body).encode())

    def put(self, path: str, **body):
        return self.send("PUT", path, json.dumps(body).encode())

    def patch(self, path: str, **body):
        return self.send("PATCH", path, json.dumps(body).encode())

    def form(self, path: str, file_field: str, name: str, raw: bytes, **fields):
        mark = uuid.uuid4().hex
        out = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
        out += f'--{mark}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + raw
        return self.send("POST", path, out + f"\r\n--{mark}--\r\n".encode(), f"multipart/form-data; boundary={mark}")

    def now(self) -> datetime:
        return datetime.fromisoformat(self.get("/me")["now"].replace("Z", "+00:00"))


def settled(who: Person, cid: str, seconds: int = 240) -> dict:
    """The case once no AI work is waiting or running."""
    end = time.monotonic() + seconds
    while True:
        case = who.get(f"/cases/{cid}")
        if not any(j["status"] in ("queued", "running") for j in case["jobs"]):
            return case
        if time.monotonic() > end:
            raise SystemExit("The AI step did not finish in time. The case is open in the Desk, so a person can go on by hand.")
        time.sleep(1)


# What the analyst writes when the AI leaves a field open.
BY_HAND = {
    "title": f"{CVE}: exploited vulnerability in spring-beans, affecting PC-300 3.1",
    "summary": "Nordhaven Controls became aware of an exploited vulnerability in spring-beans, a part of the pump controller PC-300 3.1. A customer reported an administrator login that nobody recognises.",
    "general_information": f"{CVE} is a flaw in spring-beans that lets an attacker run code on the device. The part is used in the web console of the PC-300 3.1.",
    "initial_assessment": "The severity is critical. The affected version is installed at customers in several Member States.",
    "description": f"{CVE} is a critical flaw in spring-beans that lets an attacker run code on the PC-300 3.1. A customer reported an administrator login that nobody recognises.",
    "corrective_measures": "A corrected firmware for the PC-300 was released to all customers. It contains a fixed spring-beans.",
    "user_actions": "Install the corrected firmware. Until then, block access to the web console from outside the plant network.",
    "what_happened": "An exploited vulnerability was found in a part of the PC-300 web console.",
    "what_to_do": "Install the corrected firmware. Until then, block access to the web console from outside the plant network.",
}


def walk(url: str):
    """Yields (scene, person, page) after each scene, so a caller can look at the Desk in between."""
    org = PLAN["slug"]
    # 1. The product admin creates the company. Its first admin gets a link and chooses a password with it.
    boss = Person(url, "platform", "admin@platform.example")
    new = boss.post("/companies", name=PLAN["name"], slug=org, timezone=PLAN["timezone"], person=PLAN["admin"]["name"], email=PLAN["admin"]["email"])
    yield "00-company-created", "admin@platform.example", "/companies"
    boss.post("/password/set", code=new["code"], password=PASSWORD)
    admin = Person(url, org, PLAN["admin"]["email"])
    yield "01-first-sign-in", PLAN["admin"]["email"], "/admin"

    # 2. The admin fills in the company, its people, products, parts lists and customer records.
    admin.patch("/admin/settings", **PLAN["profile"])
    admin.put("/admin/integrations/servicenow", enabled=True)
    yield "02-profile", PLAN["admin"]["email"], "/admin"
    for p in PLAN["people"]:
        admin.post("/admin/users", **p, password=PASSWORD)
    yield "03-people", PLAN["admin"]["email"], "/admin"
    for p in PLAN["products"]:
        pid = admin.post("/products", code=p["code"], name=p["name"])["id"]
        vid = admin.post(f"/products/{pid}/versions", version=p["version"])["id"]
        admin.form(f"/versions/{vid}/sbom", "file", p["sbom"], (DATA / "sboms" / p["sbom"]).read_bytes())
    yield "04-parts-lists", PLAN["admin"]["email"], "/products"
    admin.post("/installed-base/sync")
    yield "05-customers", PLAN["admin"]["email"], "/products"

    analyst, approver, filer, auditor = (Person(url, org, f"{n}@nordhaven.example") for n in ("mikkel.dahl", "anders.bech", "sofie.krag", "ida.lund"))
    MIKKEL, ANDERS, SOFIE, IDA = (f"{n}@nordhaven.example" for n in ("mikkel.dahl", "anders.bech", "sofie.krag", "ida.lund"))

    # 3. Signals arrive: one from the public lists, two typed in.
    analyst.post("/feeds/scan")
    analyst.post("/signals", source="ticket", title="Unknown admin login on our PC-300", reporter="Vandværk Øst (fictional)", body=(
        "Hello support, our pump controller PC-300 with firmware 3.1 shows an unknown admin login at 03:20 last night. Nobody from our team was working then. "
        "The web console was open to the internet. Can you check whether we were attacked?"))
    analyst.post("/signals", source="customer", title="Display too dark on the VT-7", reporter="Hafenwerke Kiel (fictional)", body="The display of our valve terminal VT-7 is hard to read in sunlight. Can the brightness be changed?")
    yield "06-signals", MIKKEL, "/signals"

    # 4. Triage.
    inbox = {s["title"]: s for s in analyst.get("/signals") if s["status"] == "new"}
    feed, ticket = next(s for s in inbox.values() if s["cve"] == CVE), inbox["Unknown admin login on our PC-300"]
    analyst.post(f"/signals/{inbox['Display too dark on the VT-7']['id']}/dismiss", reason="A question about display brightness. No security issue.")
    cid = analyst.post("/cases", title="Spring flaw in the PC-300 web console", cve=CVE, signals=[feed["id"]])["id"]
    analyst.post(f"/cases/{cid}/signals/{ticket['id']}")
    yield "07-case-opened", MIKKEL, f"/cases/{cid}/overview"

    # 5. Which products are affected?
    settled(analyst, cid)
    yield "08-matches", MIKKEL, f"/cases/{cid}/evidence"
    analyst.post(f"/cases/{cid}/documents", kind="engineering", title="Build record of the SG-20", origin="Firmware team", body="The SG-20 firmware 1.4 was built with spring-beans 5.3.39. The parts list tool left the version out.")
    for m in analyst.get(f"/cases/{cid}")["matches"]:
        if m["code"] == "PC-300":
            analyst.post(f"/matches/{m['id']}/decide", accept=True)
        else:
            analyst.post(f"/matches/{m['id']}/decide", accept=False, reason="The build record shows spring-beans 5.3.39, which contains the fix.", why="this_version")
    yield "09-matches-decided", MIKKEL, f"/cases/{cid}/evidence"

    # 6. Was the product attacked?
    analyst.post(f"/cases/{cid}/investigate")
    case = settled(analyst, cid)
    yield "10-finding", MIKKEL, f"/cases/{cid}/evidence"
    finding = next(iter(case["findings"]), None)
    if finding and finding["conclusion"] == "exploited":
        analyst.post(f"/findings/{finding['id']}/decide", accept=True)
    elif finding:
        analyst.post(f"/findings/{finding['id']}/decide", accept=False, conclusion="exploited", reason="The customer reports an admin login that nobody recognises on an affected version.")
    analyst.post(f"/cases/{cid}/classify", kind="vulnerability", in_scope=True, reason="Exploited part in a product on the EU market, with signs of an attack at a customer.")
    analyst.post(f"/cases/{cid}/awareness", aware_at=(analyst.now() - timedelta(minutes=40)).isoformat(), evidence="The customer's login record and our parts list showed that the affected PC-300 was attacked.")
    analyst.post(f"/cases/{cid}/csirt", country="DK")
    yield "11-clock-runs", MIKKEL, f"/cases/{cid}/overview"

    def prepare(stage: str) -> dict:
        analyst.post(f"/cases/{cid}/reports/{stage}")
        report = next(r for r in settled(analyst, cid)["report_list"] if r["stage"] == stage)
        for key in sorted(k for k, f in report["fields"].items() if k in BY_HAND and (not f["value"] or f["stale"])):
            analyst.put(f"/reports/{report['id']}/fields/{key}", value=BY_HAND[key])
        return report

    def current(stage: str) -> tuple[dict, dict]:
        case = settled(approver, cid)
        return case, next(r for r in case["report_list"] if r["stage"] == stage)

    def approve(stage: str) -> None:
        case, r = current(stage)
        approver.post(f"/reports/{r['id']}/approve", content_hash=r["content_hash"], csirt_country=case["csirt_country"])

    def file(stage: str, receipt: str) -> None:
        r = current(stage)[1]
        filer.form(f"/reports/{r['id']}/file", "proof", f"{receipt}.png", receipt_picture(), receipt=receipt, filed_at=filer.now().isoformat(), content_hash=r["content_hash"])

    # 7. The early warning, due 24 hours after awareness.
    r = prepare("early_warning")
    yield "12-early-warning-draft", MIKKEL, f"/cases/{cid}/reports/early_warning"
    analyst.post(f"/reports/{r['id']}/submit")
    yield "13-approval", ANDERS, "/approvals"
    yield "14-approver-reads", ANDERS, f"/cases/{cid}/reports/early_warning"
    approve("early_warning")
    yield "15-ready-to-file", SOFIE, f"/cases/{cid}/reports/early_warning"
    file("early_warning", "SRP-SYN-0501")
    yield "16-filed", SOFIE, f"/cases/{cid}/reports/early_warning"

    # 8. Engineering gets a ticket, and the facts for the 72-hour notification come in.
    tid = analyst.post(f"/cases/{cid}/tickets", integration="servicenow", title="Update spring-beans in the PC-300 firmware", body=f"{CVE}: replace spring-beans 5.3.17 with a fixed version and release a new firmware for the PC-300.")["id"]
    yield "17-ticket", ANDERS, "/approvals"
    approver.post(f"/tickets/{tid}/decide", accept=True)

    def fact(key: str, value: str, source: str) -> None:
        analyst.post(f"/cases/{cid}/facts", key=key, value=value, source=source)

    fact("corrective_measure", "The web console is switched off by default and a corrected firmware is being tested.", "Firmware team")
    fact("user_mitigation", "Block access to the web console from outside the plant network.", "Firmware team")
    yield "18-facts", MIKKEL, f"/cases/{cid}/facts"
    r = prepare("notification")
    analyst.post(f"/reports/{r['id']}/submit")
    approve("notification")
    file("notification", "SRP-SYN-0502")
    yield "19-notification", SOFIE, f"/cases/{cid}/reports/notification"

    # 9. The fix is out: tell customers and file the final report.
    analyst.post(f"/cases/{cid}/facts", key="corrective_measure", value="A corrected firmware for the PC-300 was released to all customers.", source="Release note", reason="The corrected firmware is released.")
    fact("fix_available_at", analyst.now().replace(second=0, microsecond=0).isoformat(), "Release note")
    case = settled(analyst, cid)
    for d in case["differences"]:
        if not d["decision"]:
            analyst.post(f"/differences/{d['id']}/decide", decision="next_report", reason="The final report follows today and states the new measure.")
    r = prepare("user_advisory")
    analyst.post(f"/reports/{r['id']}/submit")
    approve("user_advisory")
    yield "20-customer-advice", MIKKEL, f"/cases/{cid}/reports/user_advisory"
    r = prepare("final_report")
    analyst.post(f"/reports/{r['id']}/submit")
    approve("final_report")
    file("final_report", "SRP-SYN-0503")
    yield "21-final-report", SOFIE, f"/cases/{cid}/reports/final_report"
    analyst.post(f"/cases/{cid}/close", reason="All three reports are filed and the corrected firmware is released.")
    yield "22-closed", MIKKEL, f"/cases/{cid}/overview"

    # 10. Proof.
    check = auditor.get("/ledger/verify")
    if not check["ok"]:
        raise SystemExit(f"The ledger does not verify: {check['problems']}")
    if not auditor.get(f"/cases/{cid}/evidence-pack").startswith(b"PK"):
        raise SystemExit("The evidence pack is not a zip file.")
    yield "23-proof", IDA, f"/cases/{cid}/proof"
    yield "24-ledger", IDA, "/ledger"


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--url", default="http://localhost:8080")
    args = a.parse_args()
    for scene, person, page in walk(args.url.rstrip("/")):
        print(f"{scene:<24} {person:<32} {page}", flush=True)
    print(f"\nDone. Sign in at {args.url} as any of these people, at the organisation “{PLAN['slug']}”, with the shared demo password.")


if __name__ == "__main__":
    main()
