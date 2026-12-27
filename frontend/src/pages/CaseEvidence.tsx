import { Plus } from 'lucide-react'
import type { ReactNode } from 'react'
import { post } from '../lib/api'
import type { Case, Finding, Match } from '../lib/types'
import { Button, By, count, Empty, nowLocal, plain, Section, useAct, useAsk, useCan, useMe, When } from '../ui/kit'

const SAYS: Record<string, string> = { exploited: 'Likely exploited in the product', affected: 'Affected, no sign of an attack', severe_incident: 'Likely a severe incident', none: 'Not affected', unclear: 'Not clear' }
const LOOKUPS: Record<string, string> = { search_case_texts: 'Searched the case texts', read_parts_list: 'Read a parts list', look_up_vulnerability: 'Looked up the vulnerability', count_affected_units: 'Counted installed units', read_past_matches: 'Read earlier match decisions' }

export function Evidence({ c }: { c: Case }) {
  const can = useCan(), act = useAct(), me = useMe(), [dialog, ask] = useAsk()
  const base = `/cases/${c.id}`, edit = can('case.edit') && c.status !== 'closed'
  const running = c.jobs.some((j) => j.step === 'investigate' && ['queued', 'running'].includes(j.status)), failed = c.jobs.find((j) => j.step === 'investigate')
  const decide = (m: Match, accept: boolean) => accept && m.status === 'suggested' && m.method === 'rule'
    ? act.run(() => post(`/matches/${m.id}/decide`, { accept, reason: '' }), 'Match confirmed.')
    : ask({ title: `${accept ? 'Confirm' : 'Reject'} ${m.component_name.split(':').pop()} in ${m.code} ${m.product_version}`, submit: accept ? 'Confirm match' : 'Reject match', done: accept ? 'Match confirmed.' : 'Match rejected.', note: m.method === 'ai' ? 'Your reason can teach the matcher, after a second person agrees.' : undefined, fields: [...(!accept && m.method === 'ai' ? [{ name: 'why', label: 'What is wrong', type: 'radio' as const, options: [['other_part', 'It is a different part, in every version.'], ['this_version', 'It is the same part, but this version is not affected.']] as [string, string][], hint: 'Only the first can teach the matcher about other versions.' }] : []), { name: 'reason', label: 'Why', type: 'textarea', optional: accept && m.status === 'suggested' }], send: (v) => post(`/matches/${m.id}/decide`, { accept, reason: v.reason, why: v.why || null }) })
  const byHand = (id = '') => ask({
    title: 'Add an affected version by hand', submit: 'Add as confirmed', done: 'Affected version added.', note: 'For versions without a parts list, or parts the list does not show.',
    fields: [id ? { name: 'product_version_id', label: 'Version', type: 'select', initial: id, options: c.no_parts_list.map((v) => [v.id, `${v.code} ${v.version}`]) } : { name: 'product_version_id', label: 'Version without a parts list', type: 'select', options: c.no_parts_list.map((v) => [v.id, `${v.code} ${v.version}`]) }, { name: 'component', label: 'Affected part' }, { name: 'reason', label: 'How you know', type: 'textarea' }],
    send: (v) => post(`${base}/matches`, v),
  })
  const source = () => ask({
    title: 'Add a source', submit: 'Add source', done: 'Source added.', fields: [{ name: 'kind', label: 'Kind', type: 'select', options: ['ticket', 'customer_report', 'engineering', 'threat_note', 'vendor_bulletin', 'note'].map((k) => [k, plain(k)]) }, { name: 'title', label: 'Title' }, { name: 'body', label: 'Full text', type: 'textarea' }, { name: 'origin', label: 'Who it comes from', optional: true }, { name: 'occurred_at', label: 'When', type: 'datetime', initial: nowLocal() }],
    send: (v) => post(`${base}/documents`, v),
  })
  const quotes = c.findings.flatMap((f) => (f.stale ? [] : f.claims))
  return (
    <>
      {dialog}
      <Section title="Affected products" mark={c.confirmed_products ? 'done' : 'now'} note="Exact rules go first. What they leave open is ranked as a suggestion. A person decides every match." side={edit && <><Button busy={act.busy} onClick={() => act.run(() => post(`${base}/match`), 'Compared with every parts list.')}>Compare again</Button>{c.no_parts_list.length > 0 && <Button onClick={() => byHand()}>Add by hand</Button>}</>}>
        {c.matches.length > 0 && !c.confirmed_products && !c.open_matches && <p className="late-text" style={{ marginBottom: 12 }}>You ruled out every match, so no product is left. Close the case, or add an affected version by hand.</p>}
        {c.matches.length === 0 && c.jobs.some((j) => j.step === 'match' && ['queued', 'running'].includes(j.status)) ? <p className="soft" role="status">Still comparing part names.</p> : c.matches.length === 0 ? <Empty title="No match">{c.cve ? 'No parts list contains an affected version.' : 'This case has no CVE, so there is nothing to compare. Add the affected version by hand.'}</Empty> : (
          <ul className="list">{[...c.matches].sort((a, b) => +(a.status !== 'suggested') - +(b.status !== 'suggested')).map((m) => (
            <li key={m.id}><div className="match">
              <div className="is"><div className="join"><h3>{m.code} {m.product_version}</h3><span className="soft">{m.product_name}</span></div><code>{m.component_name}{m.component_version && ` ${m.component_version}`}</code>
                <p><By who={m.method} /> {m.method === 'ai' && m.score !== null && <span className="soft">{Math.round(m.score * 100)}% alike. </span>}{(m.method !== 'person' || m.reason !== m.decision_reason) && m.reason}</p>
                {m.status !== 'suggested' && <p><By who="person">{m.status === 'confirmed' ? 'Confirmed' : 'Rejected'}</By> <span className="soft">{m.decided_by_name}{m.decision_reason && `: ${m.decision_reason}`}</span></p>}</div>
              {m.status === 'suggested' ? (edit ? <div className="row"><Button onClick={() => decide(m, false)}>Reject</Button><Button kind={m.method === 'rule' ? 'main' : 'quiet'} busy={act.busy} onClick={() => decide(m, true)}>Confirm</Button></div> : <span className="soft">Not decided</span>)
                : edit && <Button kind="plain" onClick={() => decide(m, m.status !== 'confirmed')}>{m.status === 'confirmed' ? 'Reject after all' : 'Confirm after all'}</Button>}
            </div></li>))}</ul>)}
        {c.left_out.length > 0 && <div style={{ marginTop: 12 }}><p><strong>Left out because of an earlier correction.</strong> <span className="soft">A correction can be wrong, so check these yourself.</span></p><ul className="list tight">{c.left_out.map((x) => <li key={x.product_version_id + x.component}><div className="between"><span>{x.code} {x.product_version}: <code>{x.component}{x.component_version && ` ${x.component_version}`}</code> <span className="soft">resembles {x.package}</span></span>{edit && <Button kind="plain" onClick={() => ask({ title: `Add ${x.code} ${x.product_version} as affected`, submit: 'Add as confirmed', done: 'Affected version added.', fields: [{ name: 'reason', label: 'How you know', type: 'textarea' }], send: (v) => post(`${base}/matches`, { product_version_id: x.product_version_id, component: x.component, reason: v.reason }) })}>It is affected</Button>}</div></li>)}</ul></div>}
        {c.no_parts_list.length > 0 && c.cve && <p className="hint" style={{ marginTop: 12 }}><strong>Not checked, because there is no parts list:</strong> {c.no_parts_list.map((v) => `${v.code} ${v.version}`).join(', ')}. {edit && 'If you know a version is affected, add it by hand.'}</p>}
      </Section>

      <Section title="Investigation" note={`Looks for signs of an attack in the sources below, with five read-only lookups. ${c.runs_left ? `${count(c.runs_left, 'run')} left on this case.` : 'No runs left on this case.'}`}
        side={can('ai.request') && c.status !== 'closed' && <Button busy={running || act.busy} disabled={!c.runs_left || !me.tenant.ai_enabled} onClick={() => act.run(() => post(`${base}/investigate`))}>{running ? 'Investigating' : c.findings.length ? 'Investigate again' : 'Investigate'}</Button>}>
        {['failed', 'stale'].includes(failed?.status ?? '') && <p className="error">{failed!.message}</p>}
        {c.findings.length === 0 ? <p className="soft">{me.tenant.ai_enabled ? 'Not run yet.' : 'AI is switched off. Read the sources and classify the case by hand.'}</p> : c.findings.map((f, i) => <FindingBox key={f.id} f={f} c={c} edit={edit} ask={ask} old={i > 0} />)}
      </Section>

      <Section title="Sources" note="The original words. Highlighted passages are quoted in the investigation." side={edit && <Button onClick={source}><Plus className="i" aria-hidden />Add a source</Button>}>
        {c.documents.length === 0 ? <Empty title="No sources yet" /> : <ul className="list">{c.documents.map((d) => (
          <li key={d.id} id={`doc-${d.id}`}><h3>{d.title}</h3><p className="soft">{plain(d.kind)} from {d.origin}, <When at={d.occurred_at} /></p><p className="quote"><Marked text={d.body} quotes={quotes.filter((q) => q.document_id === d.id).map((q) => q.quote)} /></p></li>))}</ul>}
      </Section>
    </>
  )
}

