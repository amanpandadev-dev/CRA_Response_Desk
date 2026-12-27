"""Compare package versions across ecosystems and test them against advisory ranges such as '>= 2.13.0, < 2.15.0'."""

import re

PRE = {"dev": -6, "alpha": -5, "a": -5, "beta": -4, "b": -4, "milestone": -3, "m": -3, "rc": -2, "cr": -2, "pre": -2,
       "preview": -2, "snapshot": -1}
FINAL = {"", "final", "ga", "release"}
AFTER = {"sp": 1, "post": 1, "patch": 1, "p": 1}


def key(version: str) -> list[tuple]:
    v = version.strip().lower().split("+")[0]
    v = re.sub(r"^v(?=\d)", "", v)
    out: list[tuple] = []
    for token in re.findall(r"\d+|[a-z]+", v):
        if token.isdigit():
            out.append((2, int(token), ""))
        elif token in FINAL:
            continue
        elif token in PRE:
            out.append((0, PRE[token], ""))
        else:
            out.append((1, AFTER.get(token, 2), token))
    while out and out[-1] == (2, 0, ""):
        out.pop()
    return out


def compare(a: str, b: str) -> int:
    ka, kb = key(a), key(b)
    for i in range(max(len(ka), len(kb))):
        # A missing part ranks above a pre-release tag, level with .0 and below any other suffix or number.
        x = ka[i] if i < len(ka) else (0, 1, "")
        y = kb[i] if i < len(kb) else (0, 1, "")
        if x == (2, 0, ""):
            x = (0, 1, "")
        if y == (2, 0, ""):
            y = (0, 1, "")
        if x != y:
            # numeric parts outrank suffixes: 1.0.1 > 1.0-sp1
            return 1 if x > y else -1
    return 0


def in_range(version: str, spec: str) -> bool:
    parts = [p.strip() for p in spec.split(",") if p.strip()]
    if not parts:
        return False
    for part in parts:
        m = re.fullmatch(r"(>=|<=|>|<|=)?\s*(\S+)", part)
        if not m:
            raise ValueError(f"Cannot read version range {spec!r}")
        c = compare(version, m[2])
        if not {">=": c >= 0, "<=": c <= 0, ">": c > 0, "<": c < 0}.get(m[1] or "=", c == 0):
            return False
    return True
