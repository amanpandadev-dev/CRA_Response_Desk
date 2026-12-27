import { useQuery } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useState } from 'react'
import { Link, NavLink, useParams } from 'react-router-dom'
import { get, post, put } from '../lib/api'
import type { Case, Check, Clock, FieldRow, FieldSpec, Report, Stage } from '../lib/types'
import { clockWords } from '../ui/clock'
import { Button, By, count, Dot, Empty, nowLocal, plain, Region, Section, useAct, useAsk, useCan, useMe, useNow, useSay, When } from '../ui/kit'

const STATUS: Record<string, string> = { draft: 'Draft', pending_approval: 'Waiting for approval', rejected: 'Rejected', approved: 'Approved, not filed yet', filed: 'Filed' }
const status = (r?: Report) => (!r ? 'Not started' : r.stage === 'user_advisory' && r.status === 'approved' ? 'Approved, ready to send' : STATUS[r.status])

export function Reports({ c }: { c: Case }) {
  const { stage } = useParams(), t = useNow()
  const active = (c.stages.find((s) => s.stage === stage)?.stage ?? (c.stages.some((s) => s.stage === c.next.tab) ? (c.next.tab as Stage) : 'early_warning'))
  const latest = (s: Stage) => c.report_list.filter((r) => r.stage === s).at(-1)
  return (
    <>
      <nav className="stages" aria-label="Reports">{c.stages.map((s) => {
        const k = c.clocks.find((x) => x.stage === s.stage)
        return <NavLink key={s.stage} to={`/cases/${c.id}/reports/${s.stage}`} className={s.stage === active ? 'active' : ''}><Dot is={latest(s.stage)?.filing || (s.stage === 'user_advisory' && latest(s.stage)?.status === 'approved') ? 'done' : c.next.tab === s.stage ? 'now' : 'open'} /><strong>{s.label}</strong><span className="soft">{(latest(s.stage)?.revision ?? 1) > 1 && !latest(s.stage)!.filing ? `Update: ${status(latest(s.stage)).toLowerCase()}` : latest(s.stage)?.filing && k?.state === 'met_late' ? 'Filed late' : status(latest(s.stage))}{k && k.state !== 'met' && k.state !== 'met_late' && !latest(s.stage)?.filing && k.state !== 'stopped' && `, ${clockWords(k as Clock, t)}`}</span></NavLink>
      })}</nav>
      {c.differences.filter((d) => d.stage === active).length > 0 && <Differences c={c} stage={active} />}
      <One key={active + (latest(active)?.id ?? '')} c={c} stage={active} r={latest(active)} />
      {c.report_list.filter((r) => r.stage === active && r.id !== latest(active)?.id).reverse().map((r) => <details key={r.id} className="section"><summary>Version {r.revision}, {STATUS[r.status].toLowerCase()}</summary><Fields c={c} r={r} specs={c.stages.find((s) => s.stage === active)!.fields} /></details>)}
    </>
  )
}

