import { dayTime, left, now as serverNow, span } from '../lib/time'
import type { CaseRow, Clock, Stage } from '../lib/types'
import { useNow } from './kit'

const NAMES: Record<string, string> = { early_warning: 'Early warning', notification: 'Notification', final_report: 'Final report' }
const BARS: Record<string, number> = { early_warning: 24, notification: 48, final_report: 30 }
const ORDER: Stage[] = ['early_warning', 'notification', 'final_report']

/** What a deadline means right now, in words. */
export function clockWords(k: Clock, at = serverNow()): string {
  if (k.state === 'met') return 'Filed in time'
  if (k.state === 'met_late') return 'Filed late'
  if (k.state === 'stopped') return 'Stopped'
  return left(k.due_at, at)
}

export function nextClock(c: Pick<CaseRow, 'clocks'>): Clock | undefined {
  return c.clocks.find((k) => k.state === 'running' || k.state === 'overdue')
}

const WIDTHS = [.62, .38, .74, .3, .5, .82, .4, .62]
export const bars = (from: number, to: number) => Array.from({ length: Math.max(0, to - from) }, (_, i) => `M${from + i} 0h${WIDTHS[(from + i) % WIDTHS.length]}v1h-${WIDTHS[(from + i) % WIDTHS.length]}z`).join('')
/** Time as a barcode: `n` equal slices, the first `on` of them inked. The words beside it say the same. */
export function Bars({ n, on, late = false }: { n: number; on: number; late?: boolean }) {
  const cut = Math.max(0, Math.min(n, Math.ceil(on)))
  return <svg className={late ? 'bars late' : 'bars'} viewBox={`0 0 ${n} 1`} preserveAspectRatio="none" aria-hidden><path className="on" d={bars(0, cut)} /><path className="rest" d={bars(cut, n)} /></svg>
}

/** What is left of one deadline's own time, one bar an hour up to 72. */
export function Left({ k }: { k: Clock }) {
  const t = useNow(), start = new Date(k.starts_at).getTime(), due = new Date(k.due_at).getTime(), n = Math.min(72, Math.max(12, Math.round((due - start) / 3_600_000)))
  return t > due ? <Bars n={n} on={n} late /> : <Bars n={n} on={((due - t) / (due - start)) * n} />
}

/** The rail: from awareness to 24 and 72 hours, true to scale, then the final report, which has its own start. */
export function Rail({ c, big = false }: { c: Pick<CaseRow, 'clocks' | 'aware_at' | 'status'>; big?: boolean }) {
  const t = useNow()
  if (!c.aware_at) return <p className="rail-none">{c.status === 'closed' ? 'Closed without a clock' : 'No clock yet. It starts when you record awareness.'}</p>
  const by = Object.fromEntries(c.clocks.map((k) => [k.stage, k])) as Partial<Record<Stage, Clock>>
  const aware = new Date(c.aware_at).getTime(), first = by.early_warning ? new Date(by.early_warning.due_at).getTime() : aware
  const legs = ORDER.map((s) => {
    const k = by[s], start = s === 'final_report' && k ? new Date(k.starts_at).getTime() : s === 'notification' ? first : aware
    const due = k ? new Date(k.due_at).getTime() : 0
    const done = k && k.state.startsWith('met'), late = k && t > due && k.state !== 'stopped' && !done
    return { s, k, part: !k ? 0 : done ? 1 : Math.min(1, Math.max(0, (t - start) / (due - start))), done, late }
  })
  const text = legs.map((l) => `${NAMES[l.s]}: ${l.k ? `${clockWords(l.k, t)}, due ${dayTime(l.k.due_at)}` : 'no date yet'}`).join('. ')
  return (
    <div className={big ? 'rail big' : 'rail'} role="img" aria-label={text}>
      {legs.map((l) => (
        <div key={l.s} className={`leg ${l.s} ${l.done ? 'done' : ''} ${l.late || l.k?.state === 'met_late' ? 'late' : ''} ${l.k ? '' : 'none'} ${l.k && l.k === nextClock(c) ? 'live' : ''}`}>
          <Bars n={BARS[l.s]} on={l.part * BARS[l.s]} /><i className="stop" />
          {big && <div className="cap"><strong>{NAMES[l.s]}</strong><span>{l.k ? clockWords(l.k, t) : 'Starts with the fix or the notification'}</span>{l.k && <span className="soft">{l.k.met_at ? `Filed ${dayTime(l.k.met_at)}` : `Due ${dayTime(l.k.due_at)}`}</span>}</div>}
        </div>
      ))}
    </div>
  )
}

/** A large reading of the time left. Digits roll when the minute changes; screen readers get plain words. */
export function Reading({ due, small = false }: { due: string; small?: boolean }) {
  const ms = new Date(due).getTime() - useNow(5_000), words = span(ms), parts = [...words.matchAll(/(\d+)\s*([a-z]+)/g)]
  return (
    <p className={`reading ${small ? 'm' : ''} ${ms < 0 ? 'late' : ''}`}>
      <span className="sr">{left(due)}</span>
      {parts.length ? parts.map(([, n, unit]) => <span key={unit} aria-hidden>{[...n].map((d, i) => <Reel key={n.length - i} d={+d} />)}<small>{unit}</small></span>) : <span aria-hidden>{ms < 0 ? 'Now' : '< 1'} <small>min</small></span>}
      <small aria-hidden>{ms < 0 ? 'late' : 'left'}</small>
    </p>
  )
}

export function Reel({ d }: { d: number }) {
  return <span className="reel"><span style={{ transform: `translateY(${-d}em)` }}>{[0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => <i key={n}>{n}</i>)}</span></span>
}

const AXIS = 72 * 3_600_000
export const TICKS = [0, 24, 48, 72]
/** One case on the board's shared axis: one bar an hour, now on the left, 72 hours on the right, anything later past the break. */
export function Lane({ c }: { c: Pick<CaseRow, 'clocks' | 'aware_at' | 'status'> }) {
  const t = useNow(), live = c.clocks.filter((k) => k.state === 'running' || k.state === 'overdue')
  const at = (k: Clock) => (new Date(k.due_at).getTime() - t) / AXIS
  const first = live[0], late = first && at(first) < 0
  return (
    <div className={`lane ${late ? 'late' : ''} ${first ? '' : 'off'}`} aria-hidden>
      <div className="main"><Bars n={72} on={first && !late ? at(first) * 72 : 0} />
        {live.filter((k) => at(k) <= 1).map((k) => <i key={k.stage} style={{ left: `${Math.max(0, at(k)) * 100}%` }} />)}</div>
      <div className="later">{live.some((k) => at(k) > 1) && <i />}</div>
    </div>
  )
}
