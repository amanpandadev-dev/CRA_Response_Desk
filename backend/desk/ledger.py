"""Tamper-evident record of every action. One hash chain per tenant.

hash = sha256(prev_hash + canonical JSON of every column), so editing, reordering or removing an entry breaks the chain.
A signed checkpoint of the latest hash is written outside the database, because someone who can rewrite the whole
table could also rebuild the chain.
"""

import hashlib
import hmac
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from . import clock, records
from .config import settings

GENESIS = "0" * 64


def canonical(value: Any) -> str:
    def default(v: Any) -> Any:
        if isinstance(v, datetime):
            return clock.iso(v)
        return str(v)

    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=default)


def sha256(text: str | bytes) -> str:
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


def entry_hash(prev: str, e: dict) -> str:
    body = canonical(
        [str(e["tenant_id"]), e["seq"], clock.iso(e["at"]), e["actor"], str(e["actor_id"] or ""), e["role"],
         e["action"], e["object_type"], e["object_id"], str(e["case_id"] or ""), e["payload"]]
    )
    return sha256(prev + body)


def append(conn, tenant_id: UUID, *, actor: str, actor_id: UUID | None, role: str, action: str, object_type: str,
           object_id: Any, case_id: UUID | None = None, payload: dict | None = None) -> dict:
    # Serialises writers of one tenant's chain until commit; other tenants are unaffected.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 7))", (str(tenant_id),))
    last = conn.execute("SELECT seq, hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
    e = {
        "tenant_id": tenant_id, "seq": (last["seq"] + 1) if last else 1, "at": clock.now(), "actor": actor,
        "actor_id": actor_id, "role": role, "action": action, "object_type": object_type,
        "object_id": str(object_id), "case_id": case_id, "payload": canonical(payload or {}),
    }
    e["prev_hash"] = last["hash"] if last else GENESIS
    e["hash"] = entry_hash(e["prev_hash"], e)
    conn.execute(
        """INSERT INTO ledger (tenant_id, seq, at, actor, actor_id, role, action, object_type, object_id, case_id,
                               payload, prev_hash, hash)
           VALUES (%(tenant_id)s, %(seq)s, %(at)s, %(actor)s, %(actor_id)s, %(role)s, %(action)s, %(object_type)s,
                   %(object_id)s, %(case_id)s, %(payload)s, %(prev_hash)s, %(hash)s)""", e)
    return e


def verify(conn, tenant_id: UUID) -> dict:
    """Recompute the chain, the AI payloads it points at and the records it speaks about, and compare with the external checkpoint."""
    prev, seq, problems = GENESIS, 0, []
    hashes: dict[int, str] = {}
    pointers: dict[str, dict] = {}
    story = records.Story()
    with conn.cursor(name="ledger_verify") as cur:
        cur.itersize = 2000
        cur.execute("SELECT * FROM ledger ORDER BY seq")
        for e in cur:
            seq += 1
            if e["seq"] != seq:
                problems.append({"seq": e["seq"], "problem": f"Entry {seq} is missing."})
                seq = e["seq"]
            if e["prev_hash"] != prev:
                problems.append({"seq": e["seq"], "problem": "Does not follow the entry before it."})
            if entry_hash(e["prev_hash"], e) != e["hash"]:
                problems.append({"seq": e["seq"], "problem": "The content was changed after it was written."})
            prev = e["hash"]
            hashes[e["seq"]] = e["hash"]
            if e["action"] == "ai.call":
                pointers[e["object_id"]] = json.loads(e["payload"])
            else:
                story.add(e)
            if len(problems) >= 20:
                break
    calls = 0
    if not problems:
        for row in conn.execute("SELECT id, prompt, response FROM ai_calls"):
            p = pointers.get(str(row["id"]))
            calls += 1
            if not p or sha256(row["prompt"]) != p["prompt_sha256"] or sha256(row["response"] or "") != p["response_sha256"]:
                problems.append({"seq": None, "problem": f"AI call {row['id']} does not match its ledger entry."})
        if calls < len(pointers):
            problems.append({"seq": None, "problem": "An AI call named in the ledger is missing."})
        problems += _records(conn, story)
    mark = read_checkpoint(tenant_id)
    checkpoint = None
    if mark:
        ok = hashes.get(mark["seq"]) == mark["hash"] and mark["signature_ok"]
        checkpoint = {"seq": mark["seq"], "at": mark["at"], "matches": ok}
        if not ok:
            problems.append({"seq": mark["seq"], "problem": "The ledger does not match the checkpoint kept outside the database."})
    return {"ok": not problems, "entries": len(hashes), "ai_calls": calls, "head": prev, "problems": problems, "checkpoint": checkpoint}


def _records(conn, story: records.Story) -> list[dict]:
    """The chain proves the ledger. This proves that the tables and files people read still say what the ledger recorded."""
    def all_of(sql: str) -> list[dict]:
        return conn.execute(sql).fetchall()

    def on_disk(rel: str | None) -> str | None:
        path = settings().data_dir / rel if rel else None
        return sha256(path.read_bytes()) if path and path.is_file() else None

    words: dict[UUID, dict] = {}
    for f in conn.execute("SELECT f.report_id, f.key, f.value FROM report_fields f JOIN reports r ON r.id=f.report_id WHERE r.status IN ('approved','filed')"):
        words.setdefault(f["report_id"], {})[f["key"]] = f["value"]
    tables = {t: all_of(f"SELECT * FROM {t}") for t in ("cases", "clocks", "matches", "findings", "awareness", "documents", "signals", "tickets", "corrections")}
    tables |= {
        "facts": all_of("SELECT * FROM facts WHERE superseded_at IS NULL"),
        "users": all_of("SELECT id, email, role, duties, disabled FROM users"),
        "differences": all_of("SELECT * FROM contradictions"),
        "decisions": all_of("SELECT * FROM approvals"),
        "reports": [r | {"fields": words.get(r["id"], {})} for r in all_of("SELECT * FROM reports")],
        "sboms": [s | {"sha256": s["sha256"] if on_disk(s["path"]) == s["sha256"] else "missing or changed on disk"} for s in all_of("SELECT s.id, s.component_count, s.skipped, f.sha256, f.path FROM sboms s JOIN files f ON f.id=s.file_id")],
        "filings": [f | {"proof_on_disk": on_disk(f["path"])} for f in all_of("SELECT f.*, x.sha256 AS proof_sha256, x.path FROM filings f LEFT JOIN files x ON x.id=f.proof_file_id")],
    }
    return [{"seq": seq, "problem": text} for seq, text in records.check(story, json.loads(canonical(tables)))[:20]]


def _sign(body: str) -> str:
    return hmac.new(settings().checkpoint_key.encode(), body.encode(), hashlib.sha256).hexdigest()


def _checkpoint_path(tenant_id: UUID) -> Path:
    return settings().checkpoint_dir / f"{tenant_id}.jsonl"


def write_checkpoint(conn, tenant_id: UUID) -> dict | None:
    last = conn.execute("SELECT seq, hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
    if not last:
        return None
    body = canonical({"tenant": str(tenant_id), "seq": last["seq"], "hash": last["hash"], "at": clock.now()})
    path = _checkpoint_path(tenant_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(canonical({"body": body, "signature": _sign(body)}) + "\n")
    return last


def read_checkpoint(tenant_id: UUID) -> dict | None:
    path = _checkpoint_path(tenant_id)
    if not path.exists():
        return None
    line = json.loads(path.read_text().strip().splitlines()[-1])
    return json.loads(line["body"]) | {"signature_ok": hmac.compare_digest(_sign(line["body"]), line["signature"])}
