import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { get, post } from '../lib/api'
import { dayTime } from '../lib/time'
import type { CaseRow } from '../lib/types'
import { clockWords, Lane, Left, nextClock, Reading, TICKS } from '../ui/clock'
import { Button, count, Empty, Region, useAsk, useCan, useMe, useNow } from '../ui/kit'
import { mine, steps, whereNext } from '../ui/path'

const STAGE: Record<string, string> = { early_warning: 'Early warning', notification: '72-hour notification', final_report: 'Final report' }
type Show = 'open' | 'mine' | 'closed'

export function Board() {
  const [params, setParams] = useSearchParams(), me = useMe(), can = useCan(), go = useNavigate()
  const show: Show = params.get('show') === 'mine' ? 'mine' : params.get('show') === 'closed' || params.get('closed') === '1' ? 'closed' : 'open'
  const closed = show === 'closed', my = (c: CaseRow) => mine(c, me.role, me.duties)
  const live = useQuery({ queryKey: ['cases', false], queryFn: () => get<CaseRow[]>('/cases?closed=false'), refetchInterval: 20_000 })
  const old = useQuery({ queryKey: ['cases', true], queryFn: () => get<CaseRow[]>('/cases?closed=true'), enabled: closed })
  const [dialog, ask] = useAsk()
  const open = () => ask({
    title: 'Open a case', submit: 'Open case', note: 'To start from a customer message or a feed entry, open it from Signals instead.',
    fields: [{ name: 'title', label: 'What happened' }, { name: 'cve', label: 'CVE identifier', optional: true, hint: 'With an identifier, the Desk compares it with every parts list at once.' }],
    send: async (v) => { const c = await post<{ id: string }>('/cases', { title: v.title, cve: v.cve.trim().toUpperCase() || null, signals: [] }); go(`/cases/${c.id}`) },
  })
  const waiting = live.data?.filter(my) ?? [], pick = (s: Show) => setParams(s === 'open' ? {} : { show: s })
  const tabs: [Show, string][] = [['open', `All open${live.data ? ` (${live.data.length})` : ''}`], ['mine', `Waiting for me${live.data ? ` (${waiting.length})` : ''}`], ['closed', 'Closed']]
  return (
    <>
      {dialog}
      <div className="head">
        <div><h1>Cases</h1><p>{live.data ? (waiting.length ? `${count(waiting.length, 'case waits', 'cases wait')} for you.` : 'Nothing waits for you.') : 'Sorted by the next legal deadline.'}</p></div>
        {can('case.open') && <Button kind={waiting.length ? 'quiet' : 'main'} onClick={open}><Plus className="i" aria-hidden />Open a case</Button>}
      </div>
      {live.data && live.data.length > 0 && !closed && <Lead c={waiting[0] ?? live.data.find((c) => nextClock(c)) ?? live.data[0]} yours={waiting.length > 0} />}
      <div className="row" style={{ marginBottom: 12 }}><div className="seg" role="group" aria-label="Show">{tabs.map(([k, t]) => <button key={k} type="button" aria-pressed={show === k} onClick={() => pick(k)}>{t}</button>)}</div></div>
      <Region q={closed ? old : live} what="cases" empty={<div className="section"><Empty title="No open cases">{can('case.open') ? <>A case starts from a message or a feed entry. Look under <Link to="/signals">Signals</Link> for new ones.</> : 'Analysts open cases from signals.'}</Empty></div>}>
        {(all) => {
          const rows = show === 'mine' ? all.filter(my) : closed ? all.filter((c) => c.status === 'closed') : all
          if (!rows.length) return <div className="section"><Empty title={closed ? 'No closed cases yet' : 'Nothing waits for you'}>{!closed && 'You will get a notice when something does.'}</Empty></div>
          return <Rows rows={rows} my={my} closed={closed} />
        }}
      </Region>
    </>
  )
}

function Lead({ c, yours }: { c: CaseRow; yours: boolean }) {
  const k = nextClock(c)
  return (
    <section className="lead" aria-label={yours ? 'Do this first' : 'Next deadline'}>
      <div className="what">
        <p className="tag">{yours ? 'Do this first' : c.next.who === 'nobody' ? 'Next deadline' : `Next deadline, waiting for the ${c.next.who}`}</p>
        <div><h2>{c.next.text}</h2><p className="soft">{c.title} ({c.ref})</p></div>
        <Link className={yours ? 'button main' : 'button'} to={whereNext(c, steps(c))}>{yours ? 'Start this step' : 'Open the case'}</Link>
      </div>
      <div className="when deep">{k ? <><div className="stack"><Reading due={k.due_at} /><p className="soft">{STAGE[k.stage]}, due {dayTime(k.due_at)}</p></div><Left k={k} /></> : <div className="stack"><p className="reading m">No clock yet</p><p className="soft">It starts when awareness is recorded.</p></div>}</div>
    </section>
  )
}

function Rows({ rows, my, closed }: { rows: CaseRow[]; my: (c: CaseRow) => boolean; closed: boolean }) {
  const t = useNow()
  return (
    <>
      <div className="board">
        <div className="r legend" aria-hidden><span>Case</span>{closed ? <span>Deadlines</span> : <div className="axis"><div>{TICKS.map((h) => <span key={h} style={{ left: `${(h / 72) * 100}%` }}>{h ? `${h} h` : 'Now'}</span>)}</div><em>Later</em></div>}<span>{closed ? 'Outcome' : 'Next step'}</span></div>
        {rows.map((c) => {
          const k = nextClock(c), late = k && new Date(k.due_at).getTime() < t, yours = my(c)
          return (
            <Link key={c.id} className="r" to={whereNext(c, steps(c))}>
              <div><div className="t">{c.title}</div><div className="soft">{c.ref}{c.products.length > 0 && `, ${c.products.join(', ')}`}{c.assignee && `, ${c.assignee}`}</div></div>
              <div>
                <div className={late ? 'late-text' : ''}>{k ? <>{STAGE[k.stage]}: {clockWords(k, t)}</> : <span className="soft">{c.clocks.length ? c.clocks.map((x) => `${STAGE[x.stage]}: ${clockWords(x, t).toLowerCase()}`).join('. ') : closed ? 'Closed without a clock' : 'No clock yet'}</span>}{k && <span className="soft" style={{ fontWeight: 400 }}>, {dayTime(k.due_at)}</span>}</div>
                {!closed && <Lane c={c} />}
              </div>
              <div><div>{c.next.text}</div>
                <div className={yours ? 'person-text' : 'soft'}>{[yours ? 'Waiting for you' : c.next.who !== 'nobody' && `Waiting for the ${c.next.who}`, c.open_differences > 0 && `${count(c.open_differences, 'change')} since filing`].filter(Boolean).join('. ')}</div></div>
            </Link>
          )
        })}
      </div>
      {!closed && <p className="hint" style={{ marginTop: 10 }}>Each bar is one hour. The filled ones are the time left until the next deadline, and a tall mark is a deadline. Red is overdue.</p>}
    </>
  )
}
