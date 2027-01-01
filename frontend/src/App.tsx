import { useQuery } from '@tanstack/react-query'
import { Bell, CircleHelp, Menu as Burger, Moon, Search, Sun } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { ApiError, get, post, setCsrf } from './lib/api'
import { dateTime, setClock } from './lib/time'
import type { Me } from './lib/types'
import { useLive } from './lib/live'
import { Account, Notices } from './pages/Account'
import { Admin } from './pages/Admin'
import { Approvals } from './pages/Approvals'
import { Board } from './pages/Board'
import { CasePage } from './pages/Case'
import { Companies } from './pages/Companies'
import { Data } from './pages/Data'
import { Learning } from './pages/Learning'
import { HelpRequests } from './pages/HelpRequests'
import { Ledger } from './pages/Ledger'
import { Ops } from './pages/Ops'
import { Oversight } from './pages/Oversight'
import { Products } from './pages/Products'
import { SetPassword } from './pages/SetPassword'
import { SignIn } from './pages/SignIn'
import { Signals } from './pages/Signals'
import { Helper } from './ui/helper'
import { Button, Empty, Failed, Loading, MeContext, useAct } from './ui/kit'
import { Menu, pagesFor } from './ui/menu'
import { Palette } from './ui/palette'
import { useTheme } from './ui/theme'
import { Help } from './ui/tour'

export function App() {
  return window.location.pathname === '/set-password' ? <SetPassword /> : <Desk />
}

function Desk() {
  const q = useQuery({
    queryKey: ['me'], refetchInterval: (x) => (x.state.error ? false : 30_000),
    // Asking again while signed out would take the sign-in form, and what is typed in it, off the page.
    refetchOnWindowFocus: (x) => !x.state.error, refetchOnReconnect: (x) => !x.state.error,
    queryFn: async () => {
      const me = await get<Me>('/me')
      setCsrf(me.csrf)
      setClock(me.tenant.timezone, me.now)
      return me
    },
  })
  if (q.error instanceof ApiError && q.error.status === 401) return <SignIn />
  if (q.isPending) return <div className="wrap" style={{ paddingTop: 88 }}><Loading what="the Desk" /></div>
  if (!q.data) return <Failed error={q.error} retry={() => q.refetch()} />
  return <MeContext.Provider value={q.data}><Shell me={q.data} /></MeContext.Provider>
}

const MOD = /Mac|iPhone|iPad/.test(navigator.userAgent) ? '⌘' : 'Ctrl'

function Shell({ me }: { me: Me }) {
  const pages = pagesFor(me), { pathname, hash } = useLocation(), [theme, flip] = useTheme(), live = useLive()
  const [open, setOpen] = useState<'find' | 'help' | 'menu' | null>(null), close = () => setOpen(null)
  const main = useRef<HTMLElement>(null), last = useRef(pathname)
  const home = pages[0]?.to ?? '/account'
  useEffect(() => {
    const p = pages.find((x) => pathname.startsWith(x.to))
    if (!pathname.startsWith('/cases/')) document.title = p ? `${p.label}, CRA Response Desk` : 'CRA Response Desk'
    setOpen(null)
    if (last.current !== pathname) main.current?.focus({ preventScroll: true })
    last.current = pathname
    if (!hash) {
      window.scrollTo(0, 0)
      return
    }
    // The page a link points into may still be drawing itself.
    const t = setTimeout(() => document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'start' }), 60)
    return () => clearTimeout(t)
  }, [pathname, hash]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== 'k' || !(e.metaKey || e.ctrlKey) || document.querySelector('dialog[open]')) return
      e.preventDefault()
      setOpen('find')
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <div className="app">
        <aside className="side"><Menu me={me} home={home} /></aside>
        <div>
          {me.support_expires && <SupportStrip me={me} />}
          <header className="bar"><div className="wrap">
            <Button kind="plain" className="icon burger" aria-label="Menu" onClick={() => setOpen('menu')}><Burger className="i" aria-hidden /></Button>
            <Button className="find" onClick={() => setOpen('find')} aria-keyshortcuts="Meta+K Control+K"><Search className="i" aria-hidden /><span>Find<span className="long"> a case, a page or an action</span></span><kbd>{MOD} K</kbd></Button>
            <div className="end">
              <span className={live ? 'live on' : 'live'} title={live ? 'What others do appears here at once.' : 'Trying to connect. Until then, pages refresh every half minute.'}><i aria-hidden />{live ? 'Live' : 'Connecting'}</span>
              <Button kind="plain" className="icon" aria-label="How it works" title="How it works" onClick={() => setOpen('help')}><CircleHelp className="i" aria-hidden /></Button>
              <Button kind="plain" className="icon" aria-label={theme === 'paper' ? 'Use the dark theme' : 'Use the light theme'} title={theme === 'paper' ? 'Dark theme' : 'Light theme'} onClick={flip}>{theme === 'paper' ? <Moon className="i" aria-hidden /> : <Sun className="i" aria-hidden />}</Button>
              <Link className="button bell" to="/notices" aria-label={me.unread ? `Notices, ${me.unread} unread` : 'Notices'} title="Notices"><Bell className="i" aria-hidden />{me.unread > 0 && <span className="n" aria-hidden>{me.unread > 99 ? '99' : me.unread}</span>}</Link>
            </div>
          </div><i className="thread" aria-hidden /></header>
          <main id="main" ref={main} tabIndex={-1}><div className="wrap">
            <Routes>
              <Route path="/cases" element={<Board />} />
              <Route path="/cases/:id/*" element={<CasePage />} />
              <Route path="/signals" element={<Signals />} />
              <Route path="/approvals" element={<Approvals />} />
              <Route path="/data/*" element={<Data />} />
              <Route path="/products" element={<Products />} />
              <Route path="/learning" element={<Learning />} />
              <Route path="/oversight" element={<Oversight />} />
              <Route path="/ledger" element={<Ledger />} />
              <Route path="/admin" element={<Admin />} />
              <Route path="/companies" element={<Companies />} />
              {me.permissions.includes('help.answer') && <Route path="/help-requests/:tenant?/:chat?" element={<HelpRequests />} />}
              <Route path="/ops" element={<Ops />} />
              <Route path="/notices" element={<Notices />} />
              <Route path="/account" element={<Account />} />
              <Route path="/" element={<Navigate to={home} replace />} />
              <Route path="*" element={<Empty title="This page does not exist">Go back to <Link to={home}>the start</Link>.</Empty>} />
            </Routes>
          </div></main>
        </div>
      </div>
      {me.permissions.includes('help.use') && <Helper me={me} />}
      {open === 'menu' && <Drawer close={close}><Menu me={me} home={home} /></Drawer>}
      {open === 'find' && <Palette me={me} pages={pages} close={close} help={() => setOpen('help')} flip={flip} />}
      {open === 'help' && <Help close={close} />}
    </>
  )
}

function Drawer({ close, children }: { close: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} className="drawer" aria-label="Menu" onClose={close} onClick={(e) => e.target === ref.current && ref.current?.close()}>{children}</dialog>
}

function SupportStrip({ me }: { me: Me }) {
  const act = useAct()
  return (
    <div className="strip"><div className="wrap">
      <span>You are reading {me.tenant.name} as platform support until {dateTime(me.support_expires!)}. You cannot change anything, and this visit is on their ledger.</span>
      <Button busy={act.busy} onClick={() => act.run(async () => { await post('/ops/support/leave'); window.location.assign('/') })}>Leave</Button>
    </div></div>
  )
}
