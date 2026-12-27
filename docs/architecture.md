# Architecture

One web app, two workers and one Postgres database.

```mermaid
flowchart LR
  B[Browser: React] -->|session cookie| A[API: FastAPI]
  A --> D[(Postgres: forced row-level security)]
  D -->|queue| W[AI worker]
  D -->|every minute| C[Clock worker]
  W -->|facts and texts, no customers| M[Claude, or offline rules]
  A --> F[(Proof files)]
  C --> K[(Signed checkpoints, separate volume)]
  P[ENISA platform] -.->|a person files by hand| A
```

| Part | Where | Job |
|---|---|---|
| API | `backend/desk/api` | Sign-in, permissions, one database transaction per request |
| Services | `backend/desk/*.py` | Cases, facts, clocks, reports, learning, evidence. All rules live here, not in the API or the page |
| Rules as data | `backend/desk/library` | Deadlines, report fields, countries and CSIRTs, each with a version |
| AI steps | `backend/desk/ai` | Match, investigate, draft, check. Each returns a suggestion. None writes to the database |
| Queue | `backend/desk/worker.py` | Procrastinate on Postgres. Messages carry ids only |
| Web | `frontend/src` | Permissions come from the server. Hiding a button is never the protection. All colours, fonts and spacing are set in `app.css`: yellow waits for you, blue is the AI, teal is done, red is late, and black is the main button |

## Decisions

- **One set of facts.** Reports never hold their own facts. When a fact changes, only the fields that use it change or are marked, and an approval of a changed report is cancelled.
- **Approval is tied to the exact text.** The approver's browser sends the hash of what it showed. If anything changed since, approval is refused.
- **Clocks run in their own worker**, without internet access, so a slow model cannot delay a reminder.
- **Work survives a crash.** A job is a row in the case database first and a queue message second. A sweep each minute sends lost messages again.
- **AI off is a normal state.** Every AI step has a way to do it by hand.
- **LangGraph runs only the investigator**, the one step that chooses its own lookups. The other steps are single calls.

## Different from the requirements

| Requirement | Built | Why |
|---|---|---|
| promptfoo | Evaluation in `backend/desk/evals.py` | Same gold sets and thresholds, run by the normal tests |
| Langfuse | Calls, tokens and cost in our own tables | The ledger needs them anyway. It was optional |
| ScanCode | `scripts/check-licences.py` on both lockfiles | Quick enough for each commit. It does not read source files or the base image |
| OSV and NVD | Not connected | The KEV, EUVD and GitHub advisory feeds cover the demo. OSV's data licence is open |
| Keycloak | Signed sessions with a role table | The requirements allow this for the demo. There is no single sign-on or second factor yet |

## Motion in the web app

`frontend/src/ui/motion.ts` holds all of it. `startMotion` watches the page and plays each entrance once, when a part comes into view. Parts are never hidden by a style, so a failed script cannot hide a deadline. `useScrub` ties the scenes of the page before sign-in (`frontend/src/pages/Story.tsx`) to the scrollbar. Both stop when the operating system asks for reduced motion.
