import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { get, post } from '../lib/api'
import { dateTime } from '../lib/time'
import type { Case, Fact, Me } from '../lib/types'
import { type AskField, Button, By, Region, Section, toLocalOr, useAsk, useCan, useMe, When } from '../ui/kit'

export function show(key: string, v: unknown, lib: Me['library']): string {
  const type = lib.facts[key]?.type
  if (v === null || v === undefined || v === '') return ''
  if (type === 'countries') return (v as string[]).map((c) => lib.countries[c] ?? c).join(', ')
  if (type === 'list') return (v as string[]).join(', ')
  if (type === 'datetime') return dateTime(String(v))
  return String(v)
}

export function Facts({ c }: { c: Case }) {
  const me = useMe(), can = useCan(), [dialog, ask] = useAsk(), [open, setOpen] = useState<string | null>(null)
  const have = Object.fromEntries(c.facts.map((f) => [f.key, f])) as Record<string, Fact>
  const edit = can('case.edit') && c.status !== 'closed'
  const skip = c.kind === 'incident' ? ['vulnerability_id', 'vulnerability_description', 'customer_firmware_version'] : ['incident_nature', 'malicious_act_suspected']
  const keys = Object.keys(me.library.facts).filter((k) => have[k] || !skip.includes(k))
  const set = (key: string) => {
    const s = me.library.facts[key], old = have[key]
    const value: AskField = { name: 'value', label: s.label, hint: s.help, ...(s.type === 'countries' ? { type: 'checks', options: Object.entries(me.library.countries), initial: old?.value ?? [] } : s.type === 'choice' ? { type: 'radio', options: s.options!.map((o) => [o, o]), initial: old?.value ?? '' }
      : s.type === 'datetime' ? { type: 'datetime', initial: toLocalOr(old?.value) } : { type: 'textarea', initial: old?.value ?? '' }) } as AskField
    ask({
      title: old ? `Change: ${s.label}` : `Add: ${s.label}`, submit: 'Save fact', done: 'Saved. Everything that used it was updated or marked.', note: 'Reports that use this fact are checked again. An approval of a report that changes is cancelled.',
      fields: [value, { name: 'source', label: 'Where it comes from', hint: 'A ticket, a release note, a person and date.' }, { name: 'document_id', label: 'Source in this case', type: 'select', optional: true, options: c.documents.map((d) => [d.id, d.title]) }, ...(old?.origin === 'person' ? [{ name: 'reason', label: 'Why it changes', type: 'textarea' } as AskField] : [])],
      send: (v) => post(`/cases/${c.id}/facts`, { key, value: v.value, source: v.source, document_id: v.document_id || null, reason: v.reason || null }),
    })
  }
  return (
    <Section title="Case facts" note="One set of facts feeds every report. Each fact shows where it came from, and earlier values are kept.">
      {dialog}
      <dl className="facts">{keys.map((k) => {
        const f = have[k], s = me.library.facts[k]
        return (
          <div key={k}><dt>{s.label}</dt>
            <dd>{f ? <><div>{show(k, f.value, me.library)}</div><div className="soft"><By who={f.origin} /> {f.source}{f.entered_by_name && `, entered by ${f.entered_by_name}`}, <When at={f.created_at} /></div>{f.reason && <div className="soft">Reason: {f.reason}</div>}</> : <span className="soft">{s.by === 'rule' ? 'Filled in by the rules' : 'Not known yet'}</span>}
              {open === k && <History c={c} k={k} />}</dd>
            <div className="row">{f && <Button kind="plain" aria-label={`History of ${s.label}`} aria-expanded={open === k} onClick={() => setOpen(open === k ? null : k)}>History</Button>}{edit && s.by !== 'rule' && <Button aria-label={`${f ? 'Change' : 'Add'} ${s.label}`} onClick={() => set(k)}>{f ? 'Change' : 'Add'}</Button>}</div></div>
        )
      })}</dl>
    </Section>
  )
}

function History({ c, k }: { c: Case; k: string }) {
  const me = useMe()
  const q = useQuery({ queryKey: ['history', c.id, k], queryFn: () => get<{ value: unknown; source: string; origin: 'rule' | 'person'; reason: string | null; created_at: string; superseded_at: string | null; entered_by_name: string | null }[]>(`/cases/${c.id}/facts/${k}/history`) })
  return <div style={{ marginTop: 10 }}><Region q={q} what="history">{(rows) => <ul className="list">{rows.map((r) => <li key={r.created_at}><span>{show(k, r.value, me.library)}</span><span className="soft">{r.source}{r.entered_by_name && `, ${r.entered_by_name}`}, <When at={r.created_at} />{r.superseded_at ? <>, replaced <When at={r.superseded_at} /></> : ', current'}{r.reason && `. ${r.reason}`}</span></li>)}</ul>}</Region></div>
}