function One({ c, stage, r }: { c: Case; stage: Stage; r?: Report }) {
  const me = useMe(), can = useCan(), act = useAct(), [dialog, ask] = useAsk(), drafts = useDrafts(`${me.id}:${r?.id ?? ''}`), unsaved = Object.keys(drafts.all).length > 0
  const info = c.stages.find((s) => s.stage === stage)!, open = c.status !== 'closed'
  const working = c.jobs.some((j) => j.stage === stage && ['queued', 'running'].includes(j.status))
  const start = (use_ai: boolean) => act.run(() => post(`/cases/${c.id}/reports/${stage}`, { use_ai }))
  if (!r) return (
    <Section title={info.label}>
      <Empty title="Not started">{!c.aware ? 'Record when you became aware first.' : !c.confirmed_products ? 'Confirm at least one affected product first.' : !c.kind ? 'Classify the case first.' : 'The rules fill in what the case already knows. Only the wording is drafted.'}
        {open && can('report.submit') && c.aware && c.confirmed_products > 0 && c.kind && c.kind !== 'none' && <span className="row" style={{ justifyContent: 'center', marginTop: 14 }}><Button kind="main" busy={act.busy} disabled={!me.tenant.ai_enabled} onClick={() => start(true)}>Prepare with a draft</Button><Button busy={act.busy} onClick={() => start(false)}>Write it by hand</Button></span>}</Empty>
    </Section>)

  const blockers = r.checks.filter((k) => k.severity === 'blocker'), editable = open && ((['draft', 'rejected'].includes(r.status) && can('report.submit')) || (r.status === 'pending_approval' && me.role === 'approver'))
  const own = r.submitted_by === me.id || r.drafted_by === me.id || c.prepared_by.includes(me.id)
  const lastNo = r.decisions.filter((d) => d.decision === 'rejected').at(-1), same = lastNo?.content_hash === r.content_hash
  const ended = r.decisions.map((d) => d.decision).lastIndexOf('cancelled')
  const cancelled = r.status !== 'filed' && ended > 0 ? r.decisions.slice(0, ended).filter((d) => d.decision === 'approved').at(-1) : undefined, clock = c.clocks.find((k) => k.stage === stage)
  const history = [...r.decisions.map((d) => ({ at: d.decided_at, what: plain(d.decision), by: d.by ? `by ${d.by}` : 'by a rule', why: d.reason })), ...r.sent_again.map((x) => ({ at: x.at, what: 'Sent again without a change', by: `by ${x.by}`, why: x.note }))].sort((a, b) => a.at.localeCompare(b.at))
  const send = () => same ? ask({ title: 'Send it back without a change?', about: r.id, submit: 'Send for approval', done: 'Sent to the approver.', note: `Nothing has changed since ${lastNo!.by} rejected this: “${lastNo!.reason}” The approver will read your reason.`, fields: [{ name: 'note', label: 'Why it should stand as it is', type: 'textarea' }], send: (v) => post(`/reports/${r.id}/submit`, { note: v.note }) })
    : act.run(() => post(`/reports/${r.id}/submit`), 'Sent to the approver.')
  const reject = () => ask({
    title: 'Reject this report', about: r.id, submit: 'Reject', done: 'Rejected. The analyst was told.', fields: [
      { name: 'kind', label: 'What is wrong', type: 'radio', options: [['unclear', 'The wording is unclear. The AI rewrites only the fields you mark.'], ['wrong_fact', 'A fact is wrong or missing. The analyst corrects it, with proof.']] },
      { name: 'reason', label: 'What has to change', type: 'textarea' }, { name: 'fields', label: 'Which text is unclear', type: 'checks', when: (v) => v.kind === 'unclear', options: info.fields.filter((f) => f.by === 'ai').map((f) => [f.key, f.label]) }, { name: 'facts', label: 'Which facts', type: 'checks', optional: true, when: (v) => v.kind === 'wrong_fact', options: info.fields.map((f) => [f.key, f.label]) }],
    send: (v) => post(`/reports/${r.id}/reject`, { kind: v.kind, reason: v.reason, fields: v.kind === 'unclear' ? v.fields : v.facts }) })
  const file = (old?: string) => ask({
    title: old ? `Record the filing of the earlier copy: ${info.label.toLowerCase()}` : `Record the filing: ${info.label.toLowerCase()}`, about: r.id, submit: 'Save receipt', done: 'Filing recorded.', note: old ? 'Only for the copy you had already filed on the ENISA platform. Give the time you really filed it. What changed since is then listed for a decision.' : 'File it on the ENISA platform first, with your own EU Login. Then record the receipt here.',
    fields: [{ name: 'receipt', label: 'Receipt reference' }, { name: 'filed_at', label: 'Filed at', type: 'datetime', initial: nowLocal() }, { name: 'proof', label: 'Proof', type: 'file', accept: '.pdf,.png,.jpg,.jpeg', hint: 'A PDF or screenshot of the receipt.' }],
    send: (v) => { const f = new FormData(); f.set('receipt', v.receipt); f.set('filed_at', v.filed_at); f.set('content_hash', old ?? r.locked_hash!); if (old) f.set('although_cancelled', 'true'); f.set('proof', v.proof); return post(`/reports/${r.id}/file`, f) } })
  return (
    <Drafts.Provider value={drafts}>
      {dialog}
      <Section title={`${info.label}${r.revision > 1 ? `, version ${r.revision}` : ''}`} note={status(r)} side={open && ['draft', 'rejected'].includes(r.status) && can('report.submit') && r.to_write.length > 0 && r.drafts_left > 0 && me.tenant.ai_enabled && <Button busy={working || act.busy} onClick={() => start(true)}>{working ? 'Writing' : `Draft ${count(r.to_write.length, 'field')}`}</Button>}>
        {stage !== 'user_advisory' && <Progress r={r} />}
        {r.status_note && <p className="note" style={{ marginBottom: 10 }}>{r.status_note}</p>}
        <Checks r={r} facts={editable ? `/cases/${c.id}/facts` : ''} specs={info.fields} working={working} />
        <Fields c={c} r={r} specs={info.fields} editable={editable} />
      </Section>
      {['approved', 'filed'].includes(r.status) && <Packet r={r} stage={stage} />}
      {r.filing && <Section title="Filing"><p>Receipt <strong>{r.filing.receipt_ref}</strong>, filed <When at={r.filing.filed_at} /> by {r.filing.filed_by_name}.{clock && r.revision === 1 && <span className={clock.state === 'met_late' ? 'late-text' : 'soft'}> {clock.state === 'met_late' ? 'Filed late. It was due' : 'It was due'} <When at={clock.due_at} />.</span>}</p><p><a href={`/api/files/${r.filing.proof_file_id}`} download>{r.filing.proof_name}</a> <span className="soft hash">SHA-256 {r.filing.proof_sha256}</span></p></Section>}
      {history.length > 0 && <Section title="Decisions"><ul className="list">{history.map((d) => <li key={d.at + d.what}><span><strong>{d.what}</strong> {d.by}, <When at={d.at} /></span>{d.why && <span className="quote">{d.why}</span>}</li>)}</ul></Section>}

      {open && ['draft', 'rejected'].includes(r.status) && can('report.submit') && <div className="actions"><span>{unsaved ? 'Save or cancel your open text first. It is not part of the report yet.' : working ? 'The draft is being written and checked.' : blockers.length ? `${count(blockers.length, 'thing')} to fix before an approver can see it.` : r.checks.length ? `Ready, with ${count(r.checks.length, 'warning')} the approver will see.` : 'Ready for an approver.'}</span><Button kind="main" busy={act.busy} disabled={unsaved || working || blockers.length > 0} onClick={send}>Send for approval</Button></div>}
      {open && r.status === 'pending_approval' && can('report.decide') && (own ? <div className="actions">You worked on this case as an analyst, so another approver has to decide.</div> :
        <div className="actions"><span>{unsaved ? 'Save or cancel your open text first. It is not part of the report yet.' : blockers.length ? 'A check still blocks approval.' : `Your approval locks this exact text${stage === 'user_advisory' ? '' : c.csirt_name ? `, to go to ${c.csirt_name} and ENISA` : ''}.`} <span className="soft hash" title={r.content_hash}>{r.content_hash.slice(0, 12)}</span></span><div className="row"><Button disabled={unsaved} onClick={reject}>Reject</Button><Button kind="main" busy={act.busy} disabled={unsaved || working || blockers.length > 0} onClick={() => act.run(() => post(`/reports/${r.id}/approve`, { content_hash: r.content_hash, csirt_country: c.csirt_country ?? null }), 'Approved and locked.')}>Approve</Button></div></div>)}
      {open && r.status === 'approved' && stage !== 'user_advisory' && <div className="actions"><span>{me.duties.includes('representative') ? (c.csirt_country ? `Goes to ${c.csirt_name} and ENISA, by hand.` : 'An analyst has to confirm the CSIRT first.') : 'The named representative files it on the ENISA platform.'}</span>{can('report.file') && me.duties.includes('representative') && <Button kind="main" disabled={!c.csirt_country} onClick={() => file()}>Record the filing</Button>}</div>}
      {open && cancelled && stage !== 'user_advisory' && can('report.file') && me.duties.includes('representative') && <Section title="Had you already filed the earlier copy?" note={<>The approval of <When at={cancelled.decided_at} /> was cancelled. If you had filed that copy on the platform before, record it as it was.</>} side={<Button disabled={!c.csirt_country} onClick={() => file(cancelled.content_hash!)}>Record that filing</Button>} />}
    </Drafts.Provider>
  )
}

