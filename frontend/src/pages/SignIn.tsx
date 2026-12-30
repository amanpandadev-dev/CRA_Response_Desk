import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Moon, Sun } from 'lucide-react'
import { type FormEvent, type MouseEvent, type ReactNode, useEffect, useState } from 'react'
import { get, post } from '../lib/api'
import { Button, plain } from '../ui/kit'
import { initials } from '../ui/menu'
import { useScrub } from '../ui/motion'
import { useTheme } from '../ui/theme'
import { Zoom } from '../ui/zoom'
import { Deadlines, Hours, Promises, Reminders, Sources, Stack, Steps, Strip } from './Story'

interface Person { organisation: string; email: string; name: string; role: string; note: string }
interface Config { demo: boolean; accounts: Person[] }

function jump(id: string, focus = id) {
  document.getElementById(id)?.scrollIntoView()
  document.getElementById(focus)?.focus({ preventScroll: true })
}
/** A link inside this page. It keeps the address clean, so signing in opens the page you came for. */
const Jump = ({ to, here, children }: { to: string; here?: string; children: ReactNode }) => <a aria-current={here === to ? 'true' : undefined} href={`#${to}`} onClick={(e: MouseEvent) => { e.preventDefault(); jump(to) }}>{children}</a>

const WEAVE = Array.from({ length: 26 }, (_, i) => `M0 ${60 + i * 11}` + Array.from({ length: 24 }, (_, j) => `q35 ${(j % 2 ? 1 : -1) * (20 + i * 3)} 70 0`).join('')).join('')

/** The section now under the bar, so the bar can underline it. */
function useHere() {
  const [here, set] = useState('')
  useEffect(() => {
    if (!('IntersectionObserver' in window)) return
    const eye = new IntersectionObserver((seen) => seen.forEach((e) => set((old) => (e.isIntersecting ? e.target.id : old === e.target.id ? '' : old))), { rootMargin: '-45% 0px -54% 0px' })
    document.querySelectorAll('.front main section[id]').forEach((el) => eye.observe(el))
    return () => eye.disconnect()
  }, [])
  return here
}

