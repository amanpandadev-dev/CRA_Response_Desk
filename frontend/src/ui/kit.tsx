import { useMutation, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, CheckCircle2, Cpu, Inbox, ListChecks, User } from 'lucide-react'
import { createContext, type FormEvent, type ReactNode, useContext, useEffect, useId, useRef, useState } from 'react'
import { ApiError } from '../lib/api'
import { dateTime, now, timeZone, toLocal, toUtc, zoneName } from '../lib/time'
import type { Me } from '../lib/types'

export const MeContext = createContext<Me | null>(null)
export const useMe = () => useContext(MeContext)!
export const useCan = () => {
  const me = useMe()
  return (action: string) => me.permissions.includes(action)
}

const Say = createContext<(text: string, bad?: boolean) => void>(() => {})
export const useSay = () => useContext(Say)

export function Messages({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState<{ text: string; bad: boolean; n: number } | null>(null)
  useEffect(() => {
    if (!msg || msg.bad) return
    const t = setTimeout(() => setMsg(null), 6000)
    return () => clearTimeout(t)
  }, [msg])
  return (
    <Say.Provider value={(text, bad = false) => setMsg({ text, bad, n: Date.now() })}>
      {children}
      <div className="messages" role="status" aria-live="polite">
        {msg && (
          <div className={msg.bad ? 'message bad' : 'message'} key={msg.n}>
            <span>{msg.bad ? <AlertTriangle className="i" aria-hidden /> : <CheckCircle2 className="i" aria-hidden />}{msg.text}</span>
            <button className="plain" onClick={() => setMsg(null)}>Dismiss</button>
          </div>
        )}
      </div>
    </Say.Provider>
  )
}

export const words = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')

/** Runs one change, refreshes what is on screen and reports the outcome in words. */
export function useAct() {
  const qc = useQueryClient(), say = useSay()
  const m = useMutation({
    mutationFn: ({ fn }: { fn: () => Promise<unknown>; done?: string }) => fn(),
    onSuccess: (_d, v) => v.done && say(v.done),
    onError: (e) => say(words(e), true),
    onSettled: () => qc.invalidateQueries(),
  })
  return { busy: m.isPending, run: (fn: () => Promise<unknown>, done?: string) => m.mutate({ fn, done }) }
}

export function Button({ kind = 'quiet', busy, ...p }: { kind?: 'main' | 'quiet' | 'plain'; busy?: boolean } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" {...p} className={`${kind} ${p.className ?? ''}`.trim()} disabled={p.disabled || busy} aria-busy={busy || undefined} />
}

export function Loading({ what }: { what: string }) {
  return <div className="bones" role="status"><span className="sr">Loading {what}</span><i /><i /><i /></div>
}
export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return <div className="state">{icon ?? <Inbox aria-hidden strokeWidth={1.5} />}<strong>{title}</strong>{children && <p>{children}</p>}</div>
}
export function Failed({ error, retry }: { error: unknown; retry?: () => void }) {
  const e = error as ApiError
  return (
    <div className="state bad" role="alert">
      <strong>{words(error)}</strong>
      {e?.requestId && <p>Request {e.requestId}. Give this number to support.</p>}
      {retry && <Button onClick={retry}>Try again</Button>}
    </div>
  )
}

/** Loading, error, empty and full, for any query. */
export function Region<T>({ q, what, empty, children }: { q: { data?: T; error: unknown; isPending: boolean; refetch: () => unknown }; what: string; empty?: ReactNode; children: (d: T) => ReactNode }) {
  if (q.data === undefined) return q.isPending ? <Loading what={what} /> : <Failed error={q.error} retry={() => q.refetch()} />
  if (empty && Array.isArray(q.data) && q.data.length === 0) return <>{empty}</>
  return <>{children(q.data)}</>
}

export type Mark = 'done' | 'now' | 'late' | 'open'
export function Dot({ is }: { is: Mark }) {
  return <span className={`mark ${is}`} aria-hidden>{is === 'done' && <Check />}{is === 'late' && <AlertTriangle />}</span>
}

export function Section({ title, note, side, children, id, mark, aimed }: { title: string; note?: ReactNode; side?: ReactNode; children?: ReactNode; id?: string; mark?: Mark; aimed?: boolean }) {
  return (
    <section className={aimed ? 'section aimed' : 'section'} id={id} aria-label={title}>
      <header><div><h2>{mark && <Dot is={mark} />}{title}</h2>{note && <p className="note">{note}</p>}</div>{side && <div className="row">{side}</div>}</header>
      {children}
    </section>
  )
}

