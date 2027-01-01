import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { get, post } from '../lib/api'
import { Button, Empty, plain, Region, Section, useAct, useAsk, useMe, When } from '../ui/kit'

export function Account() {
  const me = useMe(), [dialog, ask] = useAsk()
  return (
    <>
      {dialog}
      <div className="head"><div><h1>{me.name}</h1><p>{me.email}, {me.tenant.name}</p></div></div>
      <Section title="Access"><p>{plain(me.role)}{me.duties.length > 0 && `. Duties: ${me.duties.map(plain).join(', ').toLowerCase()}`}. An admin of your organisation can change this.</p></Section>
      <Section title="Password" note="Changing it signs you out everywhere else." side={<Button onClick={() => ask({ title: 'Change your password', submit: 'Change password', done: 'Password changed.', fields: [{ name: 'current', label: 'Current password', type: 'password' }, { name: 'new', label: 'New password', type: 'password', hint: 'At least 12 characters.' }], send: (v) => post('/me/password', v) })}>Change</Button>}>{null}</Section>
    </>
  )
}

export function Notices() {
  const q = useQuery({ queryKey: ['notices'], queryFn: () => get<{ id: string; case_id: string | null; level: string; message: string; created_at: string; read_at: string | null }[]>('/notices') }), act = useAct(), me = useMe()
  return (
    <>
      <div className="head"><div><h1>Notices</h1><p>Reminders and requests sent to you.</p></div><Button busy={act.busy} disabled={!q.data?.some((n) => !n.read_at)} onClick={() => act.run(() => post('/notices/read'))}>Mark all as read</Button></div>
      <Section title="Latest"><Region q={q} what="notices" empty={<Empty title="Nothing yet">Reminders arrive here 12, 6 and 2 hours before a deadline.</Empty>}>{(rows) => <ul className="list">{rows.map((n) => <li key={n.id}><div className="between"><span className={n.level === 'overdue' ? 'late-text' : ''} style={{ fontWeight: n.read_at ? undefined : 550 }}>{!n.read_at && <span className="sr">Unread: </span>}{n.message}</span>{n.case_id && <Link to={`/cases/${n.case_id}`}>Open the case</Link>}{n.level === 'help' && me.permissions.includes('help.answer') && <Link to="/help-requests">Open help requests</Link>}</div><span className="soft"><When at={n.created_at} /></span></li>)}</ul>}</Region></Section>
    </>
  )
}
