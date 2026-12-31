import { useQuery } from '@tanstack/react-query'
import { ClipboardList, FileInput, Globe, MessageSquare, Plus, RefreshCw, ShieldAlert, Ticket, UserRound } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { get, post } from '../lib/api'
import { ago } from '../lib/time'
import { Button, count, Empty, Region, Section, useAct, useAsk, useCan, When } from '../ui/kit'

interface Signal { id: string; source: string; title: string; body: string; cve: string | null; reporter: string | null; received_at: string; status: 'new' | 'in_case' | 'dismissed'; dismissed_reason: string | null; decided_by_name: string | null; case_id: string | null; case_ref: string | null }
interface Feeds { runs: { source: string; status: string; items: number; detail: string | null; at: string }[]; advisories: number; exploited: number }
const FROM: Record<string, string> = { ticket: 'Support ticket', customer: 'Customer message', threat_intel: 'Threat note', analyst: 'Added by an analyst', kev: 'CISA KEV list', euvd: 'ENISA EUVD', erp: 'Company vulnerability list', company: 'Company vulnerability list' }

const ICON = { ticket: Ticket, customer: MessageSquare, threat_intel: ShieldAlert, analyst: UserRound, erp: ClipboardList, company: ClipboardList }

export function Signals() {
  const q = useQuery({ queryKey: ['signals'], queryFn: () => get<Signal[]>('/signals'), refetchInterval: 30_000 })
  const feeds = useQuery({ queryKey: ['feeds'], queryFn: () => get<Feeds>('/feeds') })
  const [picked, pick] = useState<string[]>([])
  const act = useAct(), can = useCan(), go = useNavigate(), [dialog, ask] = useAsk()
  const add = () => ask({
    title: 'Add a signal', submit: 'Add signal', done: 'Signal added.',
    fields: [{ name: 'source', label: 'Where it comes from', type: 'select', options: [['ticket', 'Support ticket'], ['customer', 'Customer message'], ['threat_intel', 'Threat note'], ['analyst', 'My own observation']] }, { name: 'title', label: 'Title' }, { name: 'body', label: 'Full text', type: 'textarea', hint: 'Paste it as it is. Exact words can be quoted as evidence later.' },
      { name: 'cve', label: 'CVE identifier', optional: true }, { name: 'reporter', label: 'Reported by', optional: true }],
    send: (v) => post('/signals', { ...v, cve: v.cve.trim().toUpperCase() || null, reporter: v.reporter || null }),
  })
  return (
    <>
      {dialog}
      <div className="head">
        <div><h1>Signals</h1><p>Customer messages, tickets, your own vulnerability list and entries from public feeds that name a part you ship. {can('case.open') ? 'Pick the ones that belong together and open one case.' : 'An analyst decides which of them become a case.'}</p></div>
        {can('case.open') && <div className="row"><Button onClick={add}><Plus className="i" aria-hidden />Add a signal</Button><Button busy={act.busy} onClick={() => act.run(async () => { const r = await post<{ new: number }>('/feeds/scan'); return r }, 'Feeds compared with your parts lists.')}>{!act.busy && <RefreshCw className="i" aria-hidden />}Compare feeds with my products</Button></div>}
      </div>
      <Region q={q} what="signals" empty={<Empty title="No signals yet">Messages and matching feed entries will appear here.</Empty>}>
        {(rows) => {
          const fresh = rows.filter((s) => s.status === 'new'), old = rows.filter((s) => s.status !== 'new'), chosen = fresh.filter((s) => picked.includes(s.id))
          const open = () => ask({
            title: chosen.length > 1 ? `Open one case from ${chosen.length} signals` : 'Open a case', submit: 'Open case',
            fields: [{ name: 'title', label: 'Case title', initial: chosen[0].title }, { name: 'cve', label: 'CVE identifier', optional: true, initial: chosen.find((s) => s.cve)?.cve ?? '' }],
            send: async (v) => { const c = await post<{ id: string }>('/cases', { title: v.title, cve: v.cve.trim().toUpperCase() || null, signals: chosen.map((s) => s.id) }); pick([]); go(`/cases/${c.id}/evidence`) },
          })
          return (
            <>
              <Section title={fresh.length ? `${count(fresh.length, 'new signal')}` : 'Nothing new'} note={can('case.open') && fresh.length > 0 ? 'Tick the ones that describe the same problem.' : undefined}>
                <ul className="list">{fresh.map((s) => <Row key={s.id} s={s} picked={picked.includes(s.id)} toggle={can('case.open') ? () => pick((p) => (p.includes(s.id) ? p.filter((x) => x !== s.id) : [...p, s.id])) : undefined}
                  dismiss={can('case.open') ? () => ask({ title: 'Dismiss this signal', about: s.id, submit: 'Dismiss', done: 'Signal dismissed.', fields: [{ name: 'reason', label: 'Why it needs no case', type: 'textarea' }], send: (v) => post(`/signals/${s.id}/dismiss`, v) }) : undefined} />)}</ul>
              </Section>
              {chosen.length > 0 && <div className="actions" style={{ marginBottom: 16 }} role="status"><span>{count(chosen.length, 'signal')} picked</span><div className="row"><Button onClick={() => pick([])}>Clear</Button><Button kind="main" onClick={open}><FileInput className="i" aria-hidden />Open one case</Button></div></div>}
              {old.length > 0 && <Section title="Already handled"><ul className="list">{old.map((s) => <Row key={s.id} s={s} />)}</ul></Section>}
            </>
          )
        }}
      </Region>
      <Section title="Public feeds" note="If a feed is down, the Desk works on with its saved copy.">
        <Region q={feeds} what="feeds">{(f) => (
          <div className="scroll"><table><thead><tr><th>Source</th><th>Last run</th><th>Result</th><th className="num">Entries</th></tr></thead><tbody>
            {f.runs.map((r) => <tr key={r.source}><td>{r.source}</td><td><When at={r.at} /></td><td className={r.status === 'ok' ? '' : 'late-text'}>{r.status === 'ok' ? 'Read' : r.detail}</td><td className="num">{r.items.toLocaleString('en-GB')}</td></tr>)}
          </tbody></table></div>)}
        </Region>
      </Section>
    </>
  )
}

