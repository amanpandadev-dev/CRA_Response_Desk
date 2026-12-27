"""Fails when a shipped dependency has a licence outside the allow list and no named person signed an exception.
Run with the backend's Python, so it reads the installed packages: backend/.venv/bin/python scripts/check-licences.py"""

import json
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"MIT", "MIT-0", "BSD", "BSD-2-Clause", "BSD-3-Clause", "0BSD", "Apache-2.0", "ISC", "PostgreSQL", "PSF-2.0", "Python-2.0", "Unlicense", "CC0-1.0", "OFL-1.1", "Zlib"}
SAME = {"MIT License": "MIT", "Apache License, Version 2.0": "Apache-2.0", "Apache 2.0": "Apache-2.0", "Apache Software License": "Apache-2.0", "BSD License": "BSD", "ISC License (ISCL)": "ISC", "Python Software Foundation License": "PSF-2.0"}


def ok(licence: str) -> bool:
    licence = SAME.get(licence.strip(), licence.strip())
    if " AND " in licence:
        return all(ok(p.strip("() ")) for p in re.split(r" AND ", licence))
    if " OR " in licence:
        return any(ok(p.strip("() ")) for p in re.split(r" OR ", licence))
    return licence in ALLOWED


def python_packages() -> dict[str, str]:
    out = subprocess.run(["uv", "export", "--frozen", "--no-dev", "--no-hashes", "--no-emit-project", "--format", "requirements-txt"], cwd=ROOT / "backend", capture_output=True, text=True, check=True).stdout  # noqa: S607
    names = [m[1] for line in out.splitlines() if (m := re.match(r"([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==", line))]
    found = {}
    for n in names:
        try:
            m = metadata.metadata(n)
        except metadata.PackageNotFoundError:
            continue  # only for other systems, for example colorama on Windows
        short = m.get("License") or ""
        found[n] = m.get("License-Expression") or (short if 0 < len(short) < 60 else "") or " AND ".join(c.split(" :: ")[-1] for c in m.get_all("Classifier") or [] if c.startswith("License ::")) or "unknown"
    return found


def main() -> int:
    npm = json.loads((ROOT / "frontend/package-lock.json").read_text())["packages"]
    found = {f"python:{k}": v for k, v in python_packages().items()}
    found |= {f"npm:{k.rsplit('node_modules/', 1)[-1]}": v.get("license", "unknown") for k, v in npm.items() if k and not v.get("dev")}
    signed = {e["package"]: e for e in json.loads((ROOT / "licence-exceptions.json").read_text())["exceptions"]}
    bad = 0
    for name, licence in sorted(found.items()):
        if ok(licence):
            continue
        e = signed.get(name)
        if e and e["licence"] == licence and e["approved_by"] and e["approved_on"]:
            print(f"allowed by {e['approved_by']}: {name} ({licence})")
        else:
            bad += 1
            print(f"NOT ALLOWED: {name} ({licence}). {'An exception is prepared but nobody signed it.' if e else 'No exception.'}")
    print(f"{len(found)} packages checked, {bad} not allowed.")
    return 1 if bad else 0


sys.exit(main())
