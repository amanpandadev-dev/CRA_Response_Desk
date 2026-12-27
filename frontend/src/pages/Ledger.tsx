import { useInfiniteQuery } from '@tanstack/react-query'
import { Cpu, ListChecks, ShieldCheck, User } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { get } from '../lib/api'
import { Button, Empty, Failed, Loading, plain, Section, useSay, When } from '../ui/kit'

export interface Entry { seq: number; at: string; actor: string; role: string; action: string; object_type: string; object_id: string; case_id?: string | null; ref?: string | null; payload: string; hash: string }
interface Check { ok: boolean; entries: number; ai_calls: number; problems: { seq: number | null; problem: string }[]; checkpoint: { seq: number; at: string; matches: boolean } | null }

const KIND: Record<string, string> = { ai: 'AI', auth: 'Sign-in' }
const action = (a: string) => { const [k, ...rest] = a.split('.'); return `${KIND[k] ?? plain(k)}: ${plain(rest.join(' ')).toLowerCase()}` }

export function Ledger() {
  const [params, setParams] = useSearchParams(), kind = params.get('action') ?? '', say = useSay()
  const q = useInfiniteQuery({ queryKey: ['ledger', kind], initialPageParam: 0, queryFn: ({ pageParam }) => get<Entry[]>(`/ledger?action=${encodeURIComponent(kind)}${pageParam ? `&before=${pageParam}` : ''}`), getNextPageParam: (last) => (last.length === 100 ? last[99].seq : undefined) })
  const [check, setCheck] = useState<Check | null>(null), [busy, setBusy] = useState(false)
  async function verify() {
    setBusy(true)
    try { setCheck(await get<Check>('/ledger/verify')) } catch (e) { say((e as Error).message, true) } finally { setBusy(false) }
  }
  return (
    <>
      <div className="head"><div><h1>Ledger</h1><p>Who did what, and when. Each entry carries a hash of the one before it, so a later change shows.</p></div><Button kind="main" busy={busy} onClick={verify}>{!busy && <ShieldCheck className="i" aria-hidden />}Verify now</Button></div>
      {check && <Section mark={check.ok ? 'done' : 'late'} title={check.ok ? 'The ledger is intact' : 'The ledger does not verify'}><p className={check.ok ? '' : 'late-text'}>{check.ok ? `${check.entries.toLocaleString('en-GB')} entries and ${check.ai_calls.toLocaleString('en-GB')} stored AI calls match their hashes.` : 'Treat this as a security incident and keep the database as it is.'}</p>
        <p className="soft">{check.checkpoint ? <>Compared with the signed checkpoint of <When at={check.checkpoint.at} />, entry {check.checkpoint.seq}, which is kept outside the database.</> : 'There is no checkpoint yet. One is written every night.'}</p>{check.problems.length > 0 && <ul>{check.problems.map((p, i) => <li key={i}>{p.seq && `Entry ${p.seq}: `}{p.problem}</li>)}</ul>}</Section>}
      <Section title="Entries" side={<select aria-label="Show" style={{ width: 200 }} value={kind} onChange={(e) => setParams(e.target.value ? { action: e.target.value } : {})}><option value="">Everything</option>{['auth', 'case', 'match', 'fact', 'awareness', 'report', 'ai', 'learning', 'ticket', 'user', 'settings', 'support', 'clock'].map((a) => <option key={a} value={a}>{KIND[a] ?? plain(a)}</option>)}</select>}>
        {q.isPending ? <Loading what="the ledger" /> : !q.data ? <Failed error={q.error} retry={() => q.refetch()} /> : q.data.pages[0].length === 0 ? <Empty title="No entries of this kind" /> : <><Entries rows={q.data.pages.flat()} cases />{q.hasNextPage && <Button busy={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>Show older entries</Button>}</>}
      </Section>
    </>
  )
}

export function Entries({ rows, cases = false }: { rows: Entry[]; cases?: boolean }) {
  return (
    <ol className="trail">{rows.map((e) => {
      const who = e.role === 'ai' ? 'ai' : ['system', 'rule', 'clock'].includes(e.role) ? 'rule' : 'person', Icon = { ai: Cpu, rule: ListChecks, person: User }[who]
      return (
        <li key={e.seq}><span className={`node ${who}`}><Icon aria-hidden /></span>
          <div><div className="line"><details><summary>{action(e.action)}</summary><Detail raw={e.payload} /><p className="hash soft">{e.hash}</p></details><span className="m">{e.seq}, <When at={e.at} /></span></div>
            <p className="soft">{e.actor}, {e.role === 'ai' ? 'AI step' : plain(e.role).toLowerCase()}{cases && e.case_id && <>, <Link to={`/cases/${e.case_id}`}>{e.ref}</Link></>}</p></div></li>)
    })}</ol>
  )
}

function Detail({ raw }: { raw: string }) {
  let d: Record<string, unknown> = {}
  try { d = JSON.parse(raw) } catch { return <p>{raw}</p> }
  const rows = Object.entries(d).filter(([, v]) => v !== null && v !== '')
  return rows.length ? <dl>{rows.map(([k, v]) => <div key={k} style={{ display: 'contents' }}><dt className="soft">{plain(k)}</dt><dd>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</dd></div>)}</dl> : null
}