/** Prepare, approve, file: where this report stands. */
function Progress({ r }: { r: Report }) {
  const at = { draft: 0, rejected: 0, pending_approval: 1, approved: 2, filed: 3 }[r.status]
  return <ol className="steps3">{['Prepare', 'Approve', 'File by hand'].map((t, i) => <li key={t} className={i < at ? 'done' : i === at ? 'now' : ''} aria-current={i === at ? 'step' : undefined}><Dot is={i < at ? 'done' : i === at ? 'now' : 'open'} />{t}</li>)}</ol>
}

function Checks({ r, specs, working, facts }: { facts: string; r: Report; specs: FieldSpec[]; working: boolean }) {
  const label = (k: string) => specs.find((s) => s.key === k)?.label ?? k
  const line = (k: Check) => <li key={k.kind + k.field + k.message} ><By who={k.kind === 'ai' ? 'ai' : 'rule'}>{k.kind === 'ai' ? 'AI check' : 'Rule check'}</By><span className={k.severity === 'blocker' ? 'late-text' : ''}>{k.severity === 'blocker' ? '' : `${label(k.field)}: `}{k.message}</span>{facts && k.severity === 'blocker' && (specs.find((s) => s.key === k.field)?.by === 'rule' || k.message.includes('under Facts')) && <Link to={facts}>Add it under Facts</Link>}</li>
  if (['approved', 'filed'].includes(r.status) && !r.checks.length) return null
  return (
    <div style={{ marginBottom: 8 }}>
      {r.checks.length > 0 ? <ul className="list tight">{r.checks.map(line)}</ul> : !working && <p className="soft">The rule checks found nothing.</p>}
      {!working && r.status !== 'filed' && <p className="hint">{r.ai_check_done ? 'The AI check has read this exact text.' : 'The AI check has not read this text. Read it with extra care.'}</p>}
    </div>
  )
}

