import { useQuery } from '@tanstack/react-query'
import { get, post } from '../lib/api'
import { Button, count, Empty, money, Region, Section, useAct, When } from '../ui/kit'

interface OpsView {
  tenants: { tenant: string; name: string; open_cases: number; clocks_at_risk: number; clocks_overdue: number; jobs_waiting: number; dead_letters: number; ai_calls_24h: number; ai_errors_24h: number; cost_today: string | number; cost_cap: string | number; ledger_ok: boolean | null; ledger_checked_at: string | null; updated_at: string }[]
  alerts: { id: string; kind: string; message: string; opened_at: string; closed_at: string | null; name: string | null }[]; feeds: { source: string; status: string; items: number; at: string }[]
  queue: { queue_name: string; status: string; n: number }[]; breaker: { provider: string; failures: number; open_until: string | null }[]; grants: { id: string; tenant: string; tenant_name: string; reason: string; expires_at: string }[]
}

export function Ops() {
  const q = useQuery({ queryKey: ['ops'], queryFn: () => get<OpsView>('/ops'), refetchInterval: 15_000 }), act = useAct()
  return (
    <>
      <div className="head"><div><h1>Platform</h1><p>Health of every organisation, in counts only. Case content stays with the organisation.</p></div></div>
      <Region q={q} what="platform health">{(d) => (<>
        <Section title="Alerts">{d.alerts.filter((a) => !a.closed_at).length === 0 ? <Empty title="No open alerts" /> : <ul className="list">{d.alerts.filter((a) => !a.closed_at).map((a) => <li key={a.id}><strong>{a.name}</strong><span>{a.message}</span><span className="soft"><When prefix="Since" at={a.opened_at} /></span></li>)}</ul>}</Section>
        <Section title="Organisations">{d.tenants.length === 0 ? <Empty title="No figures yet">The clock worker writes them every minute.</Empty> : <div className="scroll"><table><thead><tr><th>Name</th><th className="num">Open cases</th><th className="num">Due in 12 h</th><th className="num">Overdue</th><th className="num">AI calls, 24 h</th><th className="num">Not usable</th><th className="num">AI cost today</th><th>Ledger</th></tr></thead><tbody>{d.tenants.map((t) => <tr key={t.tenant}><td>{t.name}</td><td className="num">{t.open_cases}</td><td className="num">{t.clocks_at_risk}</td><td className={t.clocks_overdue ? 'num late-text' : 'num'}>{t.clocks_overdue}</td><td className="num">{t.ai_calls_24h}</td><td className="num">{t.ai_errors_24h}</td><td className="num">{money(Number(t.cost_today))} of {money(Number(t.cost_cap))}</td><td>{t.ledger_ok === null ? <span className="soft">Not checked yet</span> : t.ledger_ok ? 'Intact' : <span className="late-text">Does not verify</span>}</td></tr>)}</tbody></table></div>}</Section>
        <Section title="Support access you were given">{d.grants.length === 0 ? <Empty title="None">An organisation’s admin has to let you in first.</Empty> : <ul className="list">{d.grants.map((g) => <li key={g.id}><div className="between"><div><strong>{g.tenant_name}</strong><p>{g.reason}</p><p className="soft"><When prefix="Until" at={g.expires_at} /></p></div><Button kind="main" busy={act.busy} onClick={() => act.run(async () => { await post('/ops/support/enter', { tenant: g.tenant, grant: g.id }); window.location.assign('/cases') })}>Enter to read</Button></div></li>)}</ul>}</Section>
        <Section title="Feeds and queues"><div className="scroll"><table><tbody>{d.feeds.map((f) => <tr key={f.source}><td>{f.source}</td><td className={f.status === 'failed' ? 'late-text' : ''}>{f.status === 'failed' ? 'Failed, saved copy in use' : `${count(f.items, 'entry', 'entries')}${f.status === 'partial' ? ', more at the next run' : ''}`}</td><td><When at={f.at} /></td></tr>)}{d.queue.map((x) => <tr key={x.queue_name + x.status}><td>Queue: {x.queue_name}</td><td>{x.n} {x.status === 'todo' ? 'waiting' : x.status === 'doing' ? 'running' : 'failed'}</td><td /></tr>)}{d.breaker.filter((b) => b.open_until).map((b) => <tr key={b.provider}><td>Model: {b.provider}</td><td className="late-text">Paused after repeated failures</td><td><When prefix="until" at={b.open_until!} /></td></tr>)}</tbody></table></div></Section></>)}</Region>
    </>
  )
}
