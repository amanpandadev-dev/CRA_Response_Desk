"""Public feeds, read only, from fixed addresses. Copies are kept, so a feed that is down never stops a case.

A KEV or EUVD hit gives only an identifier. The GitHub Advisory Database (CC-BY 4.0) tells which packages it means."""

import json
import logging
from datetime import date, datetime
from typing import Any

import httpx

from .. import clock
from ..config import settings
from ..db import global_tx, j

log = logging.getLogger("desk.feeds")
KEV = "https://raw.githubusercontent.com/cisagov/kev-data/main/known_exploited_vulnerabilities.json"
EUVD = "https://euvdservices.enisa.europa.eu/api/exploitedvulnerabilities"
GHSA = "https://api.github.com/advisories"
MAX_LOOKUPS = 25  # GitHub allows 60 unauthenticated requests an hour
transport_for_tests: httpx.BaseTransport | None = None


def http() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(45, connect=10), transport=transport_for_tests, follow_redirects=False, headers={"User-Agent": "cra-response-desk"})


def upsert(conn, a: dict) -> None:
    conn.execute("""INSERT INTO advisories (id, title, description, severity, cvss, exploited_kev, exploited_euvd, euvd_id, ghsa_id, packages, sources, fetched_at)
                    VALUES (%(id)s,%(title)s,%(description)s,%(severity)s,%(cvss)s,%(exploited_kev)s,%(exploited_euvd)s,%(euvd_id)s,%(ghsa_id)s,%(packages)s,%(sources)s,%(fetched_at)s)
                    ON CONFLICT (id) DO UPDATE SET
                      title=CASE WHEN excluded.ghsa_id IS NOT NULL OR advisories.ghsa_id IS NULL THEN excluded.title ELSE advisories.title END,
                      description=CASE WHEN excluded.ghsa_id IS NOT NULL OR advisories.ghsa_id IS NULL THEN excluded.description ELSE advisories.description END,
                      severity=coalesce(excluded.severity, advisories.severity), cvss=coalesce(excluded.cvss, advisories.cvss),
                      exploited_kev=coalesce(excluded.exploited_kev, advisories.exploited_kev), exploited_euvd=coalesce(excluded.exploited_euvd, advisories.exploited_euvd),
                      euvd_id=coalesce(excluded.euvd_id, advisories.euvd_id), ghsa_id=coalesce(excluded.ghsa_id, advisories.ghsa_id),
                      packages=CASE WHEN excluded.packages='[]' THEN advisories.packages ELSE excluded.packages END,
                      sources=(SELECT jsonb_agg(DISTINCT x) FROM jsonb_array_elements(advisories.sources || excluded.sources) x), fetched_at=excluded.fetched_at""",
                 {"severity": None, "cvss": None, "exploited_kev": None, "exploited_euvd": None, "euvd_id": None, "ghsa_id": None} | a
                 | {"packages": j(a.get("packages", [])), "sources": j(a["sources"]), "fetched_at": clock.now()})


def read_kev(doc: dict) -> list[dict]:
    return [{"id": v["cveID"], "title": v["vulnerabilityName"], "description": v["shortDescription"], "exploited_kev": date.fromisoformat(v["dateAdded"]), "sources": ["CISA KEV"]} for v in doc["vulnerabilities"]]


def read_euvd(items: list[dict]) -> list[dict]:
    out = []
    for v in items:
        cve = next((a for a in str(v.get("aliases") or "").split() if a.startswith("CVE-")), None)
        if not cve:
            continue
        try:
            since = datetime.strptime(str(v.get("exploitedSince")), "%b %d, %Y, %I:%M:%S %p").date()  # noqa: DTZ007
        except ValueError:
            since = clock.now().date()
        desc = str(v.get("description") or "")
        out.append({"id": cve, "title": desc.split(". ")[0][:200], "description": desc, "euvd_id": v.get("id"), "exploited_euvd": since, "cvss": v.get("baseScore"), "sources": ["ENISA EUVD"]})
    return out


def read_ghsa(a: dict) -> dict | None:
    if not a.get("cve_id"):
        return None
    cvss = ((a.get("cvss_severities") or {}).get("cvss_v3") or a.get("cvss") or {}).get("score")
    return {"id": a["cve_id"], "title": a["summary"], "description": a.get("description") or a["summary"], "severity": a.get("severity"), "cvss": cvss or None, "ghsa_id": a["ghsa_id"],
            "packages": [{"ecosystem": v["package"]["ecosystem"], "name": v["package"]["name"], "range": v["vulnerable_version_range"], "fixed": v.get("first_patched_version")}
                         for v in a.get("vulnerabilities") or [] if v.get("package") and v.get("vulnerable_version_range")], "sources": ["GitHub Advisory Database"]}


class HourlyLimit(Exception):
    def __init__(self, saved: int):
        super().__init__("hourly limit reached")
        self.saved = saved


def _run(source: str, fn) -> dict:
    try:
        n, status, detail = fn(), "ok", None
    except HourlyLimit as e:
        n, status, detail = e.saved, "partial", "The hourly limit for requests without an account is used up. What came in is saved, and the next run continues."
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.warning("feed %s failed: %s", source, type(e).__name__)
        n, status, detail = 0, "failed", "The feed did not answer as expected. The saved copy is still used."
    with global_tx() as conn:
        conn.execute("INSERT INTO feed_runs (source, status, items, detail, at) VALUES (%s,%s,%s,%s,%s)", (source, status, n, detail, clock.now()))
    return {"source": source, "status": status, "items": n, "detail": detail}


def refresh() -> list[dict]:
    def save(rows: list[dict]) -> int:
        with global_tx() as conn:
            for r in rows:
                upsert(conn, r)
        return len(rows)

    def fetch(url: str, **params: Any) -> Any:
        with http() as c:
            r = c.get(url, params=params or None)
            r.raise_for_status()
            return r.json()

    def ghsa() -> int:
        with global_tx() as conn:
            todo = [r["id"] for r in conn.execute("SELECT id FROM advisories WHERE ghsa_id IS NULL AND fetched_at > %s - interval '1 day' ORDER BY coalesce(exploited_kev, exploited_euvd) DESC LIMIT %s", (clock.now(), MAX_LOOKUPS))]
        saved = 0
        for cve in todo:
            try:
                found = fetch(GHSA, cve_id=cve)
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429 or (e.response.status_code == 403 and e.response.headers.get("x-ratelimit-remaining") == "0"):
                    raise HourlyLimit(saved) from e
                raise
            saved += save([x for x in (read_ghsa(a) for a in found) if x])  # one by one, so a later failure loses nothing
        return saved

    return [_run("CISA KEV", lambda: save(read_kev(fetch(KEV)))), _run("ENISA EUVD", lambda: save(read_euvd(fetch(EUVD)))), _run("GitHub Advisory Database", ghsa)]


def load_snapshot() -> int:
    """The small copy that ships with the repo, so the Desk starts with real entries and no network."""
    rows = json.loads((settings().synthetic_dir / "feeds" / "advisories.json").read_text())["advisories"]
    with global_tx() as conn:
        for r in rows:
            upsert(conn, r)
        conn.execute("INSERT INTO feed_runs (source, status, items, detail, at) VALUES ('Shipped snapshot','ok',%s,NULL,%s)", (len(rows), clock.now()))
    return len(rows)