function Fields({ c, r, specs, editable = false }: { c: Case; r: Report; specs: FieldSpec[]; editable?: boolean }) {
  return <div>{specs.map((s) => <Field key={s.key} s={s} f={r.fields[s.key]} r={r} c={c} editable={editable && s.by === 'ai'} />)}</div>
}

function Field({ s, f, r, editable }: { s: FieldSpec; f?: FieldRow; r: Report; c: Case; editable: boolean }) {
  const act = useAct(), can = useCan(), { all, set } = useContext(Drafts), mine = all[s.key], text = mine?.text ?? null, now = f?.value ?? ''
  const setText = (t: string | null) => set(s.key, t === null ? null : { text: t, base: mine?.base ?? now })
  const moved = !!mine && mine.base !== now
  const since = r.decisions.filter((d) => d.decision !== 'cancelled').at(-1)?.decided_at // a cancellation only follows from the change
  const changed = r.status === 'pending_approval' && !!since && !!f?.previous && f.updated_at >= since && f.previous !== f.value
  const save = () => act.run(async () => { await put(`/reports/${r.id}/fields/${s.key}`, { value: text, base: mine!.base }); setText(null) })
  return (
    <div className={`rf ${f?.origin ?? 'empty'} ${changed ? 'changed' : ''}`}>
      <div className="between"><h3>{s.label}{!s.required && <span className="soft" style={{ fontWeight: 400 }}> (optional)</span>}</h3>
        <div className="row">{f && f.origin !== 'empty' && <By who={f.origin}>{f.origin === 'rule' ? 'From the case facts' : f.origin === 'ai' ? 'AI suggestion' : 'Written by a person'}</By>}{editable && text === null && <Button kind="plain" onClick={() => setText(f?.value ?? '')}>{f?.value ? 'Edit' : 'Write'}</Button>}</div></div>
      {text !== null && !editable ? <div className="stack"><p className="value">{f?.value}</p><p className="late-text">You had not saved this text, and the report can no longer be edited here:</p><p className="quote">{text}</p><div className="row"><Button onClick={() => setText(null)}>Discard my text</Button></div></div> : text !== null ? (
        <div className="stack"><textarea aria-label={s.label} rows={Math.min(12, 3 + Math.floor(text.length / 90))} value={text} onChange={(e) => setText(e.target.value)} autoFocus={text === now} />
          {moved && <div className="stack"><p className="late-text">Somebody changed this text while you were writing. It now says:</p><p className="quote">{now || 'Nothing'}</p><div className="row"><Button onClick={() => setText(null)}>Use theirs</Button><Button onClick={() => set(s.key, { text, base: now })}>Keep mine and go on</Button></div></div>}
          <div className="between"><span className={s.max && text.length > s.max ? 'error' : 'hint'}>{s.help} {s.max && `${text.length} of ${s.max} characters.`}</span><div className="row"><Button onClick={() => setText(null)}>Cancel</Button><Button kind="main" busy={act.busy} disabled={moved} onClick={save}>Save wording</Button></div></div></div>
      ) : f?.value ? <>{changed ? <div className="diff"><p className="minus"><b aria-hidden>-</b><span className="value"><span className="sr">Before: </span>{f.previous}</span></p><p className="plus"><b aria-hidden>+</b><span className="value"><span className="sr">Now: </span>{f.value}</span></p></div> : <p className="value">{f.value}</p>}</> : <p className="soft">{s.by === 'rule' ? 'Empty. Add the fact under Facts.' : 'Not written yet.'}</p>}
      {f?.stale && <div className="row"><span className="late-text">Out of date. {f.stale_reason}</span>{f.origin === 'person' && editable && can('report.edit') && text === null && <Button busy={act.busy} onClick={() => act.run(() => post(`/reports/${r.id}/fields/${s.key}/keep`), 'Wording kept.')}>It still holds</Button>}</div>}
    </div>
  )
}