/** The three voices of the Desk: a rule, an AI suggestion, a person's decision. */
export function By({ who, children }: { who: 'rule' | 'ai' | 'person'; children?: ReactNode }) {
  const Icon = { rule: ListChecks, ai: Cpu, person: User }[who]
  return <span className={`by ${who}`}><Icon aria-hidden />{children ?? { rule: 'Rule', ai: 'AI suggestion', person: 'Person' }[who]}</span>
}

export function When({ at, prefix }: { at: string; prefix?: string }) {
  return <time dateTime={at} title={`${dateTime(at, 'UTC')} UTC`}>{prefix ? `${prefix} ` : ''}{dateTime(at)}</time>
}

export function useNow(ms = 15_000): number {
  const [t, set] = useState(now)
  useEffect(() => {
    const i = setInterval(() => set(now()), ms)
    return () => clearInterval(i)
  }, [ms])
  return t
}

export interface Ask {
  title: string; note?: ReactNode; submit: string; done?: string
  about?: string // what the dialog is about, when its title alone does not say: typed text is kept for that one thing
  fields: AskField[]
  send: (v: Record<string, any>) => Promise<unknown>
}
export interface AskField {
  name: string; label: string; type?: 'text' | 'textarea' | 'select' | 'datetime' | 'file' | 'checks' | 'number' | 'password' | 'radio' | 'date'
  options?: [string, string][]; hint?: ReactNode; initial?: unknown; optional?: boolean; accept?: string
  when?: (v: Record<string, any>) => boolean // shown only then
}

/** What was typed and not sent stays in this browser tab, so Escape, the back button or a reload does not lose it. Never a password or a file. */
const KEEP = 'desk-typed:'
const kept = (at: string): Record<string, any> | null => { try { return JSON.parse(sessionStorage.getItem(at) ?? 'null') } catch { return null } }
export function forgetTyped() {
  for (const k of Object.keys(sessionStorage)) if (k.startsWith('desk-typed:') || k.startsWith('desk-unsaved:')) sessionStorage.removeItem(k)
}

/** Only what differs from the start, and nothing secret. */
export const worthKeeping = (fields: AskField[], first: Record<string, any>, now: Record<string, any>) =>
  Object.fromEntries(fields.filter((f) => f.type !== 'password' && f.type !== 'file' && JSON.stringify(now[f.name]) !== JSON.stringify(first[f.name])).map((f) => [f.name, now[f.name]]))

/** One dialog for every decision that needs words. Errors stay inside it, next to what was typed. */
export function AskDialog({ ask, close }: { ask: Ask; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null), id = useId()
  const fresh = () => Object.fromEntries(ask.fields.map((f) => [f.name, f.initial ?? (f.type === 'checks' ? [] : '')]))
  const at = `${KEEP}${useContext(MeContext)?.id ?? ''}:${window.location.pathname}:${ask.title}:${ask.about ?? ''}`
  const [again, setAgain] = useState(() => !!kept(at)), [v, set] = useState<Record<string, any>>(() => ({ ...fresh(), ...kept(at) }))
  const asked = ask.fields.filter((f) => !f.when || f.when(v))
  const type = (name: string, x: unknown) => {
    const next = { ...v, [name]: x }, keep = worthKeeping(ask.fields, fresh(), next)
    set(next)
    try { if (Object.keys(keep).length) sessionStorage.setItem(at, JSON.stringify(keep)); else sessionStorage.removeItem(at) } catch { /* then it lives only as long as the dialog */ }
  }
  const startOver = () => { sessionStorage.removeItem(at); set(fresh()); setAgain(false) }
  const [error, setError] = useState(''), [bad, setBad] = useState<string[]>([]), [busy, setBusy] = useState(false)
  const qc = useQueryClient(), say = useSay()
  useEffect(() => { ref.current?.showModal() }, [])
  useEffect(() => { if (error) ref.current?.querySelector('[role="alert"]')?.scrollIntoView({ block: 'center' }) }, [error]) // in a long form it is below the part one sees
  async function submit(e: FormEvent) {
    e.preventDefault()
    const missing = asked.filter((f) => !f.optional && (Array.isArray(v[f.name]) ? !v[f.name].length : !v[f.name] && v[f.name] !== 0)).map((f) => f.name)
    setBad(missing)
    if (missing.length) return ref.current?.querySelector<HTMLElement>(`[data-field="${missing[0]}"] :is(input, select, textarea)`)?.focus()
    setBusy(true)
    setError('')
    try {
      const out = { ...v }
      for (const f of ask.fields) if (f.type === 'datetime' && out[f.name]) out[f.name] = toUtc(out[f.name])
      await ask.send(out)
      sessionStorage.removeItem(at)
      if (ask.done) say(ask.done)
      close()
    } catch (x) {
      setError(words(x))
    } finally {
      setBusy(false)
      void qc.invalidateQueries()
    }
  }
  return (
    <dialog ref={ref} onClose={close} aria-labelledby={`${id}-t`}>
      <form onSubmit={submit} noValidate>
        <h2 id={`${id}-t`}>{ask.title}</h2>
        {ask.note && <div className="note">{ask.note}</div>}
        {again && <p className="note" role="status">You had typed this before and not sent it. <Button kind="plain" onClick={startOver}>Start again</Button></p>}
        {asked.map((f) => <Input key={f.name} f={f} value={v[f.name]} missing={bad.includes(f.name)} set={(x) => { type(f.name, x); setBad((b) => b.filter((n) => n !== f.name)) }} />)}
        {error && <p className="error" role="alert">{error}</p>}
        <footer><Button onClick={() => ref.current?.close()}>Cancel</Button><Button kind="main" type="submit" busy={busy}>{ask.submit}</Button></footer>
      </form>
    </dialog>
  )
}

