# Threat model

**What is worth protecting:** unpatched vulnerabilities and who is exposed to them, the proof that a deadline was met, and the
decision to report. **Who might attack:** an outsider, a customer or feed sending hostile text, a curious colleague, another
organisation on the same server, platform staff, and someone who has got into the server.

| Threat | Protection | Tested by | What remains |
|---|---|---|---|
| One organisation reads another's cases | Forced row-level security. The app's role is not the owner and cannot skip it. Keys include the tenant | `test_isolation.py` | A database superuser sees everything |
| Someone does what their role may not | One permission table, checked on the server for each route | `test_roles.py` walks every role and route | Wrongly assigned roles |
| One person drafts and approves | Approver must differ from the drafter and sender | `test_workflow.py` | Two people working together |
| Approving text that changed meanwhile | Approval carries the hash of the text shown | `test_workflow.py` | None known |
| Hostile text steers the AI | No AI step can write, send or approve. Quotes must exist in the source. Unsupported facts are refused | `test_ai.py` | The model can still give a wrong opinion. People decide |
| Hostile text runs in the browser | Shown as text only. Strict content policy | `render.test.tsx` | None known |
| Stolen session or forged request | HTTP-only, same-site cookie, forgery token, origin check, 60 minutes idle limit | `test_api.py` | **No second factor and no single sign-on yet** |
| Guessing passwords | Slow hash, lockout, rate limit, same answer for unknown accounts | `test_api.py` | Rate limits are per process, not shared |
| Changing history | The database refuses changes to the ledger, AI calls, approvals, filings and filed reports. Hash chain. Signed checkpoint outside the database. `verify` also compares the records with the ledger, see below | `test_ledger.py`, `test_round2.py` | Someone with the database, the checkpoint volume **and** the key can rewrite it. Entries since the last checkpoint are the weakest |
| Platform staff look at cases | Only with a grant from the organisation, read-only, 24 hours at most, on that organisation's ledger | `test_api.py` | Staff with server access |
| The product admin takes over a company admin's account | The company's ledger records each link and each added admin, and its admins, approvers and auditors get a notice. Links work once, for 72 hours | `test_companies.py` | **Found afterwards, not prevented.** The product admin sees the link, because the Desk sends no email |
| Help chats show the platform team more than they should | The team can read a chat only after the person asked for the team, and only that chat. Taking the request back hides it again. Passwords and keys are removed from messages before they are saved. The ledger records who joined, without the text | `test_help.py` | What a person types about a case is read by the team once they ask for it. Removal finds known patterns only |
| Dex gives a wrong or invented answer | It may use help articles only. Numbers, dates and names that no article holds are refused, then the article itself is shown. It gives no legal advice | `test_help.py` | It can pick an article that does not fit. The article's title is always shown |
| Someone asks for a new password in another person's name | Asking changes nothing. A person has to check and make the link. Same answer for unknown accounts | `test_companies.py` | An admin who does not check |
| Hostile uploads | Size limits. Proof must really be PDF, PNG or JPEG. Files are only ever downloaded | `test_api.py` | **No virus scan** |
| The ERP connection is pointed at an internal address, or the key goes to a stranger | Only `https://….supabase.co` is accepted, redirects are not followed, a new address needs its key again | `test_erp.py` | The Supabase secret key has full rights in that project. Use one that holds only the ERP tables |
| Live updates tell one company about another | Each connection hears its own company only. A message holds a case id and no content, and the pages ask the normal routes | `test_live.py` | A connection lasts up to two minutes after a session ends, and then says only that something changed |
| Secrets leak | Kept in `.env`, integration tokens encrypted, logs scrubbed, secret scan in CI | `test_api.py` | Secrets are environment variables. Use a secret store in production |
| Denial of service by cost | Daily cap, limits per case, breaker | `test_ai.py` | A real case can hit the cap. People then write by hand |
| Compromised dependency | Lockfiles with hashes, images pinned by digest, image scan in CI | CI | New flaws between scans |

## What the ledger check covers

`python -m desk.cli verify` and the Platform page compare these with their ledger entries: cases, deadlines, awareness times, matches,
findings, facts, documents, signals, tickets, corrections, differences, reports with sender, approver and approval time, approvals,
filings, parts lists as files, and the proof files on disk.

It does not cover the status of drafts, the single rows of a parts list, products and where they are installed, and users created at installation.

An evidence pack carries its own check, `verify.py`, which needs only Python 3.9. It finds a changed, missing or added file. Someone who rewrites
the whole pack, ledger entries included, can make it agree with itself. So compare the `manifest_sha256` it prints with the entry
`evidence.exported` in the Desk.
