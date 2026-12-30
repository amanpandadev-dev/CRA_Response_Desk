export type Stage = 'early_warning' | 'notification' | 'final_report' | 'user_advisory'
export type Kind = 'vulnerability' | 'incident' | 'none'
export interface Spec { label: string; type: 'text' | 'list' | 'countries' | 'datetime' | 'choice'; by: 'rule' | 'person' | 'both'; options?: string[]; help?: string }
export interface Me {
  id: string; name: string; email: string; role: string; duties: string[]; permissions: string[]; csrf: string; ai_provider: 'offline' | 'anthropic' | 'openai' | 'azure' | 'nvidia'; support_expires: string | null; unread: number; now: string
  tenant: { name: string; slug: string; timezone: string; kind: string; ai_enabled: boolean }
  library: { facts: Record<string, Spec>; countries: Record<string, string>; csirts: Record<string, string>; csirt_note: string; schema_version: string; schema_note: string; rules_version: string; to_verify: string[] | string; counting: string; manual_hours: number; kinds: Record<Kind, string>; categories: Record<string, string> }
}
export interface Clock { stage: Stage; starts_at: string; due_at: string; state: 'running' | 'overdue' | 'met' | 'met_late' | 'stopped'; met_at: string | null }
export interface CaseRow {
  id: string; ref: string; title: string; kind: Kind | null; status: 'open' | 'closing' | 'closed'; version: number; cve: string | null; csirt_country: string | null; opened_at: string; closed_at: string | null; assignee: string | null
  confirmed_products: number; open_matches: number; rejected_matches: number; updates: Partial<Record<Stage, string>>; aware: boolean; aware_at: string | null; awareness_pending: boolean; reports: Partial<Record<Stage, string>>; clocks: Clock[]; products: string[]; open_differences: number; cost_usd: number
  next: { who: string; text: string; tab: string }; due_at: string | null
}
export interface Doc { id: string; kind: string; title: string; body: string; origin: string; occurred_at: string; added_by_name: string | null }
export interface Match { id: string; code: string; product_name: string; product_version: string; component_name: string; component_version: string | null; package_name: string; method: 'rule' | 'ai' | 'person'; reason: string; score: number | null; status: 'suggested' | 'confirmed' | 'rejected'; decided_by_name: string | null; decided_at: string | null; decision_reason: string | null }
export interface Claim { statement: string; direction: 'for' | 'against'; document_id: string; quote: string }
export interface Finding { id: string; run_no: number; conclusion: string; summary: string; claims: Claim[]; questions: string[]; trace: { turn: number; lookup: string; arguments: Record<string, string>; results: number }[]; complete: boolean; stale: boolean; status: 'proposed' | 'accepted' | 'changed'; decided_by_name: string | null; decision_reason: string | null; created_at: string }
export interface Fact { id: string; key: string; value: unknown; source: string; origin: 'rule' | 'person'; confidence: string; document_id: string | null; document_title: string | null; entered_by_name: string | null; reason: string | null; created_at: string }
export interface FieldSpec { key: string; label: string; by: 'rule' | 'ai'; facts: string[]; needs?: string[]; required: boolean; max?: number; help?: string }
export interface FieldRow { key: string; value: string | null; previous: string | null; origin: 'rule' | 'ai' | 'person' | 'empty'; stale: boolean; stale_reason: string | null; updated_at: string }
export interface Check { kind: 'rule' | 'ai'; severity: 'blocker' | 'warning'; field: string; message: string }
export interface Decision { decision: 'approved' | 'rejected' | 'cancelled'; reason_kind: string | null; reason: string | null; fields: string[] | null; content_hash: string | null; by: string | null; decided_at: string }
export interface Report {
  id: string; stage: Stage; label: string; revision: number; status: 'draft' | 'pending_approval' | 'rejected' | 'approved' | 'filed'; status_note: string | null; content_hash: string; locked_hash: string | null; ai_check_done: boolean; ai_drafts: number; drafts_left: number; to_write: string[]
  fields: Record<string, FieldRow>; checks: Check[]; decisions: Decision[]; sent_again: { at: string; by: string; note: string }[]; submitted_by: string | null; drafted_by: string | null; submitted_by_name: string | null; drafted_by_name: string | null; approved_by_name: string | null; submitted_at: string | null; approved_at: string | null; schema_version: string; created_at: string
  filing: { receipt_ref: string; filed_at: string; filed_by_name: string; proof_file_id: string; proof_name: string; proof_sha256: string; recorded_at: string } | null
}
export interface Difference { id: string; report_id: string; stage: Stage; revision: number; fact_key: string; message: string; decision: string | null; decision_reason: string | null; decided_by_name: string | null }
export interface Ticket { id: string; integration: string; title: string; body: string; status: string; external_ref: string | null; external_url: string | null; error: string | null; requested_by_name: string; approved_by_name: string | null; created_at: string }
export interface Case extends CaseRow {
  kind_reason: string | null; in_scope: boolean | null; scope_reason: string | null; csirt_reason: string | null; csirt_name: string | null; close_reason: string | null; assignee_id: string | null; close_requested_by: string | null; closed_by: string | null
  suggestion: { kind: Kind | null; reasons: string[]; in_scope: boolean | null; scope_reason: string }; csirt_hint: { country: string; why: string } | null
  documents: Doc[]; matches: Match[]; no_parts_list: { id: string; code: string; version: string }[]; findings: Finding[]; runs_left: number; prepared_by: string[]
  left_out: { product_version_id: string; code: string; product_version: string; component: string; component_version: string | null; package: string }[]
  awareness: { id: string; aware_at: string; evidence: string; status: string; set_by_name: string; decided_by_name: string | null; created_at: string }[]
  facts: Fact[]; usage: { code: string; country: string; version: string; confidence: string; units: number }[]; report_list: Report[]; differences: Difference[]
  jobs: { id: string; step: string; stage: string; status: string; message: string | null; created_at: string; finished_at: string | null }[]
  links: { id: string; ref: string; title: string; reason: string }[]; tickets: Ticket[]
  ai_cost: { step: string; stage: string; calls: number; tokens_in: number; tokens_out: number; cost_usd: number; latency_ms: number; failed: number }[]
  stages: { stage: Stage; label: string; fields: FieldSpec[] }[]
}
