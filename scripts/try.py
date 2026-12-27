"""Calls a throwaway copy of the Desk as one of the demo people. Standard library only.

  python3 scripts/try.py 1 lena.vogt GET /cases
  python3 scripts/try.py 1 lena.vogt POST /cases '{"title": "…"}'
  python3 scripts/try.py 1 marta.klein FORM /reports/ID/file '{"receipt": "R-1"}' proof=receipt.png
  python3 scripts/try.py 1 anyone GET /cases            (no sign-in)

The person is the part of the email before the @; for the two admins called "admin" write admin@halden.example.
Prints the status and the answer. As a module: Person(1, "lena.vogt").call("GET", "/cases") returns (status, answer).
"""

import json
import pathlib
import sys
import urllib.error
import urllib.request
import uuid

DEMO = json.loads((pathlib.Path(__file__).parents[1] / "synthetic-data" / "demo-users.json").read_text())


class Person:
    def __init__(self, copy: int | str, who: str):
        self.base, self.cookie, self.csrf = f"http://localhost:809{copy}/api", "", ""
        if who != "anyone":
            u = next(u for u in DEMO["users"] if who in (u["email"], u["email"].split("@")[0]))
            r = self._send("POST", "/login", json.dumps({"organisation": u["organisation"], "email": u["email"], "password": DEMO["password"]}).encode(), "application/json")
            self.cookie = r[2].get("Set-Cookie", "").split(";")[0]
            status, me = self.call("GET", "/me")
            if status != 200:
                raise SystemExit(f"Could not sign in as {who}: {r[0]} {r[1]!r}")
            self.csrf = me["csrf"]

    def _send(self, method: str, path: str, data: bytes | None = None, kind: str = "", headers: dict | None = None):
        h = {"Cookie": self.cookie, "X-CSRF-Token": self.csrf} | ({"Content-Type": kind} if kind else {}) | (headers or {})
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, data, h, method=method), timeout=60) as r:  # noqa: S310
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def call(self, method: str, path: str, body: dict | None = None, files: dict[str, str] | None = None, headers: dict | None = None):
        if method == "FORM":
            mark, out = uuid.uuid4().hex, b""
            for k, v in (body or {}).items():
                out += f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            for k, name in (files or {}).items():
                out += f'--{mark}\r\nContent-Disposition: form-data; name="{k}"; filename="{pathlib.Path(name).name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + pathlib.Path(name).read_bytes() + b"\r\n"
            status, raw, h = self._send("POST", path, out + f"--{mark}--\r\n".encode(), f"multipart/form-data; boundary={mark}", headers)
        else:
            status, raw, h = self._send(method, path, None if body is None else json.dumps(body).encode(), "application/json" if body is not None else "", headers)
        return status, json.loads(raw) if "json" in h.get("Content-Type", "") else raw


if __name__ == "__main__":
    if len(sys.argv) < 5:
        raise SystemExit(__doc__)
    _, copy, who, method, path, *rest = sys.argv
    body = json.loads(rest.pop(0)) if rest and rest[0].startswith("{") else None
    status, answer = Person(copy, who).call(method, path, body, dict(x.split("=", 1) for x in rest) or None)
    print(status, json.dumps(answer, indent=1, ensure_ascii=False) if not isinstance(answer, bytes) else answer[:2000])
