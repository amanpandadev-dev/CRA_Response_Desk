# Data model

The schema is in `backend/migrations`, in order. Every table with tenant data has a `tenant_id`, a policy that compares it with
the current tenant, and forced row-level security. Foreign keys include the tenant, so a row cannot point into another organisation.

| Group | Tables | Notes |
|---|---|---|
| People | `tenants`, `users`, `sessions`, `password_codes`, `support_grants` | Passwords are hashed, and so are the codes of password links. A support grant lasts 24 hours at most |
| Products | `products`, `product_versions`, `sboms`, `components`, `installed_base` | The newest parts list counts. Older ones stay. `installed_base` holds one record per customer record number, whichever source it came from |
| Incoming | `advisories` (shared, public), `feed_runs`, `signals`, `documents` | Outside text is stored as it came and shown as plain text |
| Case | `cases`, `case_links`, `matches`, `findings`, `awareness` | Changing an awareness time needs a second person |
| Facts | `facts` | A new value replaces the old one in time. Nothing is overwritten. Each has a source |
| Clocks | `clocks` | Calculated from awareness, the fix date and the filing. Never typed in |
| Reports | `reports`, `report_fields`, `report_checks`, `approvals`, `filings`, `contradictions` | A filed report is locked by the database. An update is a new version |
| AI | `ai_jobs`, `dead_letters`, `ai_calls`, `model_prices`, `ai_breaker` | `ai_calls` holds the whole prompt and answer and only grows |
| Learning | `corrections` | Kept inside the organisation |
| Proof | `ledger`, `files` | The ledger only grows. Each entry carries the hash of the one before |
| Outside | `integrations`, `tickets`, `servicenow_mock`, `notices` | Tokens and the ERP key are encrypted. `servicenow_mock` is a stand-in |
| Help chat | `help_chats`, `help_messages` | One open chat a person. Messages cannot be changed or deleted. Nothing removes old chats by itself yet |
| Operations | `tenant_health`, `ops_alerts` | Counts only, for the platform team |

## Report states

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> pending_approval: analyst sends it
  pending_approval --> rejected: approver rejects
  rejected --> draft: AI redraft or a person's edit
  draft --> pending_approval: redraft really changed
  pending_approval --> approved: approver approves this exact text
  approved --> draft: a fact it uses changed
  approved --> filed: representative records the receipt
  filed --> [*]
```

A filed report never changes. An update starts a new version at `draft`.
