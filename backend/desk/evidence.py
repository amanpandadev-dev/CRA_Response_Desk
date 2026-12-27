"""The packet a person pastes into the ENISA platform, and the evidence pack an auditor takes away."""

import html
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from . import cases, clock, ledger, records, reports, storage
from .db import Ctx
from .errors import DeskError
from .library import SCHEMA, fields_for, stage_label


def packet(ctx: Ctx, report_id: UUID) -> dict:
    r = reports.load(ctx, report_id)
    if r["status"] not in ("approved", "filed"):
        raise DeskError("The packet is made from the approved copy. This report is not approved yet.")
    case = ctx.get("The case", "SELECT * FROM cases WHERE id=%s", r["case_id"])
    names = {u["id"]: u["name"] for u in ctx.all("SELECT id, name FROM users")}
    values = r["locked_content"]["fields"]
    if records.wording_hash(r["locked_content"]) != r["locked_hash"]:
        raise DeskError("The locked copy does not match its approval. Do not file it. Verify the ledger.")
    rows = [{"key": f["key"], "label": f["label"], "value": values.get(f["key"]) or ""} for f in fields_for(r["stage"], case["kind"])]
    to = r["locked_content"].get("csirt") or (case["csirt_country"] if r["status"] == "approved" else None)  # a filed report keeps the authority it went to
    csirt = reports.recipient(to) if to else None
    text = "\n\n".join(f"{x['label']}\n{x['value'] or '(leave empty)'}" for x in rows)
    return {"report_id": r["id"], "case_ref": case["ref"], "stage": r["stage"], "label": stage_label(r["stage"]), "revision": r["revision"], "schema_version": r["schema_version"], "csirt": csirt,
            "fields": rows, "text": text, "content_hash": r["locked_hash"], "approved_by": names.get(r["approved_by"]), "approved_at": r["approved_at"], "note": SCHEMA["note"]}


