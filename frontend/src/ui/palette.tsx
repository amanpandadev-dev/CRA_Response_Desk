import { useQuery } from '@tanstack/react-query'
import { Bell, CircleHelp, FileClock, type LucideIcon, Search, SunMoon, UserRound } from 'lucide-react'
import { type KeyboardEvent, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { get } from '../lib/api'
import type { CaseRow, Me } from '../lib/types'
import { clockWords, nextClock } from './clock'
import type { Page } from './menu'
import { mine, steps, whereNext } from './path'

interface Item { id: string; icon: LucideIcon; text: string; side: string; find: string; run: () => void }

/** Command and K: every case, page and action from one field. */
export function Palette({ me, pages, close, help, flip }: { me: Me; pages: Page[]; close: () => void; help: () => void; flip: () => void }) {
  const ref = useRef<HTMLDialogElement>(null), list = useRef<HTMLUListElement>(null), go = useNavigate(), [text, setText] = useState(''), [at, setAt] = useState(0)
  const cases = useQuery({ queryKey: ['cases', false], queryFn: () => get<CaseRow[]>('/cases?closed=false'), enabled: pages.some((p) => p.to === '/cases') })
  useEffect(() => { ref.current?.showModal() }, [])
  const to = (path: string) => () => { close(); go(path) }
  const all: Item[] = [
    ...(cases.data ?? []).map((c) => { const k = nextClock(c), my = mine(c, me.role, me.duties); return { id: c.id, icon: FileClock, text: `${c.ref}, ${c.title}`, side: my ? 'Waiting for you' : k ? clockWords(k) : 'No clock yet', find: `${c.ref} ${c.title} ${c.cve ?? ''} ${c.products.join(' ')} ${c.assignee ?? ''}`, run: to(whereNext(c, steps(c))) } }),
    ...pages.map((p) => ({ id: p.to, icon: p.icon, text: p.label, side: 'Page', find: p.label, run: to(p.to) })),
    { id: 'notices', icon: Bell, text: 'Notices', side: 'Page', find: 'notices messages reminders', run: to('/notices') },
    { id: 'account', icon: UserRound, text: 'Account and password', side: 'Page', find: 'account password profile', run: to('/account') },
    { id: 'help', icon: CircleHelp, text: 'How it works', side: 'Action', find: 'how it works help tour guide', run: help },
    { id: 'theme', icon: SunMoon, text: 'Switch between light and dark', side: 'Action', find: 'theme light dark switch colours', run: () => { flip(); close() } },
  ]
  const words = text.toLowerCase().split(/\s+/).filter(Boolean)
  const hits = all.filter((i) => words.every((w) => i.find.toLowerCase().includes(w))), pick = Math.min(at, hits.length - 1)
  useEffect(() => { list.current?.children[pick]?.scrollIntoView({ block: 'nearest' }) }, [pick])
  function key(e: KeyboardEvent) {
    const move = { ArrowDown: 1, ArrowUp: -1 }[e.key]
    if (move && hits.length) { e.preventDefault(); setAt((pick + move + hits.length) % hits.length) }
    if (e.key === 'Enter' && hits[pick]) { e.preventDefault(); hits[pick].run() }
  }
  return (
    <dialog ref={ref} className="palette" aria-label="Find" onClose={() => close()} onClick={(e) => e.target === ref.current && close()}>
      <div className="q"><Search className="i" aria-hidden />
        <input role="combobox" aria-expanded="true" aria-controls="hits" aria-activedescendant={hits[pick] && `hit-${pick}`} aria-label="Find a case, a page or an action" placeholder="Case number, product, page or action" value={text} onChange={(e) => { setText(e.target.value); setAt(0) }} onKeyDown={key} /><kbd>Esc</kbd></div>
      <ul id="hits" role="listbox" aria-label="Results" ref={list}>{hits.map((i, n) => (
        <li key={i.id} id={`hit-${n}`} role="option" aria-selected={n === pick} onMouseMove={() => n !== pick && setAt(n)} onClick={i.run}><i.icon className="i" aria-hidden /><span>{i.text}</span><small>{i.side}</small></li>
      ))}</ul>
      {hits.length === 0 && <div className="state"><strong>Nothing found for “{text}”</strong><p>Closed cases are listed under Cases, Closed.</p></div>}
    </dialog>
  )
}