/** What a signed-out visitor sees: the sign-in form first, then what the Desk does as you scroll. */
export function SignIn() {
  const config = useQuery({ queryKey: ['config'], queryFn: () => get<Config>('/config') })
  const qc = useQueryClient(), [theme, flip] = useTheme()
  const [org, setOrg] = useState(''), [email, setEmail] = useState(''), [password, setPassword] = useState('')
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [as, setAs] = useState<Person | null>(null)
  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await post('/login', { organisation: org.trim(), email: email.trim(), password })
      await qc.invalidateQueries({ queryKey: ['me'] })
    } catch (x) {
      setError((x as Error).message)
      setBusy(false)
    }
  }
  const [asked, setAsked] = useState('')
  async function forgot() {
    if (!org.trim() || !email.trim()) return setAsked('Fill in the organisation and your email first.')
    try {
      await post('/password/forgot', { organisation: org.trim(), email: email.trim() })
      setAsked('If this account exists, its administrator now sees that you need a new password. They contact you with a link.')
    } catch (x) {
      setAsked((x as Error).message)
    }
  }
  const here = useHere()
  const demo = config.data?.demo ? config.data.accounts : []
  const choose = (a: Person) => { setOrg(a.organisation); setEmail(a.email); setError(''); setAs(a); jump('top', 'pw') }
  const nav = <><Jump to="deadlines" here={here}>Deadlines</Jump><Jump to="steps" here={here}>How it works</Jump><Jump to="sources" here={here}>Sources</Jump><Jump to="limits" here={here}>Limits</Jump>{demo.length > 0 && <Jump to="try" here={here}>Try it</Jump>}</>
  return (
    <div className="front" id="top">
      <header className="mast"><div className="lane2"><p className="brand"><img src="/favicon.svg" alt="" />CRA Response Desk</p>
        <nav aria-label="On this page">{nav}</nav>
        <Button kind="plain" className="icon" aria-label={theme === 'paper' ? 'Use the dark theme' : 'Use the light theme'} onClick={flip}>{theme === 'paper' ? <Moon className="i" aria-hidden /> : <Sun className="i" aria-hidden />}</Button>
        <Button kind="main" onClick={() => jump('top', 'org')}>Sign in</Button></div><i className="thread" aria-hidden />
      </header>
      <main>
        <section className="open" aria-label="Sign in"><Zoom theme={theme} /><div className="lane2">
          <div className="in">
            <h1><span><span>Report on time,</span></span> <span><span>with proof.</span></span></h1>
            <p className="soft">For the 24-hour, 72-hour and final reports under the Cyber Resilience Act.</p>
            <form onSubmit={submit}>
              <div className="field"><label htmlFor="org">Organisation</label><input id="org" required autoCapitalize="none" autoComplete="organization" value={org} onChange={(e) => setOrg(e.target.value)} /></div>
              <div className="field"><label htmlFor="email">Email</label><input id="email" type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
              <div className="field"><label htmlFor="pw">Password</label><input id="pw" type="password" required autoComplete="current-password" aria-describedby={as ? 'as' : undefined} value={password} onChange={(e) => setPassword(e.target.value)} />
                {as && <p className="hint" id="as">Filled in for {as.name}. The shared password is in synthetic-data/demo-users.json.</p>}</div>
              {error && <p className="error" role="alert">{error}</p>}
              <Button kind="main" type="submit" busy={busy}>Sign in</Button> <Button kind="plain" onClick={forgot}>Forgot your password?</Button>
              {asked && <p className="hint" role="status">{asked}</p>}
            </form>
            <p className="soft">{demo.length > 0 ? <>No account? <Jump to="try">Try it as a fictional person</Jump>.</> : 'No account? Your administrator can create one.'}</p>
          </div>
          <Stack />
        </div></section>
        <Strip /><Deadlines />
        <Hours /><Reminders /><Steps /><Sources /><Promises />
        <Close>{demo.length > 0 ? <Try people={demo} email={email} choose={choose} /> : <div className="ask"><h2>Ready when the next report is</h2><Button kind="main" onClick={() => jump('top', 'org')}>Sign in</Button><p className="soft">Your administrator creates the accounts.</p></div>}</Close>
      </main>
      <footer className="night"><div className="lane2"><p className="brand"><img src="/favicon.svg" alt="" />CRA Response Desk</p><nav aria-label="Page sections">{nav}</nav></div><Strip back /></footer>
    </div>
  )
}

function Close({ children }: { children: ReactNode }) {
  const ref = useScrub<HTMLElement>('enter')
  return <section className="shut" id="try" tabIndex={-1} ref={ref}><div className="under deep" aria-hidden><svg className="weave" viewBox="0 0 1680 360" preserveAspectRatio="xMidYMax slice"><path d={WEAVE} /><path className="b" d={WEAVE} /></svg></div><div className="card">{children}</div></section>
}

function Try({ people, email, choose }: { people: Person[]; email: string; choose: (p: Person) => void }) {
  const orgs = [...new Set(people.map((a) => a.organisation))], [shown, show] = useState(''), pick = shown || orgs[0]
  return (
    <div className="ask">
      <h2>Try it as someone</h2><p className="soft">Pick a person, and the form at the top fills in. All companies and people are fictional.</p>
      <div className="seg" role="group" aria-label="Company">{orgs.map((o) => <button key={o} type="button" aria-pressed={o === pick} onClick={() => show(o)}>{plain(o)}</button>)}</div>
      <ul className="people">{people.filter((a) => a.organisation === pick).map((a) => (
        <li key={a.email}><button type="button" aria-pressed={email === a.email} onClick={() => choose(a)}><span className="face" aria-hidden>{initials(a.name)}</span><span>{a.name}<small>{a.note}</small></span><Check className="i" aria-hidden /></button></li>
      ))}</ul>
    </div>
  )
}
