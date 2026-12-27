import { useQuery } from '@tanstack/react-query'
import { CircleCheckBig } from 'lucide-react'
import { Link } from 'react-router-dom'
import { get, post } from '../lib/api'
import { left } from '../lib/time'
import type { Stage } from '../lib/types'
import { Button, Empty, plain, Region, Section, useAct, useAsk, useCan, useMe, useNow, When } from '../ui/kit'

interface Queue {
  reports: { id: string; case_id: string; stage: Stage; revision: number; status: string; submitted_at: string; status_note: string | null; submitted_by: string; ref: string; title: string; due_at: string | null }[]
  awareness: { id: string; case_id: string; aware_at: string; evidence: string; set_by: string; ref: string; title: string }[]
  closing: { case_id: string; ref: string; title: string; close_reason: string; requested_by: string }[]
  tickets: { id: string; case_id: string; integration: string; title: string; body: string; status: string; error: string | null; requested_by: string; ref: string }[]
}

export function Approvals() {
  const q = useQuery({ queryKey: ['approvals'], queryFn: () => get<Queue>('/approvals'), refetchInterval: 20_000 }), t = useNow(), can = useCan(), act = useAct(), me = useMe(), [dialog, ask] = useAsk()
  const awareness = (id: string, accept: boolean) => ask({ title: accept ? 'Confirm the new awareness time' : 'Refuse the new awareness time', about: id, submit: accept ? 'Confirm' : 'Refuse', done: 'Decided.', fields: [{ name: 'reason', label: 'Reason', type: 'textarea', optional: accept }], send: (v) => post(`/awareness/${id}/decide`, { accept, reason: v.reason }) })
  return (
    <>
      {dialog}
      <div className="head"><div><h1>Approvals</h1><p>{can('report.decide') ? 'What needs a second person. Nothing leaves the Desk without one.' : 'What is waiting for an approver.'}</p></div></div>
      <Region q={q} what="approvals">{(d) => {
        const wait = d.reports.filter((r) => r.status === 'pending_approval'), file = d.reports.filter((r) => r.status === 'approved')
        const list = (rows: Queue['reports'], label: string, yours: boolean) => <ul className="list">{rows.map((r) => <li key={r.id}><div className="between"><div><h3>{r.title}</h3><p className="soft">{r.ref}, {plain(r.stage).toLowerCase()}{r.submitted_by && `, sent by ${r.submitted_by}`}</p>{r.status_note && <p>{r.status_note}</p>}</div><div className="row" style={{ gap: 20 }}>{r.due_at && <span className={new Date(r.due_at).getTime() < t ? 'm late-text' : 'm'}>{left(r.due_at, t)}</span>}<Link className={yours ? 'button main' : 'button'} to={`/cases/${r.case_id}/reports/${r.stage}`}>{label}</Link></div></div></li>)}</ul>
        if (!d.reports.length && !d.awareness.length && !d.closing.length && !d.tickets.length) return <div className="section"><Empty title="Nothing is waiting" icon={<CircleCheckBig aria-hidden strokeWidth={1.5} />}>You get a notice when a report, a changed time or a ticket needs a second person.</Empty></div>
        return (<>
          {wait.length > 0 && <Section title="Reports to approve">{list(wait, can('report.decide') ? 'Read and decide' : 'Open', can('report.decide'))}</Section>}
          {file.length > 0 && <Section title="Approved, to be filed by the representative">{list(file, me.duties.includes('representative') ? 'File it' : 'Open', me.duties.includes('representative'))}</Section>}
          {d.awareness.length > 0 && <Section title="Changed awareness times"><ul className="list">{d.awareness.map((a) => <li key={a.id}><div className="between"><div><h3>{a.title}</h3><p>New time: <strong><When at={a.aware_at} /></strong></p><p className="quote">{a.evidence}</p><p className="soft">{a.ref}, proposed by {a.set_by}</p></div>{can('awareness.confirm') && <div className="row"><Button onClick={() => awareness(a.id, false)}>Refuse</Button><Button kind="main" onClick={() => awareness(a.id, true)}>Confirm</Button></div>}</div></li>)}</ul></Section>}
          {d.closing.length > 0 && <Section title="Cases to close without every report"><ul className="list">{d.closing.map((x) => <li key={x.case_id}><div className="between"><div><h3>{x.title}</h3><p className="quote">{x.close_reason}</p><p className="soft">{x.ref}, asked by {x.requested_by}</p></div><Link className="button" to={`/cases/${x.case_id}/overview`}>Open</Link></div></li>)}</ul></Section>}
          {d.tickets.length > 0 && <Section title="Tickets to release"><ul className="list">{d.tickets.map((x) => <li key={x.id}><div className="between"><div><h3>{x.title}</h3><p className="quote">{x.body}</p><p className="soft">{x.ref}, to {x.integration === 'github' ? 'GitHub Issues' : 'ServiceNow (simulated)'}, asked by {x.requested_by}</p>{x.error && <p className="error">{x.error}</p>}</div>{can('ticket.decide') && <div className="row"><Button busy={act.busy} onClick={() => act.run(() => post(`/tickets/${x.id}/decide`, { accept: false }), 'Ticket refused.')}>Refuse</Button><Button kind="main" busy={act.busy} onClick={() => act.run(() => post(`/tickets/${x.id}/decide`, { accept: true }), 'Ticket released.')}>{x.error ? 'Try again' : 'Approve and send'}</Button></div>}</div></li>)}</ul></Section>}
        </>)
      }}</Region>
    </>
  )
}
