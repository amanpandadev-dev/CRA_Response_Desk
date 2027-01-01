import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { get, patch } from '../lib/api'
import { Button, money, Region, Section, useAct, useAsk, useCan, useMe } from '../ui/kit'

interface View {
  open_cases: number; at_risk: number; overdue: number; waiting_approval: number; waiting_filing: number; deadlines: { met: number; late: number; overdue: number }
  ai: { ai_enabled: boolean; daily_cost_cap: number; spent_today: number; spent_month: number }
  steps: { step: string; provider: string; model: string; calls: number; failed: number; tokens_in: number; tokens_out: number; cost_usd: number; latency_ms: number }[]
  cases: { id: string; ref: string; title: string; calls: number; tokens_in: number; tokens_out: number; cost_usd: number }[]
}
const STEP: Record<string, string> = { match: 'Match parts', investigate: 'Investigate', draft: 'Draft', check: 'Check', help: 'Help chat' }

export function Oversight() {
  const q = useQuery({ queryKey: ['oversight'], queryFn: () => get<View>('/oversight'), refetchInterval: 30_000 }), can = useCan(), act = useAct(), me = useMe(), [dialog, ask] = useAsk(), admin = can('tenant.admin')
  return (
    <>
      {dialog}
      <div className="head"><div><h1>Oversight</h1><p>Deadlines, and what the AI does and costs.</p></div></div>
      <Region q={q} what="oversight">{(d) => (<>
        <div className="figures">{([['Open cases', d.open_cases], ['Due within 12 hours', d.at_risk], ['Overdue', d.overdue, true], ['To approve', d.waiting_approval], ['To file', d.waiting_filing]] as [string, number, boolean?][]).map(([l, n, bad]) => <div key={l} className={bad && n > 0 ? 'late' : ''}><strong>{n}</strong><span className="soft">{l}</span></div>)}</div>
        <Section title="Deadlines so far">{d.deadlines.met + d.deadlines.late + d.deadlines.overdue > 0 ? <><div className="share" aria-hidden>{([['', d.deadlines.met], ['c', d.deadlines.late], ['b', d.deadlines.overdue]] as [string, number][]).filter(([, n]) => n > 0).map(([k, n]) => <i key={k} className={k} style={{ flex: n }} />)}</div><ul className="key"><li>{d.deadlines.met} filed in time</li><li className="c">{d.deadlines.late} filed late</li><li className="b">{d.deadlines.overdue} overdue now</li></ul></> : <p className="soft">No deadline has passed yet.</p>}</Section>
        <Section title={d.ai.ai_enabled ? 'AI is on' : 'AI is off'} note={d.ai.ai_enabled ? 'It suggests matches, evidence and wording. Switching it off stops new AI work at once. Every step can be done by hand, and the clocks run on.' : 'Rules, clocks and approvals work as before. People write the wording.'}
          side={admin && <div className="row" style={{ gap: 20 }}><Button onClick={() => ask({ title: 'Change the daily cost cap', submit: 'Save cap', done: 'Cap saved.', fields: [{ name: 'daily_cost_cap', label: 'US dollars a day', type: 'number', initial: String(d.ai.daily_cost_cap), hint: 'When it is reached, drafting pauses until midnight UTC.' }], send: (v) => patch('/admin/settings', { daily_cost_cap: Number(v.daily_cost_cap) }) })}>Change cap</Button><button type="button" className="switch" role="switch" aria-checked={d.ai.ai_enabled} disabled={act.busy} onClick={() => act.run(() => patch('/admin/settings', { ai_enabled: !d.ai.ai_enabled }), d.ai.ai_enabled ? 'AI is off.' : 'AI is on.')}>Use AI<i aria-hidden /></button></div>}>
          <div className="stack" style={{ maxWidth: 480 }}><div className="between"><span>Spent today</span><span>{money(d.ai.spent_today)} of {money(d.ai.daily_cost_cap)}</span></div><div className="meter" role="img" aria-label={`${money(d.ai.spent_today)} of ${money(d.ai.daily_cost_cap)} spent today`}><i style={{ transform: `scaleX(${d.ai.daily_cost_cap ? Math.min(1, d.ai.spent_today / d.ai.daily_cost_cap) : 0})` }} /></div><p className="soft">{money(d.ai.spent_month)} this month.{me.ai_provider === 'offline' && ' The built-in rules are in use. They cost nothing and are not a language model.'}</p></div>
        </Section>
        <Section title="By step">{d.steps.length === 0 ? <p className="soft">No AI calls yet.</p> : <div className="scroll"><table><thead><tr><th>Step</th><th>Model</th><th className="num">Calls</th><th className="num">Not usable</th><th className="num">Tokens in</th><th className="num">Tokens out</th><th className="num">Typical time</th><th className="num">Cost</th></tr></thead><tbody>{d.steps.map((s) => <tr key={s.step + s.model}><td>{STEP[s.step] ?? s.step}</td><td>{s.model}</td><td className="num">{s.calls}</td><td className="num">{s.failed}</td><td className="num">{s.tokens_in.toLocaleString('en-GB')}</td><td className="num">{s.tokens_out.toLocaleString('en-GB')}</td><td className="num">{s.latency_ms} ms</td><td className="num">{money(s.cost_usd)}</td></tr>)}</tbody></table></div>}</Section>
        <Section title="Cost by case"><div className="scroll"><table><thead><tr><th>Case</th><th className="num">Calls</th><th className="num">Tokens</th><th className="num">Cost</th></tr></thead><tbody>{d.cases.map((x) => <tr key={x.id}><td><Link to={`/cases/${x.id}/proof`}>{x.ref}, {x.title}</Link></td><td className="num">{x.calls}</td><td className="num">{(x.tokens_in + x.tokens_out).toLocaleString('en-GB')}</td><td className="num">{money(x.cost_usd)}</td></tr>)}</tbody></table></div></Section></>)}</Region>
    </>
  )
}
