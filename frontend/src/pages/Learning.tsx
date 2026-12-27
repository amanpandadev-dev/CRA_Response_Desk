import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { get, post } from '../lib/api'
import { Button, Empty, Region, Section, useAct, useAsk, useCan, useMe, When } from '../ui/kit'

interface Score { cases: number; precision: number; recall: number; wrong_suggestions: number; missed: number }
interface Correction { id: string; case_id: string; ref: string; kind: string; statement: string; reason: string; status: 'proposed' | 'accepted' | 'refused' | 'live' | 'failed_test'; made_by: string; made_by_name: string; reviewed_by_name: string | null; review_reason: string | null; created_at: string; metric_before: Score | null; metric_after: Score | null; against: string[] }
const STATUS = { proposed: 'Waiting for a second person', accepted: 'Accepted, kept as an example', refused: 'Not learned', live: 'In use', failed_test: 'Failed the test, not in use' }
const pct = (n: number) => `${Math.round(n * 1000) / 10}%`

export function Learning() {
  const q = useQuery({ queryKey: ['corrections'], queryFn: () => get<{ rows: Correction[]; baseline: Score }>('/corrections') }), can = useCan(), me = useMe(), act = useAct(), [dialog, ask] = useAsk()
  return (
    <>
      {dialog}
      <div className="head"><div><h1>Learning</h1><p>When someone corrects the Desk, the case is fixed at once. The matcher learns from it only after a second person agrees and a test shows it gets no worse. Nothing learned here reaches another company.</p></div></div>
      <Region q={q} what="corrections">{({ rows, baseline }) => (<>
        <Section title="Matcher test today" note={`${baseline.cases} fictional labelled cases, matched by exact rules plus the built-in ranker.`}><div className="stack">{([['Affected parts found', baseline.recall, `${baseline.missed} missed`], ['Suggestions that are right', baseline.precision, `${baseline.wrong_suggestions} wrong`]] as [string, number, string][]).map(([t, v, off]) => <div key={t} className="score"><span>{t}</span><div className="meter" aria-hidden><i style={{ transform: `scaleX(${v})` }} /></div><span className="m">{pct(v)}<br /><span className="soft">{off}</span></span></div>)}</div></Section>
        <Section title="Corrections">{rows.length === 0 ? <Empty title="No corrections yet">Reject a suggested match on a case, and it appears here.</Empty> : <ul className="list">{rows.map((x) => (
          <li key={x.id}><div className="between"><div><h3>{x.statement}</h3><p className="quote">{x.reason}</p><p className="soft">{x.made_by_name} on <Link to={`/cases/${x.case_id}`}>{x.ref}</Link>, <When at={x.created_at} /></p></div>
            {x.status === 'proposed' && can('learning.decide') && x.made_by !== me.id ? <div className="row"><Button onClick={() => ask({ title: 'Do not learn this', about: x.id, submit: 'Refuse', done: 'Not learned.', fields: [{ name: 'reason', label: 'Why not', type: 'textarea' }], send: (v) => post(`/corrections/${x.id}/review`, { accept: false, reason: v.reason }) })}>Refuse</Button><Button kind="main" busy={act.busy} onClick={() => act.run(() => post(`/corrections/${x.id}/review`, { accept: true, reason: '' }), 'Accepted and tested.')}>Accept and test</Button></div> : <span className={x.status === 'failed_test' ? 'late-text' : 'soft'}>{STATUS[x.status]}</span>}</div>
            {x.against.length > 0 && <p className="late-text">A person confirmed this very part as affected in {x.against.join(', ')}. If you accept, the Desk stops suggesting it there and in new cases.</p>}
            {x.metric_before && x.metric_after && <p>Right suggestions went from {pct(x.metric_before.precision)} to {pct(x.metric_after.precision)}. Parts found went from {pct(x.metric_before.recall)} to {pct(x.metric_after.recall)}.</p>}
            {x.reviewed_by_name && <p className="soft">Reviewed by {x.reviewed_by_name}{x.review_reason && `: ${x.review_reason}`}</p>}</li>))}</ul>}</Section></>)}</Region>
    </>
  )
}