interface Draft { text: string; base: string }
const Drafts = createContext<{ all: Record<string, Draft>; set: (key: string, d: Draft | null) => void }>({ all: {}, set: () => {} })

/** Text that is typed and not saved. It lives in this browser tab, so a reload or a look at another page does not lose it. */
function useDrafts(id: string) {
  const at = `desk-unsaved:${id}`
  const [all, setAll] = useState<Record<string, Draft>>(() => { try { return JSON.parse(sessionStorage.getItem(at) ?? '{}') } catch { return {} } })
  const some = Object.keys(all).length > 0
  useEffect(() => {
    try { if (some) sessionStorage.setItem(at, JSON.stringify(all)); else sessionStorage.removeItem(at) } catch { /* the warning below still holds */ }
    if (!some) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [all, at, some])
  return { all, set: (key: string, d: Draft | null) => setAll((o) => { const { [key]: _, ...rest } = o; return d ? { ...rest, [key]: d } : rest }) }
}

interface PacketData { fields: { key: string; label: string; value: string }[]; text: string; csirt: string | null; content_hash: string; approved_by: string; note: string }
function Packet({ r, stage }: { r: Report; stage: Stage }) {
  const [open, setOpen] = useState(r.status === 'approved'), say = useSay()
  const q = useQuery({ queryKey: ['packet', r.id, r.locked_hash], queryFn: () => get<PacketData>(`/reports/${r.id}/packet`), enabled: open })
  const copy = (t: string, what: string) => navigator.clipboard.writeText(t).then(() => say(`${what} copied.`), () => say('Copying is blocked by the browser. Select the text instead.', true))
  return (
    <Section title={stage === 'user_advisory' ? 'Text to send' : 'Packet for the ENISA platform'} note={stage === 'user_advisory' ? 'Send it to the affected customers through your own channel.' : 'Copy field by field into the platform. The Desk has no connection to it.'} side={open ? q.data && <Button onClick={() => copy(q.data!.text, 'Everything')}>Copy all</Button> : <Button onClick={() => setOpen(true)}>Show packet</Button>}>
      {open && <Region q={q} what="the packet">{(p) => (<>
        {p.csirt && <p style={{ marginBottom: 8 }}>Coordinating CSIRT: <strong>{p.csirt}</strong></p>}
        {p.fields.map((f) => <div className="copy" key={f.key}><div><h3>{f.label}</h3><p className="quote">{f.value || <span className="soft">Leave empty</span>}</p></div>{f.value && <Button aria-label={`Copy ${f.label}`} onClick={() => copy(f.value, f.label)}>Copy</Button>}</div>)}
        <p className="hint" style={{ marginTop: 12 }}>Approved by {p.approved_by}. {stage !== 'user_advisory' && p.note} <span className="hash">SHA-256 {p.content_hash}</span></p></>)}</Region>}
    </Section>
  )
}

function Differences({ c, stage }: { c: Case; stage: Stage }) {
  const can = useCan(), [dialog, ask] = useAsk(), list = c.differences.filter((d) => d.stage === stage), over = c.reports.final_report === 'filed'
  const decide = (id: string, decision: string) => ask({ title: decision === 'update_now' ? 'Prepare an update' : decision === 'outside' ? 'Record how it was settled' : 'Carry it into the next report', about: id, submit: 'Confirm', done: 'Decision recorded.', note: decision === 'update_now' ? 'A new version is opened. It needs approval and filing like the first. The filed copy stays as it is.' : decision === 'outside' ? 'No report follows the final report. Say what was agreed, and with whom.' : undefined, fields: [{ name: 'reason', label: 'Reason', type: 'textarea', optional: decision !== 'outside' }], send: (v) => post(`/differences/${id}/decide`, { decision, reason: v.reason }) })
  return (
    <Section title="Changed since filing" note="The filed copy stays as it is. A person decides what to do about each change.">
      {dialog}
      <ul className="list">{list.map((d) => <li key={d.id}><div className="between"><span>{d.message}</span>{d.decision ? <span className="soft">{{ update_now: 'Update prepared', next_report: 'In the next report', outside: 'Settled outside the Desk' }[d.decision]}{d.decided_by_name && `, ${d.decided_by_name}`}</span>
        : can('contradiction.decide') && c.status !== 'closed' ? <div className="row">{over ? <Button onClick={() => decide(d.id, 'outside')}>Settled outside the Desk</Button> : <Button onClick={() => decide(d.id, 'next_report')}>Next report</Button>}{stage !== 'final_report' && <Button kind="main" onClick={() => decide(d.id, 'update_now')}>Update now</Button>}</div> : <span className="soft">Not decided</span>}</div>
        {stage === 'final_report' && !d.decision && <p className="late-text">A submitted final report cannot be edited on the platform. Take this to legal, then record here how it was settled.</p>}{d.decision_reason && <p className="soft">{d.decision_reason}</p>}</li>)}</ul>
    </Section>
  )
}