README = """How to check this pack without the Desk

Run this in the unpacked folder. It needs Python 3.9 or later and sends nothing anywhere:

  python3 verify.py

It checks that
1. every file here has the SHA-256 that manifest.json lists, and that no file was added.
2. every entry in ledger.jsonl has the right hash:  sha256(prev_hash + body), where body is this JSON list, written
   without spaces, with keys sorted, in UTF-8:

     [tenant_id, seq, at, actor, actor_id, role, action, object_type, object_id, case_id, payload]

   payload is the text exactly as stored. An empty actor_id or case_id is written as "".
3. the case, its facts, sources, deadlines, matches, decisions, reports, receipts and proof files say what the ledger
   entries of this case recorded.

What this cannot tell you: a person who rewrites every file here, the ledger and verify.py included, can make a
different pack that agrees with itself. So compare two values with the organisation's own Desk. Its ledger holds an
entry evidence.exported for this pack. "sha256" there is the hash of the zip file as you received it, and
"manifest_sha256" is the hash of manifest.json, which verify.py prints.

The ledger is one chain for the whole organisation. This pack holds only the entries of this case, so the numbers have
gaps where other cases were worked on. An entry that was left out shows only if a record here depends on it.
"""
VERIFY = '''"""Checks this evidence pack. Run it in the unpacked folder. It needs only Python 3.9 or later and sends nothing anywhere."""
import json
import pathlib
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from records import Story, canonical, check, sha256  # noqa: E402

here, bad = pathlib.Path(__file__).resolve().parent, []
load = lambda name: json.loads((here / name).read_text("utf-8"))
manifest = load("manifest.json")
for name, want in manifest["files"].items():
    if not (here / name).is_file() or sha256((here / name).read_bytes()) != want:
        bad.append(f"{name} is missing or was changed.")
for f in sorted(here.rglob("*")):
    name = f.relative_to(here).as_posix()
    if f.is_file() and name not in manifest["files"] and name != "manifest.json" and f.name != ".DS_Store" and "__pycache__" not in name:
        bad.append(f"{name} is not part of this pack.")

entries, story, before = [json.loads(x) for x in (here / "ledger.jsonl").read_text("utf-8").split("\\n") if x], Story(), None
for e in entries:
    body = [e["tenant_id"], e["seq"], e["at"], e["actor"], e["actor_id"] or "", e["role"], e["action"], e["object_type"], e["object_id"], e["case_id"] or "", e["payload"]]
    if sha256(e["prev_hash"] + canonical(body)) != e["hash"]:
        bad.append(f"Ledger entry {e['seq']} was changed.")
    if before and (e["seq"] <= before["seq"] or (before["seq"] + 1 == e["seq"] and before["hash"] != e["prev_hash"])):
        bad.append(f"Ledger entry {e['seq']} does not follow entry {before['seq']}.")
    before = e
    story.add(e)

case = load("case.json")
reports = [load(f"reports/{f.name}") for f in sorted((here / "reports").glob("*.json"))] if (here / "reports").is_dir() else []


def proof(r):
    f = here / "proof" / f"{r['stage']}-r{r['revision']}-{r['filing']['proof_name']}"
    return sha256(f.read_bytes()) if f.is_file() else None


bad += [text for _, text in check(story, {
    "cases": [case], "clocks": [{**k, "case_id": case["id"]} for k in case["clocks"]], "matches": case["matches"], "findings": case["findings"], "awareness": case["awareness"],
    "differences": case["differences"], "tickets": case["tickets"], "documents": load("sources.json"),
    "facts": [{**f, "case_id": case["id"]} for f in load("facts.json") if f["superseded_at"] is None],
    "reports": [{**r, "fields": {k: v["value"] for k, v in r["fields"].items()}} for r in reports],
    "decisions": [{**d, "report_id": r["id"]} for r in reports for d in r["decisions"]],
    "filings": [{**r["filing"], "proof_on_disk": proof(r)} for r in reports if r["filing"]],
})]
print("\\n".join(bad) if bad else f"All good: {len(entries)} ledger entries, {len(story.filed)} filed reports and every file match.")
print(f"\\nNow compare with the entry evidence.exported in the Desk. manifest_sha256: {sha256((here / 'manifest.json').read_bytes())}")
sys.exit(bool(bad))
'''


def pack(ctx: Ctx, case_id: UUID) -> tuple[str, bytes]:
    b = cases.bundle(ctx, case_id)
    check = ledger.verify(ctx.conn, ctx.tenant_id)
    entries = ctx.all("SELECT tenant_id, seq, at, actor, actor_id, role, action, object_type, object_id, case_id, payload, prev_hash, hash FROM ledger WHERE case_id=%s ORDER BY seq", case_id)
    calls = ctx.all("SELECT * FROM ai_calls WHERE case_id=%s ORDER BY created_at", case_id)
    files: dict[str, bytes] = {}

    def put(name: str, value: object) -> None:
        files[name] = json.dumps(json.loads(ledger.canonical(value)), indent=2, ensure_ascii=False).encode()

    stored = {"clocks": ctx.all("SELECT stage, starts_at, due_at, rule_id, rule_version, state, met_at FROM clocks WHERE case_id=%s ORDER BY due_at", case_id)}
    put("case.json", {k: stored.get(k, b[k]) for k in ("id", "ref", "title", "kind", "kind_reason", "in_scope", "scope_reason", "status", "cve", "csirt_country", "csirt_reason", "opened_at", "closed_at", "close_reason", "clocks", "awareness", "matches", "findings", "differences", "tickets", "links")})
    put("facts.json", ctx.all("SELECT key, value, source, origin, reason, created_at, superseded_at FROM facts WHERE case_id=%s ORDER BY key, created_at", case_id))
    put("sources.json", b["documents"])
    for r in b["report_list"]:
        base = f"reports/{r['stage']}-r{r['revision']}"
        put(f"{base}.json", r)
        if r["status"] in ("approved", "filed"):
            files[f"{base}.txt"] = packet(ctx, r["id"])["text"].encode()
        if r["filing"]:
            try:  # an auditor needs the pack most when something is wrong, so a lost proof does not stop it
                meta, raw = storage.read(ctx, r["filing"]["proof_file_id"])
                files[f"proof/{r['stage']}-r{r['revision']}-{meta['name']}"] = raw
            except DeskError as e:
                files[f"proof/{r['stage']}-r{r['revision']}-MISSING.txt"] = f"The proof file could not be read. {e.message}".encode()
    files["verify.py"], files["records.py"], files["READ-ME.txt"] = VERIFY.encode(), Path(records.__file__).read_bytes(), README.encode()
    files["ledger.jsonl"] = "\n".join(ledger.canonical(e) for e in entries).encode()
    files["ai_calls.jsonl"] = "\n".join(ledger.canonical(c) for c in calls).encode()
    put("ledger-verification.json", {"checked_at": clock.now(), "checked_by": ctx.actor, "scope": "The whole ledger of this organisation, not only this case", **check})
    files["summary.html"] = _summary(b, check, len(entries)).encode()
    put("manifest.json", {"case": b["ref"], "made_at": clock.now(), "made_by": ctx.actor, "files": {n: ledger.sha256(c) for n, c in sorted(files.items())}})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, raw in files.items():
            z.writestr(name, raw)
    data = buf.getvalue()
    ctx.log("evidence.exported", "case", case_id, case_id, files=len(files), sha256=ledger.sha256(data), manifest_sha256=ledger.sha256(files["manifest.json"]), ledger_ok=check["ok"])
    return f"{b['ref']}-evidence.zip", data


