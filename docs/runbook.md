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
| `python -m desk.cli add-tenant …` | New organisation with its first admin. Use the `migrate` service |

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
