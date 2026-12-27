import { useQuery } from '@tanstack/react-query'
import { Cpu, Link2, UserRoundCog } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { NavLink, Link, Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { get, post } from '../lib/api'
import type { Case } from '../lib/types'
import { now } from '../lib/time'
import { nextClock, Rail, Reading } from '../ui/clock'
import { Button, plain, Region, useAct, useAsk, useCan, useMe } from '../ui/kit'
import { mine, Path, steps, whereNext } from '../ui/path'
import { Evidence } from './CaseEvidence'
import { Facts } from './CaseFacts'
import { Overview } from './CaseOverview'
import { Proof } from './CaseProof'
import { Reports } from './CaseReports'

const WORK: Record<string, string> = { match: 'Comparing part names', investigate: 'Investigating the sources', draft: 'Writing a draft', check: 'Checking the draft against the facts' }

export function CasePage() {
  const { id } = useParams()
  const q = useQuery({ queryKey: ['case', id], queryFn: () => get<Case>(`/cases/${id}`), refetchInterval: (x) => (x.state.data?.jobs.some((j) => j.status === 'queued' || j.status === 'running') ? 1500 : 15_000) })
  return <Region q={q} what="the case">{(c) => <Full c={c} />}</Region>
}

function Full({ c }: { c: Case }) {
  const me = useMe(), can = useCan(), act = useAct(), [dialog, ask] = useAsk()
  const { pathname } = useLocation(), k = nextClock(c), target = whereNext(c, steps(c)), here = target.split('#')[0] === pathname
  useEffect(() => { document.title = `${c.ref}: ${c.title}, CRA Response Desk` }, [c.ref, c.title, pathname])
  const tabs = useRef<HTMLElement>(null)
  useEffect(() => { const on = tabs.current?.querySelector<HTMLElement>('.active'); if (on && tabs.current) tabs.current.scrollLeft = on.offsetLeft - (tabs.current.clientWidth - on.offsetWidth) / 2 }, [pathname])
  const base = `/cases/${c.id}`, busy = c.jobs.filter((j) => j.status === 'queued' || j.status === 'running')
  const yours = mine(c, me.role, me.duties)
  const confirm = (accept: boolean) => ask({ title: accept ? 'Close without every report' : 'Keep the case open', submit: accept ? 'Confirm closing' : 'Keep open', done: accept ? 'Case closed.' : 'The case stays open.', note: accept ? `Reason given: ${c.close_reason} The clocks stop and the case can no longer be changed.` : undefined, fields: [{ name: 'reason', label: accept ? 'Your note' : 'Why it stays open', type: 'textarea', optional: accept }], send: (v) => post(`${base}/close/decide`, { accept, reason: v.reason }) })
  return (
    <>
      {dialog}
      <div className="case-top"><div className="head"><div><h1>{c.title}</h1><p>{c.ref}{c.cve && `, ${c.cve}`}{c.kind && `, ${me.library.kinds[c.kind].toLowerCase()}`}{c.assignee && `, with ${c.assignee}`}</p></div>
        {c.status !== 'closed' && <CaseMenu c={c} ask={ask} can={can} />}</div></div>
      <div className="case">
        <Path c={c} />
        <div style={{ minWidth: 0 }}>
          <section className={yours && !busy.length ? 'next yours' : 'next'} aria-label="Next step">
            <div>{busy.length ? <div role="status"><h2><Cpu className="i" aria-hidden />{WORK[busy[0].step]}</h2><p className="soft">{busy[0].message ?? (now() - new Date(busy[0].created_at).getTime() > 120_000 ? 'This takes longer than usual. You can carry on by hand.' : 'You can keep working.')}</p></div>
              : c.status === 'closed' ? <><h2>Closed by {c.closed_by}</h2><p className="soft">{c.close_reason}</p></>
                : <><h2>{c.next.text}</h2><p className={yours ? 'person-text' : 'soft'}>{yours ? 'Waiting for you' : `Waiting for the ${c.next.who}`}</p></>}</div>
            <div className="row" style={{ gap: 20 }}>
              {k && <Reading due={k.due_at} small />}
              {c.status === 'closing' && can('case.close_confirm') ? <div className="row"><Button onClick={() => confirm(false)}>Keep open</Button><Button kind="main" busy={act.busy} onClick={() => confirm(true)}>Confirm closing</Button></div>
                : c.status !== 'closed' && !busy.length && (!here || target.includes('#')) && <Link className={yours && !here ? 'button main' : 'button'} to={target}>{here ? 'Show me where' : yours ? 'Start this step' : 'Take a look'}</Link>}
            </div>
          </section>
          <nav className="tabs" ref={tabs} aria-label="Case">{['overview', 'evidence', 'facts', 'reports', 'proof'].map((t) => <NavLink key={t} to={`${base}/${t}`}>{plain(t)}</NavLink>)}</nav>
          {pathname.endsWith('/overview') && <section className="timeline" aria-label="Deadlines"><Rail c={c} big /></section>}
          <Routes>
            <Route path="overview" element={<Overview c={c} />} />
            <Route path="evidence" element={<Evidence c={c} />} />
            <Route path="facts" element={<Facts c={c} />} />
            <Route path="reports/:stage?" element={<Reports c={c} />} />
            <Route path="proof" element={<Proof c={c} />} />
            <Route path="*" element={<Navigate to={`${base}/overview`} replace />} />
          </Routes>
        </div>
      </div>
    </>
  )
}

function CaseMenu({ c, ask, can }: { c: Case; ask: ReturnType<typeof useAsk>[1]; can: (a: string) => boolean }) {
  const people = useQuery({ queryKey: ['analysts'], queryFn: () => get<{ id: string; name: string }[]>('/analysts'), enabled: can('case.edit') })
  if (!can('case.edit')) return null
  const base = `/cases/${c.id}`
  return (
    <div className="row">
      <Button kind="plain" onClick={() => ask({ title: 'Hand the case over', submit: 'Assign', done: 'Case assigned.', fields: [{ name: 'user_id', label: 'Analyst', type: 'select', initial: c.assignee_id ?? '', options: (people.data ?? []).map((p) => [p.id, p.name]) }], send: (v) => post(`${base}/assign`, v) })}><UserRoundCog className="i" aria-hidden />Assign</Button>
      <Button kind="plain" onClick={() => ask({ title: 'Link a related case', submit: 'Link', done: 'Cases linked.', fields: [{ name: 'ref', label: 'Case number' }, { name: 'reason', label: 'How they relate', optional: true }], send: (v) => post(`${base}/links`, v) })}><Link2 className="i" aria-hidden />Link a case</Button>
      {can('case.close') && c.status === 'open' && <Button onClick={() => ask({ title: 'Close this case', submit: 'Close case', done: 'Done.', note: ['early_warning', 'notification', 'final_report'].every((s) => c.reports[s as 'notification'] === 'filed' && !c.updates[s as 'notification']) ? 'Every report is filed, so you can close it yourself.' : 'Not every report or promised update is filed. An approver has to confirm, and the clocks run until then.', fields: [{ name: 'reason', label: 'Why it can be closed', type: 'textarea' }], send: (v) => post(`${base}/close`, v) })}>Close case</Button>}
    </div>
  )
}
