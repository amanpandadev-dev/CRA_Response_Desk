"""python -m desk.cli <migrate|seed|add-tenant|add-platform-person|sweep|checkpoint|verify|feeds>"""

import argparse
import json
import sys

from .db import close_pool, tenant_ids, tenant_tx


def main() -> int:
    p = argparse.ArgumentParser(prog="desk")
    sub = p.add_subparsers(dest="command", required=True)
    for c in ("migrate", "seed", "sweep", "checkpoint", "verify", "feeds"):
        sub.add_parser(c)
    t = sub.add_parser("add-tenant", help="a new organisation and its first admin. Reads the password from the terminal or stdin.")
    t.add_argument("--slug", required=True, help="short name used to sign in")
    t.add_argument("--name", required=True)
    t.add_argument("--email", required=True, help="the first admin")
    t.add_argument("--person", required=True, help="the first admin's name")
    t.add_argument("--timezone", default="Europe/Berlin")
    t.add_argument("--platform", action="store_true", help="the platform team instead of a manufacturer. Its first person is a product admin")
    pp = sub.add_parser("add-platform-person", help="adds a product admin or operator, or makes a new password link for one who is there")
    pp.add_argument("--org", default="platform", help="short name of the platform team")
    pp.add_argument("--email", required=True)
    pp.add_argument("--person", required=True, help="their name")
    pp.add_argument("--role", required=True, choices=["product_admin", "operator"])
    a = p.parse_args()
    cmd = a.command
    if cmd == "migrate":
        from .migrate import migrate

        print("applied:", ", ".join(migrate()) or "nothing new")
    elif cmd == "seed":
        from .seed import seed

        print(seed())
    elif cmd == "add-tenant":
        import getpass

        from .errors import DeskError
        from .seed import add_tenant

        password = getpass.getpass("First password: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
        try:
            print(f"Added {a.name}. Sign in as {a.email} at the organisation “{add_tenant(a.slug, a.name, a.email, a.person, password, a.timezone, a.platform)}”.")
        except DeskError as e:
            print(e, file=sys.stderr)
            return 1
    elif cmd == "add-platform-person":
        from . import companies
        from .errors import DeskError

        try:
            x = companies.platform_person(a.org, a.email, a.person, a.role)
        except DeskError as e:
            print(e, file=sys.stderr)
            return 1
        print(f"{x['email']} chooses a password within {companies.LINK_HOURS} hours, at the address of your Desk followed by:\n/set-password#{x['code']}")
    elif cmd == "sweep":
        from .worker import sweep_all

        sweep_all()
    elif cmd == "checkpoint":
        from .worker import checkpoint_all

        checkpoint_all()
        print("checkpoint written")
    elif cmd == "feeds":
        from .integrations import feeds

        print(json.dumps(feeds.refresh(), indent=2))
    elif cmd == "verify":
        from . import ledger

        bad = 0
        for tid in [*tenant_ids(), *tenant_ids("platform")]:
            with tenant_tx(tid) as ctx:
                r = ledger.verify(ctx.conn, tid)
            bad += not r["ok"]
            print(json.dumps({"tenant": str(tid), "ok": r["ok"], "entries": r["entries"], "checkpoint": r["checkpoint"], "problems": r["problems"]}, default=str))
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        close_pool()
    sys.exit(code)
