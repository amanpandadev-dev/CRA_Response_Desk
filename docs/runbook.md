# Runbook

## Before real use

These are decisions for people, not settings.

- [ ] **Lawyer:** confirm the deadlines and trigger wording in `backend/desk/library`, how weekends count, and the CSIRT list. They come from the requirements document and carry open questions there.
- [ ] **Report fields:** compare them with the real form on the ENISA platform.
- [ ] **Licences:** a named person signs or rejects each entry in `licence-exceptions.json`. CI fails until then.
- [ ] **AI:** data-protection check, then a paid evaluation run against the real model. Until both are done, keep `offline`.
- [ ] **Gold set:** one author wrote both the examples and the rules. Have a security expert label a sample.
- [ ] **Sign-in:** put single sign-on with a second factor in front.
- [ ] **Notices** appear only inside the app. Decide how to reach people at night, by email or pager.

## Every day

| Look at | Good | If not |
|---|---|---|
| Platform page, alerts | None open | See below |
| Platform page, ledger | “Intact” for each organisation | [Ledger does not verify](#ledger-does-not-verify) |
| Queue | Nothing failed | `docker compose logs ai-worker` |

## Commands

In Docker, put `docker compose run --rm clock-worker` in front. In development, put `./scripts/dev.sh run -m` in place of `python -m`.

| Command | Does |
|---|---|
| `python -m desk.cli verify` | Checks every ledger against its hashes and checkpoint. Exit code 1 if one fails |
| `python -m desk.cli checkpoint` | Writes a signed checkpoint now. Runs by itself at 02:00 UTC |
| `python -m desk.cli sweep` | Runs reminders and sends lost jobs again. Runs by itself every minute |
| `python -m desk.cli feeds` | Refreshes public feeds. Runs by itself every six hours. Needs internet access, so use `ai-worker` |
| `python -m desk.cli add-tenant …` | New organisation with its first admin. Use the `migrate` service. With `--platform` it is the platform team, and the person is a product admin |
| `python -m desk.cli add-platform-person --email … --person … --role product_admin` | Adds a product admin or an `operator`, or makes a new password link for one who is already there. `--org` is the short name of the platform team, `platform` by default |

## Companies and passwords

The product admin adds companies and their first admins on the **Companies** page. Company admins add everyone else under **Settings**.

| Who forgot the password | Who makes the link |
|---|---|
| An employee | An admin of their company, under Settings |
| A company admin | The product admin, under Companies, or another admin of the same company |
| A product admin or operator | Someone with server access, with `add-platform-person` |

“Forgot your password?” on the sign-in page only tells these people that someone asked. Check by phone that the request is real, then send the link. It works once, for 72 hours. The old password works until then.

## Help chat

People in the companies ask **Dex**, in the bottom right corner. When Dex cannot help, or they ask for a person, the chat appears for every `operator` under **Help requests**, with a notice. Choose it, join, answer, and end it as solved or not solved.

- Operators get notices inside the app only. Agree who watches the page, and when. Dex tells people that it cannot say how long an answer takes.
- Add team members with `add-platform-person … --role operator`.
- A chat never shows a case. To see one, ask a company admin for support access.

## The Data page

Only a company admin sees **Data**. It lists every kind of data the Desk works with: what it holds, how it comes in, what it is used for and what is there now. Products, parts lists, customers and the company's own vulnerabilities can be added there, one at a time or as a file.

## Customers and units

A company admin uploads them on the **Data** or **Products** page as a CSV file, up to 5 MB and 50,000 records. The page offers an example file. A single record can be typed in on the **Data** page.

| Column | Needed | Notes |
|---|---|---|
| `id` | Yes | Your own record number. The same id updates the same record, whichever source it came from |
| `product` | Yes | The product code under Products |
| `customer`, `country`, `units` | Yes | Country as two letters, such as `DE`. Units as a whole number |
| `version` | No | If it is not under Products, the units count as “unknown version” |
| `contact`, `confidence` | No | Confidence is `confirmed`, `likely` or `unknown`. Empty means `likely` |

The Desk first shows what would change, and saves only after that. Lines with mistakes are listed and left out. “Every customer” also removes the records that are not in the file. A line with a mistake never removes a record. Commas, semicolons and tabs all work, and so do the text formats Excel writes.

## Your own vulnerability list

A company admin adds entries on the **Data** page, one at a time or as a CSV file with up to 1,000 entries. They can also come from the ERP. The page offers an example file, and `synthetic-data/brevaria-vulnerability-list.csv` fits the demo company Brevaria.

| Column | Needed | Notes |
|---|---|---|
| `id` | Yes | The number in your own list. One id is one entry, whichever way it came in |
| `title` | Yes | Up to 250 characters |
| `cve` | No | Such as `CVE-2021-44228` |
| `product`, `version`, `component` | No | The product code must be under Products |
| `details`, `found_by`, `found_on` | No | The day as `2026-12-31` |

Each new entry becomes a signal. An analyst opens a case from it or dismisses it. An entry that is there already stays as it is, because it may be evidence in a case. To correct one, dismiss its signal and add it again under a new id. A scanner export works after its columns are renamed to these.

## Connect an ERP

The Desk reads a manufacturer's ERP from four tables in a Supabase project: products, versions with their parts lists, customers with their units, and the company's own vulnerability list. It reads every five minutes, and at once with **Read now** under Settings. It never writes there.

**A real project**
1. Run `supabase/01-tables.sql` in the project's SQL editor, and fill the tables. `supabase/02-demo-data.sql` holds the demo data.
2. As the company admin, open Settings, ERP connection, and enter the project address and its secret key. The publishable key reads nothing, because the tables hold customer names and have row-level security without a policy.

The secret key can read and change the whole project. Use a project that holds only these tables.

**The local mock** is the same four tables behind PostgREST, the API server that Supabase uses. In `.env`, set `COMPOSE_PROFILES=erp`, `DESK_ERP_MOCK_URL=http://erp-api:3000` and `ERP_MOCK_SECRET` (a random value of at least 32 characters). Then:

```bash
docker compose up -d --build
python scripts/new_company.py
```

The script creates Brevaria Motion with one person for each role and duty, connects the mock, and leaves an early warning for an approver. To see a new entry arrive, add one to the mock and press **Read now**:

```bash
docker compose exec erp-db psql -U postgres -d erp -c "INSERT INTO erp_vulnerabilities (id, title, details) VALUES ('VL-10', 'New finding', 'Details')"
```

- A vulnerability becomes a signal. It never opens a case. Changing or closing an entry in the ERP later does not change the signal.
- Records that the ERP no longer has are removed, but only those that came from it. A table that is suddenly empty removes nothing.
- When a read fails, the last good data stays and Settings shows the reason.

## Live updates

Each open page keeps one connection to `/api/live`. When anyone in the company, or the Desk itself, does something that goes on the ledger, every open page of that company asks for fresh data at once. The word “Live” at the top shows that the connection works. Without it, pages refresh every 20 to 30 seconds. A reverse proxy must not buffer `/api/live`.

## When something breaks

**Clocks stopped.** Deadlines are stored, so none is lost. Restart `clock-worker`. It catches up on reminders at once. Until then, work from the board: it calculates the time left itself.

**The model fails or is slow.** After four failures in a row, calls pause for two minutes. Drafts can be written by hand at any time. For a longer outage, the admin switches AI off under Oversight.

**A deadline has passed.** File as soon as possible anyway. The clock then shows “Filed late”, and the ledger shows when. Do not change the awareness time to make it fit.

**Database down.** Nothing can be saved. Write the report by hand from the last evidence pack and file it on the ENISA platform. Record the receipt later with its real time.

### Ledger does not verify

1. Treat it as a security incident. Do not repair anything and do not restart the database.
2. Copy the database and the checkpoint volume.
3. Compare with the last good backup. The message names the first entry that does not match.

**What the hash chain can and cannot show.** It shows that an entry was changed, removed or reordered, as long as the checkpoint is
out of the attacker's reach. By default the checkpoint is a second volume on the same machine, which does not protect against
someone who controls that machine. In production, send checkpoints to write-once storage under another account, and keep
`DESK_CHECKPOINT_KEY` there. Entries written since the last checkpoint are protected by the chain only.

## Backup and restore

```bash
PGURL=postgresql://postgres:PASSWORD@HOST:5432/desk DATA=/path/to/data ./scripts/backup.sh
PGURL=postgresql://postgres:PASSWORD@HOST:5432/new_empty_db DATA=/path/to/new_folder ./scripts/restore.sh backups/TIME
```

A backup contains everything, including unpatched vulnerabilities, so encrypt it and limit who can read it. `.env` is **not** in it:
keep `DESK_ENCRYPTION_KEY` and `DESK_CHECKPOINT_KEY` somewhere safe, or integration tokens and checkpoints cannot be read.
After a restore, run `desk.cli verify` on the copy. Restore order matters for roles: run `deploy/init-roles.sh` on the new server first.

Tested on 27 December 2026 with the development database: restored into an empty database, and all four ledgers verified.
Not tested with the Docker volumes. In Compose the database has no open port, so run `pg_dump` inside the `db` container.

## Update

Back up, then `docker compose up --build --detach`. The `migrate` service runs first, and nothing starts if it fails. Migrations only
go forward, so going back means restoring the backup.
