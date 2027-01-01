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
data-protection officer first.

Three more providers work the same way. Set these in `.env`, then run `docker compose up --detach`:

| `DESK_AI_PROVIDER` | Key | Also needed |
|---|---|---|
| `openai` | `OPENAI_API_KEY` | `DESK_AI_MODEL`, `DESK_AI_PRICE_INPUT`, `DESK_AI_PRICE_OUTPUT` |
| `azure` | `AZURE_OPENAI_API_KEY` | `AZURE_OPENAI_ENDPOINT`, the deployment name as `DESK_AI_MODEL`, and both prices |
| `nvidia` | `NVIDIA_API_KEY` | Nothing. The default is Nemotron 3.5 Super |

- **`nvidia` is for fictional data only.** It is NVIDIA's free trial service. Its [terms](https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf) allow neither production use nor confidential or personal data, and NVIDIA may use what is sent to improve its products. The Desk refuses to start with it unless `DESK_DEMO_MODE=true`.
- **Prices** are US dollars per million tokens. The daily cost cap cannot work without them, so the Desk does not start until they are set.
- **OpenAI and Azure** are called with `store=false`. Check their retention rules and your contract all the same.

**Only `nvidia` has been tried against the real service, and Nemotron did not pass** ([results](docs/testing/nemotron-evaluation.md)). The other three have been tested against a stub only. Before relying on one, set the same variables in your
shell and run `DESK_EVAL_PROVIDER=NAME uv run pytest -s tests/test_evals.py` in `backend/`. Except for `nvidia`, that costs money.

## Help chat

**Dex**, the figure in the bottom right corner, answers questions about using the Desk from `backend/desk/library/help.json`. When it does not know, or when someone asks for a person, the chat goes to the development team. To try it, sign in as **Lena Vogt** and ask something Dex cannot know. Then sign in as **Dev Rao** in a private window, open **Help requests** and join.

## Check it

```bash
./scripts/check.sh   # lint, all tests, build, own component list, licences
```

The licence check fails until a named person signs `licence-exceptions.json`. That is the rule in the requirements, not a fault.

People and fresh AI sessions test the running app with `docs/testing/test-plan.md`. `./scripts/test-env.sh 1 up` starts a throwaway copy on http://localhost:8091. The last result is in `docs/testing/test-report-2.md`.

## See the whole workflow

`docs/walkthrough/index.html` is a storyboard with real screens: a fictional manufacturer is onboarded, uploads its data, triages a signal, and reports it. To play the same story into your own demo installation, run this once while the Desk is up:

```bash
python scripts/walkthrough.py
```

It adds Nordhaven Controls and its people (`synthetic-data/walkthrough.json`). Sign in with the organisation `nordhaven` and the shared demo password. With a real AI provider it takes some minutes.

## A real organisation

Set `DESK_DEMO_MODE=false`, serve over HTTPS with `DESK_COOKIE_SECURE=true`, then:

```bash
docker compose run --rm migrate python -m desk.cli add-tenant --platform --slug platform --name "Platform team" --email you@example.com --person "Your Name"
```

This makes you the product admin. Sign in, open **Companies** and add each company with its first admin. You get a link that lets the admin choose a password. The admin then adds everyone else. You cannot see a company's cases unless its admin lets you in.

Before that, read [what still needs a decision](docs/runbook.md#before-real-use).

## Documents

[Architecture](docs/architecture.md), [data model](docs/data-model.md), [runbook](docs/runbook.md), [threat model](docs/threat-model.md),
[who may do what: AI, rules and people](docs/autonomy.md), [AI cost](docs/tokenomics.md)

Dex's pictures in `frontend/src/ui/dex` are stills of the 3D character from the author's Voice Avatar project, built on CC0 MakeHuman parts.

Advisory data from the GitHub Advisory Database, CC-BY 4.0. Exploited-vulnerability list from CISA KEV, CC0. See `synthetic-data/MANIFEST.md`.
