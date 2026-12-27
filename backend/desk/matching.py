"""Exact rules first. What they leave unmatched becomes a short list that the matcher may rank and a person decides."""

import re
from difflib import SequenceMatcher

from .versions import in_range

COMMON = {"core", "api", "java", "lib", "libs", "common", "client", "server", "js", "py", "python", "node", "util", "utils",
          "sdk", "web", "http", "data", "io", "org", "com", "net", "plugin", "parser", "base", "test", "sys"}


ANY_VERSION = object()


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def short(name: str) -> str:
    return re.split(r"[:/]", name)[-1].lower()


def similarity(a: str, b: str) -> float:
    a, b = short(a), short(b)
    ta, tb = (set(re.findall(r"[a-z0-9]+", x)) for x in (a, b))
    shared = {t for t in ta & tb if t not in COMMON and len(t) >= 4}
    ratio = SequenceMatcher(None, a, b).ratio()
    if shared:
        return round(max(ratio, 0.5 + 0.4 * len(ta & tb) / len(ta | tb)), 3)
    return round(ratio, 3) if ratio >= 0.8 else 0.0


def same_name(component: dict, package: dict) -> bool:
    if component.get("ecosystem") and component["ecosystem"] != package["ecosystem"]:
        return False
    if component.get("ecosystem"):
        return norm(component["name"]) == norm(package["name"])
    return norm(short(component["name"])) == norm(short(package["name"]))


def evaluate(components: list[dict], packages: list[dict], learned: list[dict] = ()) -> dict:
    """components: id, product_version_id, ecosystem, name, version. packages: ecosystem, name, range, fixed.
    learned: live rules {kind: not_same|same_as, component, package, scope, version}. A not_same rule with scope "version"
    speaks about that one version only. Returns rule matches, leftovers to rank, and what a learned rule kept out."""
    denied = {(norm(r["component"]), norm(r["package"]), r.get("version") if r.get("scope") == "version" else ANY_VERSION) for r in learned if r["kind"] == "not_same"}

    def no(c: dict, name: str) -> bool:
        return any((norm(c["name"]), norm(name), v) in denied for v in (ANY_VERSION, c.get("version")))

    alias = {(norm(r["component"]), norm(r["package"])) for r in learned if r["kind"] == "same_as"}
    hits: dict[tuple, dict] = {}
    leftovers: dict[tuple, dict] = {}
    hidden: dict[tuple, dict] = {}
    settled: set = set()  # versions where an exact package answered the question, affected or not
    for c in components:
        for p in packages:
            pair = (norm(c["name"]), norm(p["name"]))
            if no(c, p["name"]):
                if same_name(c, p) or similarity(c["name"], p["name"]) >= 0.5:
                    hidden[(c["product_version_id"], c["name"])] = c | {"package": p["name"]}
                continue
            by_alias = pair in alias
            if not (by_alias or same_name(c, p)):
                continue
            k = (c["product_version_id"], c["name"])
            if not c.get("version"):
                leftovers[k] = c | {"package": p["name"], "score": 0.95, "why": "Same package, but the parts list gives no version."}
                continue
            settled.add(c["product_version_id"])
            if in_range(c["version"], p["range"]):
                how = "Learned name rule" if by_alias else "Same package name"
                hits[k] = c | {"package": p["name"], "score": 1.0,
                               "reason": f"{how}, and version {c['version']} is inside the affected range {p['range']}."}
    names = list(dict.fromkeys(p["name"] for p in packages))  # the advisory lists its main package first
    for c in components:
        k = (c["product_version_id"], c["name"])
        if c["product_version_id"] in settled or k in hits or k in leftovers:
            continue
        if any(no(c, n) for n in names):
            continue  # a person already said this part is not the affected package
        best = next(((s, n) for n in names if (s := similarity(c["name"], n)) >= 0.5), None)
        if best:
            leftovers[k] = c | {"package": best[1], "score": best[0], "why": f"The name resembles {best[1]}."}
    ranked = sorted(leftovers.values(), key=lambda r: (-r["score"], r["name"]))
    return {"matches": list(hits.values()), "leftovers": [r for r in ranked if r["product_version_id"] not in settled][:25],
            "hidden": [h for k, h in hidden.items() if h["product_version_id"] not in settled and k not in hits and k not in leftovers]}
