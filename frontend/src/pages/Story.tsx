import { type CSSProperties, type ReactNode, useState } from 'react'
import { bars, Reel } from '../ui/clock'
import { useScrub } from '../ui/motion'
import { By } from '../ui/kit'
import { LIMITS, STEPS } from './Demos'

const at = (v: Record<string, number>) => Object.fromEntries(Object.entries(v).map(([k, n]) => [`--${k}`, n])) as CSSProperties
const lines = (y: number, widths: number[], gap = 18) => widths.map((w, i) => <path key={i} className="tx" d={`M24 ${y + i * gap}h${w}`} />)

/** What a case is made of, bottom to top. The sheets come apart as the page scrolls. */
const SHEETS: [string, string, ReactNode][] = [
  ['Ledger', 'base', Array.from({ length: 13 }, (_, i) => <path key={i} className={i % 4 === 1 ? 'tx hi' : 'tx'} d={`M24 ${34 + i * 23}h${[150, 190, 120, 210][i % 4]}M226 ${34 + i * 23}h20`} />)],
  ['Messages', '', <>{lines(40, [120, 60])}<path className="cool" d="M24 88h196v44H24z" />{lines(102, [180, 150])}{lines(160, [214, 196, 208, 140, 0, 204, 120])}</>],
  ['Parts list', '', Array.from({ length: 11 }, (_, i) => <g key={i}><path className={i === 4 ? 'hot' : 'sq'} d={`M24 ${28 + i * 27}h12v12h-12z`} /><path className="tx" d={`M50 ${34 + i * 27}h${[110, 84, 132, 96][i % 4]}M210 ${34 + i * 27}h36`} /></g>)],
  ['Facts', '', Array.from({ length: 5 }, (_, i) => <g key={i}><path className="tx" d={`M24 ${40 + i * 60}h70M24 ${58 + i * 60}h${[170, 130, 190][i % 3]}`} /><path className={i < 3 ? 'cool' : 'who'} d={`M206 ${34 + i * 60}h40v12h-40z`} /></g>)],
  ['Report', '', <><svg aria-hidden x="24" y="28" width="222" height="34" viewBox="0 0 48 1" preserveAspectRatio="none"><path className="ink" d={bars(0, 48)} /></svg><path className="hot" d="M24 84h120v18H24z" />{lines(132, [214, 200, 220, 160])}{lines(222, [208, 216, 120])}<path className="ink" d="M166 288h80v26h-80z" /></>],
]
export function Stack() {
  const ref = useScrub<HTMLDivElement>('leave')
  return (
    <div className="stackup" ref={ref} role="img" aria-label="A case is a stack of papers: the report on top, then the facts, the parts list, the messages, and the ledger under everything.">
      {SHEETS.map(([name, tone, art], i) => <div key={name} className={`leaf ${tone}`} style={at({ i })}><svg viewBox="0 0 270 340">{art}</svg></div>)}
      {SHEETS.map(([name], i) => <span key={name} className="pin" style={at({ i })}>{name}</span>)}
    </div>
  )
}

/** A strip of hours across the page. It slides sideways as the page scrolls. */
export function Strip({ back = false }: { back?: boolean }) {
  const ref = useScrub<HTMLDivElement>('enter')
  return <div className={back ? 'hours back' : 'hours'} ref={ref} aria-hidden><svg viewBox="0 0 240 1" preserveAspectRatio="none"><path className="done" d={bars(0, 70)} /><path className="hot" d={bars(70, 82)} /><path className="rest" d={bars(82, 168)} /><path className="done" d={bars(168, 206)} /><path className="hot" d={bars(206, 212)} /><path className="rest" d={bars(212, 240)} /></svg></div>
}

export function Deadlines() {
  return (
    <dl className="terms">
      {([['24', 'hours', 'Early warning'], ['72', 'hours', 'Notification'], ['14', 'days', 'Final report on a vulnerability, once a fix is available. For an incident it is one month after the notification.']] as const).map(([n, unit, what]) => (
        <div key={n} data-rise><dt>{what}</dt><dd><span className="sr">{n} {unit}</span><span aria-hidden>{[...n].map((d, i) => <Reel key={i} d={+d} />)} <small>{unit}</small></span></dd></div>
      ))}
    </dl>
  )
}

