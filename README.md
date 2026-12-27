# CRA Response Desk

Helps a manufacturer report exploited vulnerabilities and severe incidents under Article 14 of the EU Cyber Resilience Act.
It tracks the 24-hour, 72-hour and final deadlines, finds affected products, drafts the reports from checked facts, takes them
through a second person, and keeps proof. **It never files anything.** A named person files on the ENISA platform and records the receipt.

All companies, people and cases in this repository are fictional. Vulnerability data is real, from public sources.

## Run it

Without Docker (needs Postgres 15 or newer installed, [uv](https://docs.astral.sh/uv/) and Node 24):

```bash
(cd frontend && npm ci && npm run build)
./scripts/dev.sh setup     # private database on 127.0.0.1:55433, demo data
./scripts/dev.sh api       # http://localhost:8080
./scripts/dev.sh worker    # in a second terminal: AI steps, reminders, feeds
```

With Docker:

```bash
./scripts/make-env.sh      # once: writes .env with random secrets
docker compose up --build  # http://localhost:8080
```

Sign in on the start page. Its form comes first; scroll down for what the Desk does and, at the end, “Try it as someone”, which fills the form in for a fictional person. The shared demo password is in `synthetic-data/demo-users.json`.
Demo deadlines are real and run out. `./scripts/dev.sh reset` empties the development database and starts them again.

## Try the main story

Inside a case, the steps on the left show what is done and what comes next. ⌘K (Ctrl K on Windows) finds any case, page or action.
“How it works” in the top bar opens a five-slide tour, and the sun or moon beside it switches between light and dark. Pages and parts move in as you scroll; with “reduce motion” switched on in the operating system, nothing moves. In the deadline bars, each stripe on the Cases page is one hour.

1. **Lena Vogt**, Signals: tick “Unknown admin login on our RX-100” and “CVE-2021-44228”, then open a case.
2. Evidence: confirm RX-100 4.2 (a rule found it). Reject CAM-5 (the AI step was wrong about a similar name). Run the investigation and accept it.
3. Overview: classify, record when you became aware, confirm the CSIRT. The clocks start.
4. Reports: prepare a draft, change a sentence, send it for approval.
5. **Marta Klein**, Approvals: reject it once, then approve. Record the filing with any PDF or PNG as proof.
6. **Lena Vogt**, Facts: add a Member State. The filed copy stays as it is, and you decide what to do.
7. **Marta Klein**, Learning: accept Lena's correction and see the test result.
8. **Tom Seidel**, Oversight: switch AI off, and see that everything can still be done by hand. **Eva Lang**, Proof: download the evidence pack.

## AI: offline by default

`DESK_AI_PROVIDER=offline` uses fixed rules in place of a model. They cost nothing, need no account and give the same answer each
time. They cannot act on an approver's comment and they are not a language model. The app says so at the foot of the menu.

`DESK_AI_PROVIDER=anthropic` with `ANTHROPIC_API_KEY` uses Claude (`claude-opus-5-6`). Case facts and source texts then leave your
server; customer names and contacts do not. This model needs 30-day data retention at the provider, so check that with your
data-protection officer first. **This path has been tested against a stub only, never against the real service.** Run
`DESK_EVAL_PROVIDER=anthropic uv run pytest -s tests/test_evals.py` in `backend/` before relying on it. That costs money.

## Check it

```bash
./scripts/check.sh   # lint, all tests, build, own component list, licences
```

The licence check fails until a named person signs `licence-exceptions.json`. That is the rule in the requirements, not a fault.

People and fresh AI sessions test the running app with `docs/testing/test-plan.md`. `./scripts/test-env.sh 1 up` starts a throwaway copy on http://localhost:8091. The last result is in `docs/testing/test-report-2.md`.

## A real organisation

Set `DESK_DEMO_MODE=false`, serve over HTTPS with `DESK_COOKIE_SECURE=true`, then:

```bash
docker compose run --rm migrate python -m desk.cli add-tenant --slug yourname --name "Your GmbH" --email you@example.com --person "Your Name"
```

Before that, read [what still needs a decision](docs/runbook.md#before-real-use).

## Documents

[Architecture](docs/architecture.md), [data model](docs/data-model.md), [runbook](docs/runbook.md), [threat model](docs/threat-model.md),
[who may do what: AI, rules and people](docs/autonomy.md), [AI cost](docs/tokenomics.md)

Advisory data from the GitHub Advisory Database, CC-BY 4.0. Exploited-vulnerability list from CISA KEV, CC0. See `synthetic-data/MANIFEST.md`.
