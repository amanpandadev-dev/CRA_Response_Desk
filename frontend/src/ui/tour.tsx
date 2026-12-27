import { ArrowLeft, ArrowRight, X } from 'lucide-react'
import Core from 'smooothy'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { bars } from './clock'
import { Button } from './kit'

const node = (x: number, y: number, w: number, label: string, tone = '', sub?: string) => (
  <g key={label}><rect className={`box ${tone}`} x={x} y={y} width={w} height={sub ? 52 : 40} /><text className={tone && `${tone}-t`} x={x + w / 2} y={y + (sub ? 22 : 25)} textAnchor="middle">{label}</text>{sub && <text className="mut" x={x + w / 2} y={y + 40} textAnchor="middle">{sub}</text>}</g>
)

export const SLIDES: { title: string; text: string; alt: string; pic: ReactNode }[] = [
  {
    title: 'One moment starts every clock', text: 'You record when you became aware. From then on 24 hours run for the early warning and 72 for the notification. Each case shows the time left.',
    alt: 'A timeline: awareness, early warning after 24 hours, notification after 72 hours, then the final report.',
    pic: <><svg x="48" y="126" width="344" height="28" viewBox="0 0 72 1" preserveAspectRatio="none" aria-hidden><path className="f-ink" d={bars(0, 24)} /><path className="rest" d={bars(24, 72)} /></svg><path className="ln" d="M392 140H512" strokeDasharray="4 4" />
      <path className="f-ink" d="M45 120h6v40h-6z" /><path className="f-hot" d="M158 118h10v44h-10z" /><path className="box" d="M387 118h10v44h-10zM507 118h10v44h-10z" />
      <text x="48" y="104" textAnchor="middle">Aware</text><text className="mut mon" x="48" y="184" textAnchor="middle">0 h</text>
      <text x="163" y="104" textAnchor="middle">Early warning</text><text className="mut mon" x="163" y="184" textAnchor="middle">24 h</text>
      <text x="392" y="104" textAnchor="middle">Notification</text><text className="mut mon" x="392" y="184" textAnchor="middle">72 h</text>
      <text x="512" y="104" textAnchor="middle">Final</text><text className="mut" x="512" y="184" textAnchor="middle">weeks later</text></>,
  },
  {
    title: 'From a message to a filed report', text: 'Open a case from a signal, confirm the product, then follow the steps on the left of the case. The next one is always marked.',
    alt: 'Steps: signal, case, affected product, awareness, report, filed.',
    pic: <><path className="ln" d="M156 88h44M328 88h44M436 108v44M372 172h-44M200 172h-44" />
      {node(28, 68, 128, 'Signal')}{node(200, 68, 128, 'Case')}{node(372, 68, 128, 'Product', 'hot')}{node(372, 152, 128, 'Awareness')}{node(200, 152, 128, 'Report')}{node(28, 152, 128, 'Filed')}</>,
  },
  {
    title: 'The colour tells you who said it', text: 'Blue comes from the AI and is only a suggestion. Yellow is a person deciding, or a step that waits for you. A dashed box is a fixed rule.',
    alt: 'Rule and AI suggestion both lead to a person, who decides.',
    pic: <><path className="ln" d="M196 84h72v32M196 176h72v-32" /><path className="ln-hot" d="M364 130h40" />
      {node(36, 58, 160, 'Rule', 'rule', 'Exact version match')}{node(36, 150, 160, 'AI suggestion', 'cold', 'Similar part name')}{node(204, 104, 160, 'Person', 'hot', 'Confirms or rejects')}{node(404, 110, 116, 'In the report')}</>,
  },
  {
    title: 'Two people, then a filing by hand', text: 'Whoever prepares a report cannot approve it. The approval locks the exact text. A named representative files it with ENISA and saves the receipt here.',
    alt: 'Analyst prepares, approver locks, representative files on the ENISA platform.',
    pic: <><path className="ln" d="M152 100h40M328 100h40M436 126v36" />
      {node(24, 74, 128, 'Analyst', '', 'Prepares')}{node(192, 74, 136, 'Approver', 'hot', 'Locks the text')}{node(368, 74, 144, 'Representative', '', 'Files by hand')}{node(368, 162, 144, 'ENISA platform', '', 'Outside the Desk')}
      <path className="ln" d="M368 188h-40" />{node(192, 162, 136, 'Receipt', '', 'Saved in the Desk')}</>,
  },
  {
    title: 'Every action leaves proof', text: 'The ledger records who did what and when. Each entry is sealed with the one before it, so a later change shows. Auditors can export a whole case.',
    alt: 'Three ledger entries, each linked to the one before.',
    pic: <>{[['Match confirmed', '9f2c'], ['Report approved', '41ab'], ['Receipt saved', 'c07e']].map(([t, h], i) => <g key={t}><rect className="box" x="112" y={44 + i * 64} width="336" height="44" /><text x="132" y={71 + i * 64}>{t}</text><text className="mut mon" x="428" y={71 + i * 64} textAnchor="end">{h}</text>{i > 0 && <path className="ln-hot" d={`M280 ${24 + i * 64}v20`} />}</g>)}</>,
  },
]