/** Pinned while you scroll through the first 72 hours. */
export function Hours() {
  const [h, set] = useState(0), ref = useScrub<HTMLElement>('pin', (p) => set(Math.round(Math.min(1, p * 1.12) * 72)))
  const say = h === 0 ? 'You record when you became aware.' : h < 24 ? `The early warning is due in ${24 - h} h.` : h < 72 ? `Early warning filed. The notification is due in ${72 - h} h.` : 'Notification filed. The final report comes next.'
  return (
    <section className="run deep" id="deadlines" ref={ref} tabIndex={-1} aria-labelledby="run-t">
      <div className="hold"><div className="lane2">
        <div className="top"><div><h2 id="run-t">One moment starts every clock</h2><p>Record when you became aware. The Desk counts every deadline from there, through nights and weekends.</p></div>
          <div className="now" aria-hidden><p className="big">{[...String(h).padStart(2, '0')].map((d, i) => <Reel key={i} d={+d} />)}<small>h</small></p><p>{say}</p></div></div>
        <div className="span" aria-hidden>
          <svg viewBox="0 0 72 1" preserveAspectRatio="none"><path className="rest" d={bars(0, 72)} /><path className="on" d={bars(0, h)} /></svg>
          <i style={{ left: '33.333%' }} className={h >= 24 ? 'met' : ''} /><i style={{ left: '100%' }} className={h >= 72 ? 'met' : ''} />
          <span style={{ left: 0 }}>Aware</span><span style={{ left: '33.333%' }} className="mid">Early warning, 24 h</span><span style={{ left: '100%' }} className="end">Notification, 72 h</span>
        </div>
      </div></div>
    </section>
  )
}

export function Reminders() {
  const ref = useScrub<HTMLDivElement>('enter')
  return (
    <section className="warn deep" aria-labelledby="warn-t"><div className="lane2">
      <div data-rise><h2 id="warn-t">The less time is left, the more people know</h2><p>Reminders for the early warning, as the Desk is set at the start. One block is one hour.</p></div>
      <div className="cols" ref={ref}>{([[12, 'The team'], [6, 'The backup approver'], [2, 'The manager']] as const).map(([n, who], c) => (
        <div key={who}><p className="t">{n} h left</p><div className="blocks" aria-hidden>{Array.from({ length: n }, (_, i) => <i key={i} className={c === 2 ? 'hot' : ''} style={at({ i, c })} />)}</div><p>{who}</p></div>
      ))}</div>
    </div></section>
  )
}

/** Four sheets that pile up on each other. */
export function Steps() {
  return (
    <section className="night pile" id="steps" tabIndex={-1} aria-labelledby="pile-t"><div className="lane2">
      <div data-rise><h2 id="pile-t">From a message to a filed report</h2><p>The companies and people in these examples are fictional.</p></div>
      <ol className="sheets">{STEPS.map((x, i) => (
        <li key={x.title} style={at({ i })}>
          <div className="say"><h3>{x.title}</h3><p>{x.text}</p><dl><div><dt>You</dt><dd>{x.you}</dd></div><div><dt>The Desk</dt><dd>{x.desk}</dd></div></dl></div>
          <div className="stage" role="img" aria-label={x.alt}>{x.demo}</div>
        </li>
      ))}</ol>
    </div></section>
  )
}

const FOUND: [string, string][] = [['Product', 'RX-100'], ['Version', '4.2'], ['First seen', 'Sunday at 02:14'], ['Installed at', 'eleven sites']]
export function Sources() {
  const ref = useScrub<HTMLDivElement>('enter'), m = (n: number) => <mark style={at({ n })}>{FOUND[n][1]}</mark>
  return (
    <section className="found" id="sources" tabIndex={-1} aria-labelledby="found-t"><div className="lane2">
      <div data-rise><h2 id="found-t">Every fact points to its source</h2><p>The AI may only suggest a fact it can quote word for word. A person confirms it before it reaches a report.</p></div>
      <div className="pair" ref={ref}>
        <figure><figcaption>Customer message (example)</figcaption><blockquote>Our {m(0)} shows an unknown admin login. It started on {m(2)}, when nobody from our team was working. We run version {m(1)} at {m(3)}.</blockquote><p className="src"><By who="ai">4 facts suggested</By><By who="person">Confirmed by Lena Vogt</By></p></figure>
        <dl>{FOUND.map(([k, v], n) => <div key={k} style={at({ n })}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      </div>
    </div></section>
  )
}

export function Promises() {
  return (
    <section className="vows" id="limits" tabIndex={-1} aria-labelledby="vows-t"><div className="lane2">
      <h2 id="vows-t" data-rise>What the Desk will not do</h2>
      <ul>{LIMITS.map(([t, p, bit]) => <li key={t} data-rise><h3>{t}</h3><p>{p}</p><div aria-hidden>{bit}</div></li>)}</ul>
    </div></section>
  )
}
