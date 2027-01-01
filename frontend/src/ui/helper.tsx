import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUp, X } from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { get, post } from '../lib/api'
import type { Me } from '../lib/types'
import { Dex, type Mood } from './dex'
import { Button, useNow, When, words } from './kit'
import { initials } from './menu'

export interface Said { id: number; sender: 'person' | 'bot' | 'team' | 'note'; name: string; body: string; sources: { id: string; title: string; to?: string; label?: string }[]; unsure: boolean; by_model: boolean; created_at: string }
export interface Chat {
  chat: { id: string; status: 'bot' | 'waiting' | 'live' | 'closed'; requested_at: string | null; agent_name: string | null; closed_at: string | null; solved: boolean | null } | null
  messages: Said[]; unread: number
}

const STARTERS: Record<string, string[]> = {
  analyst: ['How do I open a case?', 'Which deadlines are there?', 'What if something changed after filing?'],
  approver: ['How do I approve a report?', 'How do I file with ENISA?', 'Who is reminded, and when?'],
  tenant_admin: ['How do I upload a parts list?', 'How do I add a person?', 'How do I connect our ERP?'],
  auditor: ['How do I get the evidence pack?', 'What is the ledger?', 'What may each role do?'],
}
const SLOW = 90_000 // an answer that takes longer than this is not coming

/** What Dex's face shows. */
export function moodOf(d: Chat | undefined, thinking: boolean): Mood {
  if (thinking) return 'think'
  const last = d?.messages.filter((m) => m.sender !== 'note').at(-1)
  if (d?.chat?.status === 'bot' && last?.unsure) return 'unsure'
  return (d?.chat?.status === 'closed' && d.chat.solved) || (d?.chat?.status === 'bot' && last?.sender === 'bot') ? 'happy' : 'idle'
}

/** Dex owes an answer: the last word is the person's and nobody from the team was asked. */
export const owes = (d: Chat | undefined) => d?.chat?.status === 'bot' && d.messages.at(-1)?.sender === 'person'

export function Words({ m, own, onLink }: { m: Said; own: boolean; onLink?: () => void } /* onLink: without it the links stay away, as for the team, who cannot open these pages */) {
  if (m.sender === 'note') return <li className="note-line">{m.body} <When at={m.created_at} /></li>
  return (
    <li className={`said ${own ? 'own' : m.sender}`}>
      {!own && (m.sender === 'bot' ? <Dex size={36} mood={m.unsure ? 'unsure' : 'idle'} /> : <span className="face" aria-hidden>{initials(m.name)}</span>)}
      <div>
        <span className={own ? 'sr' : 'who-said'}>{own ? 'You' : m.name}</span>
        <p>{m.body}</p>
        {m.sources.length > 0 && <div className="from">
          <span>{m.by_model ? 'Written by AI from the help article' : 'Help article'}: {m.sources.map((s) => s.title).join('; ')}</span>
          {onLink && [...new Map(m.sources.filter((s) => s.to).map((s) => [s.to, s])).values()].map((s) => <Link key={s.to} className="button" to={s.to!} onClick={onLink}>{s.label}</Link>)}
        </div>}
      </div>
    </li>
  )
}

/** Keeps the newest message in view. */
export function Log({ count, children }: { count: string; children: ReactNode }) {
  const end = useRef<HTMLOListElement>(null)
  useEffect(() => { end.current?.scrollTo({ top: end.current.scrollHeight }) }, [count])
  return <ol className="talk" ref={end} role="log" aria-label="Messages" tabIndex={0}>{children}</ol>
}

export function Composer({ label, send, autoFocus }: { label: string; send: (text: string) => Promise<void>; autoFocus?: boolean }) {
  const [text, setText] = useState(''), [busy, setBusy] = useState(false), [bad, setBad] = useState(''), box = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { if (autoFocus) box.current?.focus() }, [autoFocus])
  async function go() {
    if (!text.trim() || busy) return
    setBusy(true); setBad(''); setText('')
    try { await send(text.trim()) } catch (e) { setBad(words(e)); setText(text) } finally { setBusy(false); box.current?.focus() }
  }
  return (
    <form className="compose" onSubmit={(e) => { e.preventDefault(); void go() }}>
      {bad && <p className="error" role="alert">{bad}</p>}
      <div><textarea ref={box} rows={2} maxLength={2000} aria-label={label} placeholder={label} value={text} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void go() } }} />
        <Button kind="main" type="submit" className="icon" aria-label="Send" busy={busy} disabled={!text.trim()}>{!busy && <ArrowUp className="i" aria-hidden />}</Button></div>
    </form>
  )
}

