import { ChevronDown } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { dayTime } from '../lib/time'
import type { CaseRow, Stage } from '../lib/types'
import { clockWords } from './clock'
import { count, Dot, type Mark, useNow } from './kit'

export function mine(c: Pick<CaseRow, 'next'>, role: string, duties: string[]) {
  return c.next.who === role || (c.next.who === 'representative' && duties.includes('representative'))
}

const STAGES: [Stage, string][] = [['early_warning', 'Early warning'], ['notification', '72-hour notification'], ['final_report', 'Final report']]
const HAS: Record<string, string> = { draft: 'Draft', pending_approval: 'Waiting for approval', rejected: 'Sent back', approved: 'Approved, to be filed', filed: 'Filed' }
export const tabPath = (tab: string) => (STAGES.some(([s]) => s === tab) || tab === 'user_advisory' ? `reports/${tab}` : tab)

export interface Step { key: string; label: string; is: Mark; note: string; to: string }

/** The way through a case, in order. It mirrors the server's next action, which stays the authority on who does what. */
export function steps(c: CaseRow, at?: number): Step[] {
  const all: Omit<Step, 'is'>[] = [
    { key: 'product', label: 'Affected product', to: 'evidence', note: c.confirmed_products ? [c.products.join(', '), c.open_matches && c.kind !== 'none' ? `${count(c.open_matches, 'match', 'matches')} still to decide` : ''].filter(Boolean).join('. ') : c.kind === 'none' ? 'None' : c.open_matches ? `${count(c.open_matches, 'match', 'matches')} to decide` : c.rejected_matches ? 'None left after your decisions' : 'Not found yet' },
    { key: 'classification', label: 'Classification', to: 'overview#classification', note: c.kind ? { vulnerability: 'Exploited vulnerability', incident: 'Severe incident', none: 'Nothing to report' }[c.kind] : 'Is it reportable?' },
  ]
  if (c.kind !== 'none') all.push(
    { key: 'awareness', label: 'Awareness', to: 'overview#awareness', note: c.awareness_pending ? 'A change waits for approval' : c.aware_at ? dayTime(c.aware_at) : 'Starts the clocks' },
    { key: 'csirt', label: 'Coordinating CSIRT', to: 'overview#csirt', note: c.csirt_country ? 'Confirmed' : 'Who receives the reports' },
    ...STAGES.map(([s, label]) => {
      const k = c.clocks.find((x) => x.stage === s), st = c.reports[s]
      const time = k && (k.state === 'running' || k.state === 'overdue') ? clockWords(k, at) : ''
      return { key: s, label, to: `reports/${s}`, note: st === 'filed' ? (k ? clockWords(k) : 'Filed') : [st && HAS[st], time].filter(Boolean).join(', ') || (s !== 'final_report' ? 'Not started' : c.next.tab === 'facts' ? 'Needs the date of the fix' : 'After the fix or the notification') }
    }))
  all.push({ key: 'close', label: 'Close the case', to: 'overview', note: c.status === 'closed' ? 'Closed' : c.status === 'closing' ? 'Waits for an approver' : 'When every report is filed' })
  const done: Record<string, boolean> = { product: c.confirmed_products > 0 || c.kind === 'none', classification: !!c.kind, awareness: c.aware && !c.awareness_pending, csirt: !!c.csirt_country, close: c.status === 'closed', ...Object.fromEntries(STAGES.map(([s]) => [s, c.reports[s] === 'filed'])) }
  const now = nowKey(c, done), doubt = c.confirmed_products > 0 && c.open_matches > 0 && c.kind !== 'none' && c.status !== 'closed'
  return all.map((s) => ({ ...s, is: s.key === now ? 'now' : s.key === 'product' && doubt ? 'late' : done[s.key] ? 'done' : 'open' }))
}

function nowKey(c: CaseRow, done: Record<string, boolean>): string {
  if (c.status === 'closed') return ''
  if (c.status === 'closing') return 'close'
  for (const k of ['product', 'classification']) if (!done[k]) return k
  if (c.kind === 'none') return 'close'
  if (!done.awareness) return 'awareness'
  if (!done.csirt) return 'csirt'
  if (STAGES.some(([s]) => s === c.next.tab)) return c.next.tab
  if (c.next.tab === 'evidence') return 'product'
  if (c.next.tab === 'facts') return 'final_report'
  return 'close'
}

export const nowStep = (c: CaseRow) => steps(c).find((s) => s.is === 'now')?.key

/** Where the next action is done, down to the part of the page. */
export function whereNext(c: CaseRow, all: Step[]): string {
  const s = all.find((x) => x.is === 'now')
  return `/cases/${c.id}/${s && c.next.tab === 'overview' ? s.to : tabPath(c.next.tab)}`
}

export function Path({ c }: { c: CaseRow }) {
  const all = steps(c, useNow()), [open, setOpen] = useState(false), i = all.findIndex((s) => s.is === 'now'), base = `/cases/${c.id}`
  return (
    <nav className="path" aria-label="Steps of this case" data-open={open}>
      <button type="button" className="path-toggle" aria-expanded={open} onClick={() => setOpen(!open)}><Dot is={i < 0 ? 'done' : 'now'} /><span>{i < 0 ? 'Every step is done' : `Step ${i + 1} of ${all.length}: ${all[i].label.toLowerCase().replace('csirt', 'CSIRT')}`}</span><ChevronDown className="i" aria-hidden /></button>
      <ol>{all.map((s) => (
        <li key={s.key} className={s.is === 'open' ? 'later' : s.is}><Link to={`${base}/${s.to}`} aria-current={s.is === 'now' ? 'step' : undefined} onClick={() => setOpen(false)}><Dot is={s.is} /><span>{s.label}<span className="sr">{s.is === 'done' ? ', done' : s.is === 'now' ? ', next' : s.is === 'late' ? ', needs a decision' : ', open'}</span></span><small>{s.note}</small></Link></li>
      ))}</ol>
    </nav>
  )
}