/** The short tour, on the smooothy slider: drag it, use the arrow keys, or the buttons. */
export function Tour({ level: H = 'h2' }: { level?: 'h2' | 'h3' }) {
  const film = useRef<HTMLDivElement>(null), core = useRef<Core | null>(null), [at, setAt] = useState(0), n = SLIDES.length
  useEffect(() => {
    if (!film.current) return
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const s = new Core(film.current, { infinite: false, snap: true, scrollInput: false, ...(still && { lerpFactor: 1 }), onSlideChange: (i) => setAt(Math.abs(i) % n) })
    core.current = s
    let frame = requestAnimationFrame(function tick() { s.update(); frame = requestAnimationFrame(tick) })
    return () => { cancelAnimationFrame(frame); s.destroy(); core.current = null }
  }, [n])
  const go = (i: number) => { const x = Math.max(0, Math.min(n - 1, i)); core.current?.goToIndex(x); setAt(x) }
  return (
    <div className="tour" role="region" aria-roledescription="slides" aria-label="How it works" onKeyDown={(e) => { if (e.key === 'ArrowRight') go(at + 1); if (e.key === 'ArrowLeft') go(at - 1) }}>
      <div className="film" ref={film}>{SLIDES.map((s, i) => (
        <section key={s.title} aria-label={`${i + 1} of ${n}`} aria-hidden={i !== at}><div className="pic"><svg viewBox="0 0 560 250" role="img" aria-label={s.alt}>{s.pic}</svg></div><div><H>{s.title}</H><p>{s.text}</p></div></section>
      ))}</div>
      <div className="ctl"><div className="dots">{SLIDES.map((s, i) => <button key={s.title} type="button" aria-label={`${i + 1}: ${s.title}`} aria-current={i === at || undefined} onClick={() => go(i)} />)}</div>
        <div className="row"><Button className="icon" aria-label="Back" disabled={at === 0} onClick={() => go(at - 1)}><ArrowLeft className="i" aria-hidden /></Button><Button className="icon" aria-label="Next" disabled={at === n - 1} onClick={() => go(at + 1)}><ArrowRight className="i" aria-hidden /></Button></div></div>
    </div>
  )
}

export function Help({ close }: { close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} className="help" aria-label="How it works" onClose={close} onClick={(e) => e.target === ref.current && ref.current?.close()}>
      <div className="between"><h2>How it works</h2><Button kind="plain" className="icon" aria-label="Close" onClick={() => ref.current?.close()}><X className="i" aria-hidden /></Button></div>
      <Tour level="h3" />
    </dialog>
  )
}