/** Dex in the corner of every page, and the chat behind it. */
export function Helper({ me }: { me: Me }) {
  const [open, setOpen] = useState(false), [sending, setSending] = useState<string | null>(null), [offer, setOffer] = useState(false), [bad, setBad] = useState(''), [busy, setBusy] = useState(false)
  const qc = useQueryClient(), button = useRef<HTMLButtonElement>(null), told = useRef(0)
  const q = useQuery({ queryKey: ['help-chat'], queryFn: () => get<Chat>('/help'), refetchInterval: (x) => (owes(x.state.data) ? 1500 : open ? 10_000 : 30_000) })
  const d = q.data, chat = d?.chat, status = chat?.status, last = d?.messages.at(-1)
  const at = useNow()
  const late = owes(d) && !!last && at - Date.parse(last.created_at) > SLOW
  const thinking = (!!sending && status !== 'live' && status !== 'waiting') || (!!owes(d) && !late)
  const unread = d?.unread ?? 0, newest = last?.id ?? 0
  useEffect(() => {
    if (!open || !chat || !unread || told.current === newest) return
    told.current = newest
    post('/help/seen', { chat: chat.id, up_to: newest }).then(() => { qc.invalidateQueries({ queryKey: ['help-chat'] }); qc.invalidateQueries({ queryKey: ['me'] }) }).catch(() => { told.current = 0 })
  }, [open, chat, unread, newest, qc])

  const shut = () => { setOpen(false); setOffer(false); setTimeout(() => button.current?.focus()) }
  const fresh = () => qc.invalidateQueries({ queryKey: ['help-chat'] })
  async function ask(text: string) {
    setSending(text); setOffer(false); setBad('')
    try { await post('/help/messages', { body: text }); await fresh() } finally { setSending(null) }
  }
  async function act(path: string, body?: unknown) {
    setBusy(true); setBad('')
    try { await post(path, body); setOffer(false) } catch (e) { setBad(words(e)) } finally { await fresh(); setBusy(false) }
  }
  const away = () => { if (window.matchMedia('(max-width: 640px)').matches) shut() }
  const asked = d?.messages.some((m) => m.sender === 'person') ?? false
  const connect = status === 'bot' && !thinking && (offer || late || !!last?.unsure)
  const mood = moodOf(d, thinking)

  if (!open) return (
    <button ref={button} type="button" className="dex-open deep" aria-label={unread ? `Help with Dex, ${unread} new` : 'Help with Dex'} title="Ask Dex for help" onClick={() => setOpen(true)}>
      <Dex mood={unread ? 'happy' : 'idle'} size={68} />{unread > 0 && <span className="n" aria-hidden>{unread}</span>}
    </button>
  )
  return (
    <section className="helper" role="dialog" aria-label="Help chat with Dex" onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); shut() } }}>
      <header className="deep">
        {status === 'live' ? <span className="face big" aria-hidden>{initials(chat!.agent_name!)}</span> : <Dex mood={mood} size={84} />}
        <div><h2>{status === 'live' ? chat!.agent_name : 'Dex'}</h2><p>{status === 'live' ? 'Development team' : status === 'waiting' ? 'Waiting for the development team' : thinking ? 'Looking it up' : 'Knows how the Desk works'}</p></div>
        <Button kind="plain" className="icon" aria-label="Close help" onClick={shut}><X className="i" aria-hidden /></Button>
      </header>
      <Log count={`${newest}${sending}${connect}${thinking}`}>
        {!asked && !sending && <li className="said bot"><Dex size={36} /><div><span className="who-said">Dex</span><p>Hello {me.name.split(' ')[0]}. Ask me how something works. I am software and cannot see your cases. If I cannot help, I connect you with a person from our development team.</p></div></li>}
        {d?.messages.map((m) => <Words key={m.id} m={m} own={m.sender === 'person'} onLink={away} />)}
        {sending && <li className="said own"><div><p>{sending}</p></div></li>}
        {thinking && <li className="said bot"><Dex size={36} mood="think" /><div><p className="soft">One moment</p></div></li>}
        {!asked && !sending && <li className="starters">{(STARTERS[me.role] ?? STARTERS.analyst).map((s) => <Button key={s} onClick={() => void ask(s).catch((e) => setBad(words(e)))}>{s}</Button>)}</li>}
      </Log>
      <footer>
        {q.error && !d ? <p className="error" role="alert">{words(q.error)}</p> : bad && <p className="error" role="alert">{bad}</p>}
        {connect && <div className="offer"><p>{late && 'The answer is taking too long. '}A person from the development team can take over. They see this chat and your name, not your cases.</p>
          <div className="row"><Button kind="main" busy={busy} onClick={() => act('/help/team')}>Connect me</Button>{offer && <Button onClick={() => setOffer(false)}>Not now</Button>}</div></div>}
        {status === 'bot' && !connect && !thinking && asked && <div className="row after"><Button kind="plain" busy={busy} onClick={() => act('/help/close', { solved: true })}>That helped</Button><Button kind="plain" onClick={() => setOffer(true)}>Talk to a person</Button></div>}
        {status === 'waiting' && <div className="offer"><p>The team has your request since <When at={chat!.requested_at!} />. I cannot say how long it takes. You can close this window, and a notice tells you when somebody joins.</p><div className="row"><Button busy={busy} onClick={() => act('/help/dex')}>Go on with Dex instead</Button></div></div>}
        {status === 'live' && <div className="row after"><Button kind="plain" busy={busy} onClick={() => act('/help/close', { solved: true })}>End the chat</Button></div>}
        {status === 'closed' && <p className="soft">This chat has ended. A new question starts a new one.</p>}
        <Composer label={status === 'live' ? `Write to ${chat!.agent_name}` : status === 'waiting' ? 'Add something for the team' : 'Ask Dex a question'} send={ask} autoFocus />
      </footer>
    </section>
  )
}
