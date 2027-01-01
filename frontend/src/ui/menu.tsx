import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BookOpenCheck, Building2, ChevronsUpDown, CircleCheckBig, Cpu, Database, FolderClock, GraduationCap, Headset, type LucideIcon, Package, Radar, Scale, Server, Settings } from 'lucide-react'
import { Link, NavLink } from 'react-router-dom'
import { get, post } from '../lib/api'
import { timeZone, zoneName } from '../lib/time'
import type { CaseRow, Me } from '../lib/types'
import { type HelpRequest, stateOf } from './asks'
import { mine } from './path'
import { Button, forgetTyped, plain } from './kit'

export interface Page { to: string; label: string; icon: LucideIcon; group: string; action: string; roles?: string[] }
const PAGES: Page[] = [
  { to: '/cases', label: 'Cases', icon: FolderClock, group: 'Work', action: 'case.read' },
  { to: '/signals', label: 'Signals', icon: Radar, group: 'Work', action: 'case.read' },
  { to: '/approvals', label: 'Approvals', icon: CircleCheckBig, group: 'Work', action: 'case.read', roles: ['analyst', 'approver', 'support'] },
  { to: '/data', label: 'Data', icon: Database, group: 'Knowledge', action: 'data.manage' },
  { to: '/products', label: 'Products', icon: Package, group: 'Knowledge', action: 'product.read' },
  { to: '/learning', label: 'Learning', icon: GraduationCap, group: 'Knowledge', action: 'learning.read', roles: ['analyst', 'approver', 'auditor', 'support'] },
  { to: '/oversight', label: 'Oversight', icon: Scale, group: 'Proof', action: 'oversight.read' },
  { to: '/ledger', label: 'Ledger', icon: BookOpenCheck, group: 'Proof', action: 'ledger.read' },
  { to: '/admin', label: 'Settings', icon: Settings, group: 'Administration', action: 'tenant.admin' },
  { to: '/companies', label: 'Companies', icon: Building2, group: 'Administration', action: 'company.manage' },
  { to: '/help-requests', label: 'Help requests', icon: Headset, group: 'Work', action: 'help.answer' },
  { to: '/ops', label: 'Platform', icon: Server, group: 'Administration', action: 'ops.read' },
]
const ENGINE: Record<Me['ai_provider'], string> = { offline: 'built-in rules', anthropic: 'Claude', openai: 'OpenAI', azure: 'Azure OpenAI', nvidia: 'NVIDIA’s trial service, which is for fictional data only' }
export const pagesFor = (me: Me) => PAGES.filter((p) => me.permissions.includes(p.action) && (!p.roles || p.roles.includes(me.role)))

/** How many things wait for this person, per page. */
function useWaiting(me: Me): Record<string, number> {
  const has = (to: string) => pagesFor(me).some((p) => p.to === to), can = (a: string) => me.permissions.includes(a)
  const cases = useQuery({ queryKey: ['cases', false], queryFn: () => get<CaseRow[]>('/cases?closed=false'), enabled: has('/cases'), refetchInterval: 30_000 })
  const signals = useQuery({ queryKey: ['signals'], queryFn: () => get<{ status: string }[]>('/signals'), enabled: has('/signals') && can('case.open'), refetchInterval: 30_000 })
  const wait = useQuery({ queryKey: ['approvals'], queryFn: () => get<{ reports: { status: string }[]; awareness: unknown[]; closing: unknown[]; tickets: unknown[] }>('/approvals'), enabled: has('/approvals') && can('report.decide'), refetchInterval: 30_000 })
  const asks = useQuery({ queryKey: ['help-requests'], queryFn: () => get<HelpRequest[]>('/help/requests'), enabled: has('/help-requests'), refetchInterval: 15_000 })
  const w = can('report.decide') ? wait.data : undefined, rep = me.duties.includes('representative')
  return {
    '/help-requests': asks.data?.filter((r) => stateOf(r, me.id).due).length ?? 0,
    '/cases': cases.data?.filter((c) => mine(c, me.role, me.duties)).length ?? 0,
    '/signals': (can('case.open') && signals.data?.filter((s) => s.status === 'new').length) || 0,
    '/approvals': w ? w.reports.filter((r) => r.status === 'pending_approval' || rep).length + w.awareness.length + w.closing.length + w.tickets.length : 0,
  }
}

export function Menu({ me, home }: { me: Me; home: string }) {
  const pages = pagesFor(me), n = useWaiting(me), qc = useQueryClient()
  async function out() {
    forgetTyped()
    await post('/logout').catch(() => undefined)
    qc.clear()
    window.location.assign('/')
  }
  return (
    <div className="menu">
      <Link className="brand" to={home}><img src="/favicon.svg" alt="" />CRA Response Desk</Link>
      <nav aria-label="Main">{[...new Set(pages.map((p) => p.group))].map((g) => (
        <div key={g} role="group" aria-label={g}><p>{g}</p>
          {pages.filter((p) => p.group === g).map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to}><Icon className="i" aria-hidden />{label}{n[to] > 0 && <span className="count" title="Waiting for you">{n[to]}<span className="sr"> waiting for you</span></span>}</NavLink>
          ))}</div>
      ))}</nav>
      <div className="end">
        {me.tenant.kind !== 'platform' && <p className="engine"><Cpu className="i" aria-hidden /><span>{!me.tenant.ai_enabled ? 'AI is switched off.' : me.ai_provider === 'offline' ? 'AI steps run on built-in rules, not on a language model.' : `AI steps run on ${ENGINE[me.ai_provider]}.`} The Desk never files a report. A named person does.</span></p>}
        <details className="who">
          <summary><span className="face" aria-hidden>{initials(me.name)}</span><span>{me.name}<small>{plain(me.role)}, {me.tenant.name}</small></span><ChevronsUpDown className="i soft" aria-hidden /></summary>
          <div className="pop">
            <p>{me.duties.length > 0 && <>Duties: {me.duties.map(plain).join(', ').toLowerCase()}.<br /></>}Times in {timeZone().replace('_', ' ')} ({zoneName()})</p>
            <Link className="button" to="/account">Account and password</Link>
            <Button onClick={out}>Sign out</Button>
          </div>
        </details>
      </div>
    </div>
  )
}

export const initials = (name: string) => name.split(/\s+/).map((w) => w[0]).filter((_, i, a) => i === 0 || i === a.length - 1).join('').toUpperCase()
