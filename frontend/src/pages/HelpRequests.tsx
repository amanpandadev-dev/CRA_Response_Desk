import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { get, post } from '../lib/api'
import { type HelpRequest, stateOf } from '../ui/asks'
import { Dex } from '../ui/dex'
import { Composer, Log, type Said, Words } from '../ui/helper'
import { Button, Empty, plain, Region, useAct, useMe, When } from '../ui/kit'

/** The development team's side of the help chat. Only chats that somebody handed over are here. */
export function HelpRequests() {
  const { tenant, chat } = useParams(), me = useMe()
  const q = useQuery({ queryKey: ['help-requests'], queryFn: () => get<HelpRequest[]>('/help/requests'), refetchInterval: 15_000 })
  return (
    <>
      <div className="head"><div><h1>Help requests</h1><p>People whose question Dex could not answer. You see their chat and nothing else of their company.</p></div></div>
      <Region q={q} what="help requests" empty={<Empty icon={<Dex size={88} mood="happy" />} title="Nobody waits for help">When somebody asks for a person in the help chat, it appears here at once.</Empty>}>{(rows) => (
        <div className={chat ? 'inbox with' : 'inbox'}>
          <ul className="asks">{rows.map((r) => { const s = stateOf(r, me.id); return (
            <li key={r.id}><Link to={`/help-requests/${r.tenant}/${r.id}`} aria-current={r.id === chat || undefined}>
              <span className="between"><strong>{r.person}</strong><When at={r.requested_at} /></span>
              <span className="soft">{r.company}, {plain(r.person_role).toLowerCase()}</span>
              <span className="last">{r.last}</span>
              <span className={s.due ? 'due' : 'soft'}>{s.text}</span>
            </Link></li>) })}</ul>
          {chat && tenant ? <One key={chat} tenant={tenant} chat={chat} /> : <div className="section pick-one"><Empty icon={<Dex size={88} />} title="Choose a request">The longest wait is at the top.</Empty></div>}
        </div>
      )}</Region>
    </>
  )
}

function One({ tenant, chat }: { tenant: string; chat: string }) {
  const at = `/help/requests/${tenant}/${chat}`, me = useMe(), act = useAct(), qc = useQueryClient()
  const q = useQuery({ queryKey: ['help-request', chat], queryFn: () => get<HelpRequest & { messages: Said[] }>(at), refetchInterval: 10_000, retry: false })
  return (
    <section className="section one" aria-label="Chat">
      <Link className="back" to="/help-requests">All requests</Link>
      <Region q={q} what="the chat">{(r) => {
        const mine = r.status === 'live' && r.agent_id === me.id
        return (
          <>
            <header><div><h2>{r.person}</h2><p className="note">{r.company}, {plain(r.person_role).toLowerCase()}. Asked for the team <When at={r.requested_at} />.</p></div>
              {mine && <div className="row"><Button busy={act.busy} onClick={() => act.run(() => post(`${at}/close`, { solved: false }), 'Chat ended.')}>End, not solved</Button><Button busy={act.busy} onClick={() => act.run(() => post(`${at}/close`, { solved: true }), 'Chat ended as solved.')}>End as solved</Button></div>}</header>
            <Log count={`${r.messages.at(-1)?.id}`}>{r.messages.map((m) => <Words key={m.id} m={m} own={m.sender === 'team'} />)}</Log>
            {r.status === 'waiting' && <div className="offer"><p>{r.person} is told your name when you join. From then on they write with you, not with Dex.</p><Button kind="main" busy={act.busy} onClick={() => act.run(() => post(`${at}/join`, {}))}>Join the chat</Button></div>}
            {r.status === 'live' && !mine && <div className="offer"><p>{r.agent_name} is in this chat.</p><Button busy={act.busy} onClick={() => act.run(() => post(`${at}/join`, { take_over: true }))}>Take it over</Button></div>}
            {mine && <><p className="soft">Do not ask for passwords or case details. To see a case, ask their admin to let you in from Settings.</p><Composer label={`Write to ${r.person}`} autoFocus send={async (body) => { await post(`${at}/reply`, { body }); await qc.invalidateQueries() }} /></>}
          </>
        )
      }}</Region>
    </section>
  )
}