export function Input({ f, value, set, missing = false }: { f: AskField; value: any; set: (v: any) => void; missing?: boolean }) {
  const id = useId()
  const p = { id, name: f.name, 'aria-describedby': [missing && `${id}-e`, f.hint && `${id}-h`].filter(Boolean).join(' ') || undefined, 'aria-invalid': missing || undefined }
  const oops = missing && <p className="error" id={`${id}-e`}>{f.type === 'radio' || f.type === 'checks' || f.type === 'select' ? 'Choose one to go on.' : f.type === 'file' ? 'Choose a file.' : 'Fill this in to go on.'}</p>
  const label = <>{f.label}{f.optional && <span className="soft"> (optional)</span>}</>
  if (f.type === 'checks' || f.type === 'radio')
    return (
      <fieldset className="field" data-field={f.name}><legend>{label}</legend>
        <div className={f.type === 'checks' ? 'checks' : 'radios'}>
          {f.options!.map(([k, t]) => (
            <label key={k}><input type={f.type === 'checks' ? 'checkbox' : 'radio'} name={id} checked={f.type === 'checks' ? value.includes(k) : value === k}
              onChange={(e) => set(f.type === 'radio' ? k : e.target.checked ? [...value, k] : value.filter((x: string) => x !== k))} /><span>{t}</span></label>
          ))}
        </div>
        {oops}{f.hint && <p className="hint">{f.hint}</p>}
      </fieldset>
    )
  return (
    <div className="field" data-field={f.name}><label htmlFor={id}>{label}</label>
      {f.type === 'textarea' ? <textarea {...p} rows={4} value={value} onChange={(e) => set(e.target.value)} />
        : f.type === 'select' ? <select {...p} value={value} onChange={(e) => set(e.target.value)}><option value="">Choose</option>{f.options!.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
          : f.type === 'file' ? <input {...p} type="file" accept={f.accept} onChange={(e) => set(e.target.files?.[0] ?? '')} />
            : <input {...p} type={f.type === 'datetime' ? 'datetime-local' : f.type ?? 'text'} value={value} autoComplete={f.type === 'password' ? 'new-password' : 'off'} onChange={(e) => set(e.target.value)} />}
      {oops}{f.type === 'datetime' && <p className="hint">In {timeZone().replace('_', ' ')} time ({zoneName()}).</p>}
      {f.hint && <p className="hint" id={`${id}-h`}>{f.hint}</p>}
    </div>
  )
}

export function useAsk(): [ReactNode, (a: Ask) => void] {
  const [ask, set] = useState<Ask | null>(null)
  return [ask && <AskDialog key={ask.title + (ask.about ?? '')} ask={ask} close={() => set(null)} />, set]
}

export const nowLocal = () => toLocal(now())
export const toLocalOr = (v: unknown) => (typeof v === 'string' && v ? toLocal(v) : nowLocal())
export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
export const plain = (s: string) => cap(s.replaceAll('_', ' '))
export const money = (n: number) => `$${n.toFixed(n && n < 1 ? 4 : 2)}`
export const count = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`
