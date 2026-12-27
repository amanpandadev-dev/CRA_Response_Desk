import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { get, post } from '../lib/api'
import type { Case, Kind } from '../lib/types'
import { clockWords } from '../ui/clock'
import { nowStep } from '../ui/path'
import { Button, By, count, Empty, plain, Region, Section, useAct, useAsk, useCan, useMe, useNow, When } from '../ui/kit'

export function Overview({ c }: { c: Case }) {
  const me = useMe(), can = useCan(), act = useAct(), t = useNow(), [dialog, ask] = useAsk()
  const base = `/cases/${c.id}`, edit = can('case.edit') && c.status !== 'closed'
  const kinds = Object.entries(me.library.kinds) as [Kind, string][], countries = Object.entries(me.library.countries)
  const step = nowStep(c), mark = (k: string, done: boolean) => (step === k ? 'now' : done ? 'done' : 'open') as 'now' | 'done' | 'open'
  const pending = c.awareness.find((a) => a.status === 'pending'), current = c.awareness.find((a) => a.status === 'confirmed') ?? pending

  const classify = () => ask({
    title: 'Classify this case', submit: 'Confirm classification', done: 'Classification confirmed.', note: c.suggestion.reasons.join(' '),
    fields: [{ name: 'kind', label: 'This is', type: 'radio', options: kinds, initial: c.kind ?? c.suggestion.kind ?? '' }, { name: 'scope', label: 'Is the product under the CRA?', type: 'radio', options: [['yes', 'Yes, in scope'], ['no', 'No, outside its scope']], initial: (c.in_scope ?? c.suggestion.in_scope) === false ? 'no' : 'yes', hint: c.suggestion.scope_reason },
      { name: 'reason', label: 'Why', type: 'textarea', optional: true, hint: 'Needed when you depart from the suggestion or change an earlier decision.' }],
    send: (v) => post(`${base}/classify`, { kind: v.kind, in_scope: v.scope === 'yes', reason: v.reason }),
  })
  const aware = () => ask({
    title: c.aware ? 'Change the awareness time' : 'Record when you became aware', submit: c.aware ? 'Propose the change' : 'Start the clocks', done: c.aware ? 'Sent to the approver.' : 'The clocks are running.',
    note: c.aware ? 'An approver has to confirm it. Until then the earlier of the two times counts, so no deadline is lost.' : 'The moment you were reasonably certain that a flaw in your product is exploited, or that a severe incident happened. All deadlines count from here. This is your decision; the Desk never suggests a time.',
    fields: [{ name: 'aware_at', label: 'Became aware', type: 'datetime' }, { name: 'evidence', label: 'What made you certain', type: 'textarea', hint: 'Name the source, for example a ticket or a log.' }],
    send: (v) => post(`${base}/awareness`, v),
  })
  const csirt = () => ask({
    title: 'Confirm the coordinating CSIRT', submit: 'Confirm', done: 'CSIRT confirmed.', note: c.csirt_hint?.why ?? 'The Desk has too little to suggest one.',
    fields: [{ name: 'country', label: 'Member State', type: 'select', options: countries.map(([k, n]) => [k, `${n}, ${me.library.csirts[k]}`]), initial: c.csirt_country ?? c.csirt_hint?.country ?? '' }, { name: 'reason', label: 'Why', type: 'textarea', optional: true, hint: 'Needed when you choose another Member State than the one suggested.' }],
    send: (v) => post(`${base}/csirt`, v),
  })
  const decide = (accept: boolean) => ask({ title: accept ? 'Confirm the new awareness time' : 'Refuse the new awareness time', about: pending?.id, submit: accept ? 'Confirm' : 'Refuse', done: 'Decided.', fields: [{ name: 'reason', label: 'Reason', type: 'textarea', optional: accept }], send: (v) => post(`/awareness/${pending!.id}/decide`, { accept, reason: v.reason }) })

  return (
    <div className="two">
      {dialog}
      <div>
        <Section title="Classification" id="classification" mark={mark('classification', !!c.kind)} aimed={step === 'classification'} side={edit && c.confirmed_products + (c.kind ? 1 : 0) > 0 && <Button kind={step === 'classification' ? 'main' : 'quiet'} onClick={classify}>{c.kind ? 'Change' : 'Classify'}</Button>}>
          {c.kind ? <div className="stack"><p><strong>{me.library.kinds[c.kind]}</strong>, {c.in_scope ? 'in scope of the CRA' : 'outside the scope of the CRA'}</p>{c.kind_reason && <p className="quote">{c.kind_reason}</p>}<p className="soft">{c.scope_reason}</p></div>
            : <div className="stack"><p><By who="rule">Rule suggestion</By> <strong>{c.suggestion.kind ? me.library.kinds[c.suggestion.kind] : 'None yet'}</strong></p>{c.suggestion.reasons.map((r) => <p key={r}>{r}</p>)}{edit && !c.confirmed_products && <p className="soft">Confirm an affected product under <Link to={`${base}/evidence`}>Evidence</Link> first.</p>}</div>}
        </Section>
        <Section title="Awareness" id="awareness" mark={mark('awareness', c.aware && !c.awareness_pending)} aimed={step === 'awareness'} side={edit && <Button kind={step === 'awareness' && !c.aware ? 'main' : 'quiet'} onClick={aware}>{c.aware ? 'Change' : 'Record awareness'}</Button>}>
          {current ? <div className="stack"><p><strong><When at={current.aware_at} /></strong></p><p className="quote">{current.evidence}</p><p className="soft">Recorded by {current.set_by_name}{current.decided_by_name && `, confirmed by ${current.decided_by_name}`}</p></div>
            : <p className="note">Not recorded. No legal clock runs until a person records it.</p>}
          {pending && pending !== current && <div className="stack divide"><p><strong>Proposed: <When at={pending.aware_at} /></strong></p><p className="quote">{pending.evidence}</p><p className="soft">By {pending.set_by_name}. The earlier time counts until an approver decides.</p>
            {can('awareness.confirm') && <div className="row"><Button onClick={() => decide(false)}>Refuse</Button><Button kind="main" onClick={() => decide(true)}>Confirm</Button></div>}</div>}
        </Section>
        <Section title="Coordinating CSIRT" id="csirt" mark={mark('csirt', !!c.csirt_country)} aimed={step === 'csirt'} side={edit && <Button kind={step === 'csirt' ? 'main' : 'quiet'} onClick={csirt}>{c.csirt_country ? 'Change' : 'Confirm'}</Button>}>
          {c.csirt_country ? <div className="stack"><p><strong>{c.csirt_name}, {me.library.countries[c.csirt_country]}</strong></p><p className="soft">{c.csirt_reason}</p></div>
            : <div className="stack">{c.csirt_hint && <p><By who="rule">Rule suggestion</By> <strong>{me.library.csirts[c.csirt_hint.country]}, {me.library.countries[c.csirt_hint.country]}</strong></p>}<p>{c.csirt_hint?.why ?? 'No suggestion yet.'}</p></div>}
          <p className="hint" style={{ marginTop: 10 }}>{me.library.csirt_note}</p>
        </Section>
      </div>
      <div>
        {c.clocks.length > 0 && <Section title="Deadlines"><ul className="list tight">{c.clocks.map((k) => { const late = k.state === 'met_late' || k.state === 'overdue'; return <li key={k.stage}><div className="between"><strong>{c.stages.find((s) => s.stage === k.stage)?.label}</strong><span className={late ? 'late-text' : 'soft'}>{clockWords(k, t)}</span></div><span className="soft">Due <When at={k.due_at} />{k.met_at && <>, filed <When at={k.met_at} /></>}</span></li> })}</ul></Section>}
        <Section title="Where the product is in use" note={c.usage.length ? undefined : 'Shown once an affected product is confirmed.'}>
          {c.usage.length > 0 && <Usage c={c} names={me.library.countries} />}
          {c.confirmed_products > 0 && can('customer.read') && <Customers c={c} />}
        </Section>
        <Section title="Tickets for the fix" note="An approver releases each ticket before it leaves the Desk." side={can('ticket.request') && c.status !== 'closed' && <Button onClick={() => ask({
          title: 'Ask engineering for a fix', submit: 'Send for approval', done: 'Waiting for the approver.', fields: [{ name: 'integration', label: 'Tool', type: 'select', options: [['servicenow', 'ServiceNow (simulated)'], ['github', 'GitHub Issues']] }, { name: 'title', label: 'Title', initial: c.title }, { name: 'body', label: 'Text', type: 'textarea', hint: 'Leave out customer names. This text goes to another system.' }], send: (v) => post(`${base}/tickets`, v) })}>New ticket</Button>}>
          {c.tickets.length === 0 ? <p className="soft">None yet.</p> : <ul className="list">{c.tickets.map((t) => (
            <li key={t.id}><div className="between"><strong>{t.title}</strong><span className={t.status === 'failed' ? 'late-text' : 'soft'}>{t.status === 'sent' ? `Sent as ${t.external_ref}` : plain(t.status)}</span></div>{t.error && <p className="error">{t.error}</p>}
              {t.external_url && /^https:\/\//.test(t.external_url) && <a href={t.external_url} target="_blank" rel="noreferrer">Open in GitHub</a>}
              {can('ticket.decide') && ['pending_approval', 'failed'].includes(t.status) && <><p className="quote">{t.body}</p><div className="row"><Button busy={act.busy} onClick={() => act.run(() => post(`/tickets/${t.id}/decide`, { accept: false }), 'Ticket refused.')}>Refuse</Button><Button kind="main" busy={act.busy} onClick={() => act.run(() => post(`/tickets/${t.id}/decide`, { accept: true }), 'Ticket released.')}>{t.status === 'failed' ? 'Try again' : 'Approve and send'}</Button></div></>}</li>))}</ul>}
        </Section>
        {c.links.length > 0 && <Section title="Related cases"><ul className="list">{c.links.map((l) => <li key={l.id}><Link to={`/cases/${l.id}`}>{l.ref}, {l.title}</Link><span className="soft">{l.reason}</span></li>)}</ul></Section>}
      </div>
    </div>
  )
}

function Usage({ c, names }: { c: Case; names: Record<string, string> }) {
  const unknown = c.usage.filter((u) => u.version === 'unknown').reduce((n, u) => n + u.units, 0)
  return (
    <><div className="scroll"><table><thead><tr><th>Country</th><th>Product</th><th className="num">Units</th></tr></thead><tbody>
      {c.usage.map((u) => <tr key={`${u.code}${u.country}${u.version}${u.confidence}`}><td>{names[u.country] ?? u.country}{!names[u.country] && <span className="soft"> (not in the EU)</span>}</td><td>{u.code} {u.version === 'unknown' ? <span className="soft">version unknown</span> : u.version}</td><td className="num">{u.units.toLocaleString('en-GB')}</td></tr>)}
    </tbody></table></div>{unknown > 0 && <p className="hint">{count(unknown, 'unit')} may be affected. Their version is not recorded.</p>}</>
  )
}

function Customers({ c }: { c: Case }) {
  const q = useQuery({ queryKey: ['customers', c.id], queryFn: () => get<{ customer_name: string; customer_contact: string | null; country: string; product: string; version: string; units: number }[]>(`/cases/${c.id}/customers`), enabled: false })
  if (!q.data && !q.isFetching && !q.error) return <div className="mt"><Button onClick={() => q.refetch()}>Show affected customers</Button><p className="hint" style={{ marginTop: 8 }}>Names are never sent to the AI. Opening the list is recorded.</p></div>
  return <div style={{ marginTop: 12 }}><Region q={{ ...q, isPending: q.isFetching }} what="customers" empty={<Empty title="No customers on record" />}>{(rows) => (
    <div className="scroll"><table><thead><tr><th>Customer</th><th>Contact</th><th>Product</th></tr></thead><tbody>{rows.map((r) => <tr key={r.customer_name + r.product + r.version + r.country}><td>{r.customer_name}</td><td>{r.customer_contact}</td><td>{r.product} {r.version}</td></tr>)}</tbody></table></div>)}</Region></div>
}