/** Marks exact quotes. Text is always rendered as text, never as markup. */
export function Marked({ text, quotes }: { text: string; quotes: string[] }): ReactNode {
  const spans = quotes.map((q) => [text.indexOf(q), q.length]).filter(([i]) => i >= 0).sort((a, b) => a[0] - b[0])
  const out: ReactNode[] = []
  let at = 0
  for (const [i, n] of spans) {
    if (i < at) continue
    out.push(text.slice(at, i), <mark key={i}>{text.slice(i, i + n)}</mark>)
    at = i + n
  }
  return <>{out}{text.slice(at)}</>
}

function FindingBox({ f, c, edit, ask, old }: { f: Finding; c: Case; edit: boolean; ask: ReturnType<typeof useAsk>[1]; old: boolean }) {
  const act = useAct(), title = (id: string) => c.documents.find((d) => d.id === id)?.title ?? 'a source'
  const body = (
    <div className="ai-box stack">
      <div className="between"><div><By who={f.status === 'proposed' ? 'ai' : 'person'}>{f.status === 'proposed' ? 'AI suggestion' : f.status === 'accepted' ? `Accepted by ${f.decided_by_name}` : `Changed by ${f.decided_by_name}`}</By> <strong>{SAYS[f.conclusion]}</strong></div><span className="soft">Run {f.run_no}</span></div>
      <p>{f.summary}</p>
      {f.stale && <p className="late-text">The case changed after this run.</p>}
      {f.decision_reason && <p className="quote">{f.decision_reason}</p>}
      {f.claims.map((x) => <blockquote key={x.quote + x.document_id}><p>{x.quote}</p><p className="soft">Speaks {x.direction} an attack. <a href={`#doc-${x.document_id}`}>{title(x.document_id)}</a></p></blockquote>)}
      {f.questions.length > 0 && <div><h3>Still open</h3><ul style={{ paddingLeft: 18 }}>{f.questions.map((q) => <li key={q}>{q}</li>)}</ul></div>}
      <details><summary>What it looked at</summary><ol style={{ paddingLeft: 20 }}>{f.trace.map((t, i) => <li key={i}>{LOOKUPS[t.lookup] ?? t.lookup}{Object.values(t.arguments).filter(Boolean).length > 0 && `: ${Object.values(t.arguments).filter(Boolean).join(', ')}`} <span className="soft">({count(t.results, 'result')})</span></li>)}</ol></details>
      {edit && !old && f.status === 'proposed' && !f.stale && f.complete && <div className="row"><Button kind="main" busy={act.busy} onClick={() => act.run(() => post(`/findings/${f.id}/decide`, { accept: true }), 'Finding accepted.')}>Accept finding</Button>
        <Button onClick={() => ask({ title: 'Change the finding', about: f.id, submit: 'Save my conclusion', done: 'Finding changed.', fields: [{ name: 'conclusion', label: 'Your conclusion', type: 'radio', options: Object.entries(SAYS).filter(([k]) => k !== f.conclusion) }, { name: 'reason', label: 'Why', type: 'textarea' }], send: (v) => post(`/findings/${f.id}/decide`, { accept: false, ...v }) })}>Change</Button></div>}
    </div>
  )
  return old ? <details style={{ marginTop: 12 }}><summary>Run {f.run_no}: {SAYS[f.conclusion]}</summary>{body}</details> : body
}
