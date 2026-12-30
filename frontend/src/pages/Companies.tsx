import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { get, post } from '../lib/api'
import { Button, Empty, Region, Section, useAct, useAsk, When } from '../ui/kit'
import { LinkDialog, type PasswordLink } from '../ui/link'

interface CompanyAdmin { id: string; name: string; email: string; disabled: boolean; awaiting_password: boolean; reset_asked_at: string | null }
interface Company { id: string; name: string; slug: string; timezone: string; created_at: string; admins: CompanyAdmin[]; grant: { id: string; reason: string; expires_at: string } | null }

export const adminState = (a: Pick<CompanyAdmin, 'disabled' | 'awaiting_password' | 'reset_asked_at'>) =>
  a.disabled ? 'Access removed' : a.reset_asked_at ? 'Asked for a new password' : a.awaiting_password ? 'Has not chosen a password yet' : 'Active'

export function Companies() {
  const q = useQuery({ queryKey: ['companies'], queryFn: () => get<Company[]>('/companies'), refetchInterval: 30_000 }), act = useAct(), [dialog, ask] = useAsk(), [link, show] = useState<PasswordLink | null>(null)
  const person = [{ name: 'person', label: 'Name of the admin' }, { name: 'email', label: 'Their email' }]
  return (
    <>
      {dialog}{link && <LinkDialog link={link} close={() => show(null)} />}
      <div className="head"><div><h1>Companies</h1><p>You add a company and its first admin. That admin adds everyone else. You cannot see a company’s cases, products or people unless its admin lets you in.</p></div>
        <Button kind="main" onClick={() => ask({ title: 'Add a company', submit: 'Add company', note: 'You get a link for the admin, who chooses the password.', fields: [{ name: 'name', label: 'Company name' }, { name: 'slug', label: 'Short name', hint: 'Typed at every sign-in, and cannot be changed later. Small letters, digits and hyphens.' }, { name: 'timezone', label: 'Time zone', initial: 'Europe/Berlin' }, ...person], send: async (v) => show(await post<PasswordLink>('/companies', v)) })}>Add a company</Button></div>
      <Region q={q} what="companies" empty={<Empty title="No companies yet">Add the first one.</Empty>}>{(rows) => <>{rows.map((c) => (
        <Section key={c.id} title={c.name} note={<>Signs in as “{c.slug}”. <When prefix="Added" at={c.created_at} />.</>} side={<Button onClick={() => ask({ title: `Add an admin to ${c.name}`, submit: 'Add admin', note: 'The company sees this in its ledger, and its admins, approvers and auditors get a notice.', fields: person, send: async (v) => show(await post<PasswordLink>(`/companies/${c.id}/admins`, v)) })}>Add an admin</Button>}>
          {c.admins.length === 0 && <Empty title="No admin">Add one, so the company can manage its people.</Empty>}
          <ul className="list">{c.admins.map((a) => <li key={a.id}><div className="between"><div><strong>{a.name}</strong><p className="soft">{a.email}</p><p className={a.reset_asked_at && !a.disabled ? 'late-text' : 'soft'}>{adminState(a)}</p></div>
            {!a.disabled && <Button kind={a.reset_asked_at ? 'main' : undefined} onClick={() => ask({ title: `New password link for ${a.name}`, submit: 'Make the link', note: `Check first that ${a.name} really asked, for example by phone. The old password works until the link is used. The company gets a notice.`, fields: [], send: async () => show(await post<PasswordLink>(`/companies/${c.id}/admins/${a.id}/password-link`)) })}>New password link</Button>}</div></li>)}
            {c.grant && <li><div className="between"><div><strong>You may read this company</strong><p>{c.grant.reason}</p><p className="soft"><When prefix="Until" at={c.grant.expires_at} /></p></div><Button kind="main" busy={act.busy} onClick={() => act.run(async () => { await post('/ops/support/enter', { tenant: c.id, grant: c.grant!.id }); window.location.assign('/cases') })}>Enter to read</Button></div></li>}</ul>
        </Section>))}</>}</Region>
    </>
  )
}
