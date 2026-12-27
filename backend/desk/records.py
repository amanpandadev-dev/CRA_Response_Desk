"""Do the records people read still say what the ledger recorded?

Story reads ledger entries in order and keeps the last word on every record. check() compares that with the records.
This file uses nothing but Python itself (3.9 or later), because a copy of it travels in every evidence pack.
"""

import hashlib
import json
from collections import Counter

NAMES = {"cases": "The case", "clocks": "The deadline", "matches": "The product match", "findings": "The finding", "awareness": "The awareness time", "facts": "The fact",
         "documents": "The source", "signals": "The signal", "tickets": "The ticket", "corrections": "The correction", "users": "The access of the person", "sboms": "The parts list", "reports": "The report"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256(value):
    return hashlib.sha256(value if isinstance(value, bytes) else (value if isinstance(value, str) else canonical(value)).encode()).hexdigest()


def key_of(table, row):
    return {"clocks": lambda: f"{row['case_id']}/{row['stage']}", "facts": lambda: f"{row['case_id']}/{row['key']}"}.get(table, lambda: str(row["id"]))()


def wording_hash(locked):
    """What the approver signed: the wording. The facts and the recipient kept beside it have their own hash."""
    return sha256({k: v for k, v in locked.items() if k not in ("facts", "csirt")})


class Story:
    def __init__(self):
        self.said, self.seq = {}, {}  # (table, id) -> column values; a column named #x holds the hash of x
        self.decisions, self.settled = Counter(), Counter()
        self.open = {}  # (report, fact) -> the difference that still waits for a decision
        self.signed, self.filed, self.approvals, self.attached, self.unread = {}, {}, {}, set(), []

    def put(self, e, table, oid, **cols):
        self.said.setdefault((table, oid), {}).update(cols)
        self.seq[(table, oid)] = e["seq"]

    def add(self, e):
        try:
            self._add(e)
        except (KeyError, TypeError, ValueError, AttributeError):
            self.unread.append(e["seq"])

    def _add(self, e):
        a, oid, cid = e["action"], str(e["object_id"]), str(e["case_id"] or "")
        who, p = str(e["actor_id"]) if e["actor_id"] else None, json.loads(e["payload"])
        kind, _, what = a.partition(".")
        reason = (p.get("reason") or "").strip() or None if isinstance(p.get("reason"), (str, type(None))) else None
        if a == "case.opened":
            self.put(e, "cases", oid, ref=p["ref"], title=p["title"], cve=p.get("cve"), kind=None, in_scope=None, csirt_country=None, status="open")
        elif a == "case.classified":
            self.put(e, "cases", oid, kind=p["kind"], in_scope=p["in_scope"], kind_reason=reason)
        elif a == "csirt.confirmed":
            self.put(e, "cases", oid, csirt_country=p["country"], **({"csirt_reason": reason} if reason else {}))
        elif a in ("case.close_requested", "case.closed"):
            self.put(e, "cases", oid, status="closing" if what == "close_requested" else "closed", close_reason=reason)
        elif a == "case.close_refused":
            self.put(e, "cases", oid, status="open", close_reason=None)
        elif a == "match.suggested":
            self.put(e, "matches", oid, case_id=cid, component_name=p["component"], component_version=p.get("version"), package_name=p["package"], method=p["method"], reason=p["reason"], status="suggested", decided_by=None)
        elif a == "match.added_by_hand":
            self.put(e, "matches", oid, case_id=cid, component_name=p["component"].strip(), status="confirmed", decided_by=who, decision_reason=reason)
        elif a in ("match.confirmed", "match.rejected"):
            self.put(e, "matches", oid, status=what, decided_by=who, decision_reason=reason)
        elif a == "finding.proposed":
            self.put(e, "findings", oid, case_id=cid, conclusion=p["conclusion"], complete=p["complete"], status="proposed", decided_by=None, **{"#" + k: p[k + "_sha256"] for k in ("summary", "claims") if k + "_sha256" in p})
        elif a in ("finding.accepted", "finding.changed"):
            self.put(e, "findings", oid, status=what, conclusion=p["decided"], decided_by=who, decision_reason=reason)
        elif kind == "awareness" and what in ("set", "moved"):
            self.put(e, "awareness", oid, case_id=cid, aware_at=p["aware_at"], evidence=p["evidence"], status="confirmed" if what == "set" else "pending", set_by=who)
        elif kind == "awareness" and what in ("confirmed", "refused", "replaced"):
            if what == "confirmed":  # confirming one time replaces the confirmed one before it
                for (table, other), s in self.said.items():
                    if table == "awareness" and other != oid and s.get("case_id") == cid and s["status"] == "confirmed":
                        s["status"] = "superseded"
            self.put(e, "awareness", oid, status="superseded" if what == "replaced" else what, **({} if what == "replaced" else {"decided_by": who}))
        elif kind == "clock" and what in ("started", "moved", "corrected", "met", "met_late", "stopped"):
            cols = {k: p[k] for k in ("starts_at", "due_at") if k in p}
            state = {"started": "open", "moved": "open", "corrected": p.get("state")}.get(what, what)
            self.put(e, "clocks", f"{cid}/{oid}", case_id=cid, state=state, **cols, **({"met_at": p["filed_at"]} if "filed_at" in p else {}))
        elif a in ("fact.added", "fact.changed"):
            self.put(e, "facts", f"{cid}/{oid}", value=p["new"], source=p["source"], origin=p["origin"])
        elif a == "document.added":
            self.put(e, "documents", oid, case_id=cid, title=p["title"], kind=p["kind"], **({"#body": p["body_sha256"]} if "body_sha256" in p else {}))
        elif a == "signal.received":
            self.put(e, "signals", oid, title=p["title"], cve=p.get("cve"), status="new", decided_by=None, **({"#body": p["body_sha256"]} if "body_sha256" in p else {}))
        elif a == "signal.dismissed":
            self.put(e, "signals", oid, status="dismissed", dismissed_reason=reason, decided_by=who)
        elif a == "signal.attached":
            self.attached.add(oid)
            self.put(e, "signals", oid, status="in_case", decided_by=who)
            if "document" in p:
                self.put(e, "documents", p["document"], case_id=cid, title=p["title"], **{"#body": p["body_sha256"]})
        elif a == "ticket.requested":
            self.put(e, "tickets", oid, case_id=cid, integration=p["integration"], title=p["title"], body=p["body"], status="pending_approval", requested_by=who, approved_by=None, external_ref=None)
        elif a in ("ticket.approved", "ticket.refused"):
            self.put(e, "tickets", oid, status=what, approved_by=who)
        elif a in ("ticket.failed", "ticket.sent"):
            self.put(e, "tickets", oid, status=what, external_ref=p.get("reference"))
        elif a == "learning.captured":
            self.put(e, "corrections", oid, case_id=cid, kind=p["kind"], statement=p["statement"], reason=p["reason"], made_by=who, status="proposed", reviewed_by=None)
        elif a in ("learning.accepted", "learning.refused"):
            self.put(e, "corrections", oid, status=what, reviewed_by=who)
        elif a in ("learning.live", "learning.failed_test"):
            self.put(e, "corrections", oid, status=what)
        elif a == "user.added":
            self.put(e, "users", oid, email=p["email"], role=p["role"], duties=p["duties"], disabled=False)
        elif a == "user.changed":
            self.put(e, "users", oid, **{k: p["after"][k] for k in ("role", "duties", "disabled") if k in p["after"]})
        elif a == "sbom.loaded":
            self.put(e, "sboms", oid, component_count=p["parts"], skipped=p["skipped"], sha256=p["sha256"])
        elif a == "report.opened":
            self.put(e, "reports", oid, case_id=cid, stage=p["stage"], revision=p.get("revision", 1), submitted_by=None)
        elif a == "report.submitted":
            self.put(e, "reports", oid, submitted_by=who)
        elif a in ("report.approved", "report.rejected", "report.approval_cancelled"):
            cancelled = what == "approval_cancelled"
            self.decisions[(oid, "cancelled" if cancelled else what, p.get("content_hash"), "" if cancelled else who or "")] += 1
            if what == "approved":
                self.signed[oid] = (e["seq"], a, p, who)
                self.approvals.setdefault(oid, []).append((p["content_hash"], who))
            elif cancelled:
                self.signed.pop(oid, None)
        elif a == "report.filed":
            self.filed[oid] = self.signed[oid] = (e["seq"], a, p, who)
        elif a == "report.contradicted":
            self.open[(oid, p["fact"])] = {"filed_value": p["filed"], "current_value": p["now"]}
        elif a in ("contradiction.settled", "contradiction.decided"):
            self.open.pop((oid, p["fact"]), None)
            self.settled[(oid, p["fact"], p.get("decision", "next_report"), who or "" if what == "decided" else "")] += 1


def check(story, tables):
    """tables: plain JSON rows by table name. A table that is not given is not checked. Returns [(ledger entry, problem)]."""
    out = []

    def wrong(seq, text):
        out.append((seq, text))

    for seq in story.unread:
        wrong(seq, "This entry does not say what an entry of its kind has to say.")
    for table, name in NAMES.items():
        if table not in tables:
            continue
        rows = {key_of(table, r): r for r in tables[table]}
        for oid in sorted(set(rows) | {o for t, o in story.said if t == table}):
            row, said, seq = rows.get(oid), story.said.get((table, oid)), story.seq.get((table, oid))
            if said is None:
                if not (table == "documents" and str(row.get("signal_id")) in story.attached) and table != "users":  # the first users come from the installation
                    wrong(None, f"{name} {oid} is not in the ledger.")
            elif row is None:
                if not (table == "facts" and said["value"] is None):
                    wrong(seq, f"{name} {oid} is in the ledger but missing here.")
            else:
                if table == "clocks":  # a deadline passes without anyone doing anything
                    row = {**row, "state": "open" if row["state"] in ("running", "overdue") else row["state"]}
                bad = [c.lstrip("#").replace("_", " ") for c, v in said.items() if c.lstrip("#") in row and (sha256(row[c[1:]]) if c[0] == "#" else canonical(row[c])) != (v if c[0] == "#" else canonical(v))]
                if bad:
                    wrong(seq, f"{name} {oid} differs from the ledger: {', '.join(bad)}.")

    if "differences" in tables:
        left, waiting = Counter(story.settled), dict(story.open)
        for d in tables["differences"]:
            k = (str(d["report_id"]), d["fact_key"])
            if d["decision"] is None:
                s = waiting.pop(k, None)
                if not s or canonical(s) != canonical({c: d[c] for c in s}):
                    wrong(None, f"The difference in {k[1]} of report {k[0]} is not in the ledger as it stands here.")
            else:
                left[(*k, d["decision"], str(d["decided_by"] or ""))] -= 1
        if waiting or any(left.values()):
            wrong(None, "A difference after filing, or the decision on it, does not match the ledger.")

    if "decisions" in tables:
        left = Counter(story.decisions)
        for a in tables["decisions"]:
            k = (str(a["report_id"]), a["decision"], a["content_hash"], str(a["decided_by"] or ""))
            if left[k] <= 0:  # older rejections and cancellations were recorded without the hash of the text
                k = (k[0], k[1], None, k[3])
            if left[k] <= 0:
                wrong(None, f"A decision on report {k[0]} ({k[1]}) is not in the ledger as it stands here.")
            left[k] -= 1
            if a.get("locked_content") and wording_hash(a["locked_content"]) != a["content_hash"]:
                wrong(None, f"The stored copy of an approval of report {k[0]} was changed.")
        if any(n > 0 for n in left.values()):
            wrong(None, "A decision named in the ledger is missing or was changed.")

    seen = set()
    for r in tables.get("reports", []):
        if r["status"] not in ("approved", "filed"):
            continue
        rid, name = str(r["id"]), f"The {r['status']} report {r['id']}"
        seen.add(rid)
        seq, action, p, who = story.signed.get(rid, (None, None, {}, None))
        if (r["status"] == "filed") != (action == "report.filed") or not action:
            wrong(seq, f"{name} is not recorded in the ledger as {r['status']}.")
            continue
        now = {"stage": r["stage"], "revision": r["revision"], "schema_version": r["schema_version"], "fields": r["fields"]}
        good = r["locked_hash"] == p["content_hash"] == sha256(now)
        if good and "locked_content" in r:
            good = bool(r["locked_content"]) and wording_hash(r["locked_content"]) == r["locked_hash"] and sha256(r["locked_content"]) == p.get("locked_sha256", sha256(r["locked_content"]))
        if not good:
            wrong(seq, f"{name} no longer has the text that was approved.")
        by = {p["approved_by"]} if "approved_by" in p else {who} if action == "report.approved" else {w for h, w in story.approvals.get(rid, []) if h == p["content_hash"]}
        if str(r["approved_by"]) not in by:
            wrong(seq, f"{name} names another approver than the ledger.")
        if p.get("approved_at", r["approved_at"]) != r["approved_at"]:
            wrong(seq, f"{name} gives another time of approval than the ledger.")
    if "reports" in tables:
        for rid in sorted(set(story.signed) - seen):
            wrong(story.signed[rid][0], f"Report {rid} was approved or filed, but its record no longer says so.")

    if "filings" in tables:
        kept = {str(f["report_id"]): f for f in tables["filings"]}
        for rid in sorted(set(kept) | set(story.filed)):
            f, (seq, _, p, who) = kept.get(rid), story.filed.get(rid, (None, None, None, None))
            if not f or not p:
                wrong(seq, f"The filing of report {rid} is {'missing here' if p else 'not in the ledger'}.")
                continue
            if [f["receipt_ref"], f["filed_at"], f["content_hash"], f["proof_sha256"], str(f["filed_by"])] != [p["receipt"], p["filed_at"], p["content_hash"], p["proof_sha256"], who]:
                wrong(seq, f"The receipt, time or proof of the filing of report {rid} was changed.")
            if f["proof_on_disk"] != p["proof_sha256"]:
                wrong(seq, f"The proof file of the filing of report {rid} is {'missing' if not f['proof_on_disk'] else 'not the one that was saved'}.")
    return out