def _utc(at: datetime | str | None) -> str:
    if not at:
        return ""
    at = datetime.fromisoformat(at) if isinstance(at, str) else at
    return at.astimezone(UTC).strftime("%-d %b %Y, %H:%M")


def _summary(b: dict, check: dict, entries: int) -> str:
    e = lambda x: html.escape(str(x if x is not None else ""))  # noqa: E731
    words = {"met": "filed on time", "met_late": "FILED LATE", "overdue": "OVERDUE"}
    clocks = "".join(f"<tr><td>{e(stage_label(c['stage']))}</td><td>{_utc(c['due_at'])}</td><td>{_utc(c['met_at'])}</td><td>{e(words.get(c['state'], c['state']))}</td></tr>" for c in b["clocks"])
    reps = "".join(f"<tr><td>{e(r['label'])} {'(update)' if r['revision'] > 1 else ''}</td><td>{e(r['status'])}</td><td>{e(r['approved_by_name'])}</td><td>{e(r['filing']['receipt_ref'] if r['filing'] else '')}</td><td><code>{e((r['locked_hash'] or '')[:16])}</code></td></tr>" for r in b["report_list"])
    state = "The ledger verifies." if check["ok"] else "THE LEDGER DOES NOT VERIFY. See ledger-verification.json."
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>{e(b['ref'])} evidence summary</title>
<style>body{{font:15px/1.5 system-ui;max-width:52rem;margin:3rem auto;padding:0 1rem}}table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:.4rem;border-bottom:1px solid #ccc}}</style>
<h1>{e(b['ref'])}: {e(b['title'])}</h1><p>{e(cases.KINDS.get(b['kind'] or '', 'Not classified'))}. Status: {e(b['status'])}. Became aware: {_utc(b['aware_at']) or 'not recorded'}{' (UTC)' if b['aware_at'] else ''}.</p>
<h2>Deadlines</h2><table><tr><th>Report<th>Due (UTC)<th>Filed (UTC)<th>State</tr>{clocks}</table>
<h2>Reports</h2><table><tr><th>Report<th>Status<th>Approved by<th>Receipt<th>Content hash</tr>{reps}</table>
<h2>Proof</h2><p>{e(state)} {entries} ledger entries concern this case. manifest.json lists the SHA-256 of every file here, and READ-ME.txt says how to check it all yourself.</p></html>"""