function Row({ s, picked, toggle, dismiss }: { s: Signal; picked?: boolean; toggle?: () => void; dismiss?: () => void }) {
  const Icon = ICON[s.source as keyof typeof ICON] ?? Globe, id = `sig-${s.id}`
  return (
    <li><div className={toggle ? 'sig' : 'sig flat'}>
      {toggle && <input type="checkbox" id={id} checked={picked} onChange={toggle} />}
      <Icon className="i" aria-hidden />
      <div className="stack" style={{ gap: 4 }}><h3>{toggle ? <label htmlFor={id}>{s.title}</label> : s.title}</h3><p className="soft">{FROM[s.source] ?? 'Feed'}{s.cve && `, ${s.cve}`}{s.reporter && !['kev', 'euvd', 'erp', 'company'].includes(s.source) && `, from ${s.reporter}`}, {ago(s.received_at)}</p>
        {s.body.length > 240 ? <Fold text={s.body} /> : <p className="quote">{s.body}</p>}
        {s.status !== 'new' && <p className="soft">{s.case_id ? <>In case <Link to={`/cases/${s.case_id}/evidence`}>{s.case_ref}</Link></> : `Dismissed by ${s.decided_by_name}${s.dismissed_reason ? `: ${s.dismissed_reason}` : ''}`}</p>}</div>
      {dismiss && <Button kind="plain" onClick={dismiss}>Dismiss</Button>}
    </div></li>
  )
}

function Fold({ text }: { text: string }) {
  const [open, setOpen] = useState(false)
  return <><p className="quote">{open ? text : `${text.slice(0, 200).trimEnd()}…`}</p><div><Button kind="plain" style={{ marginLeft: -8 }} aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Show less' : 'Read all'}</Button></div></>
}
