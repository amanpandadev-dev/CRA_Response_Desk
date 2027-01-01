import { useQuery } from '@tanstack/react-query'
import { download, get } from '../lib/api'
import type { Case } from '../lib/types'
import { Button, Empty, money, plain, Region, Section, useAct, useCan, useMe } from '../ui/kit'
import { Entries, type Entry } from './Ledger'

const STEP: Record<string, string> = { match: 'Match parts', investigate: 'Investigate', draft: 'Draft', check: 'Check', help: 'Help chat' }

export function Proof({ c }: { c: Case }) {
  const can = useCan(), act = useAct(), me = useMe()
  const q = useQuery({ queryKey: ['case-ledger', c.id], queryFn: () => get<Entry[]>(`/cases/${c.id}/ledger`), enabled: can('ledger.read') })
  return (
    <>
      {can('evidence.export') && <Section title="Evidence pack" note="One file with the facts, every report and approval, receipts, AI calls and the ledger entries of this case."><Button kind="main" busy={act.busy} onClick={() => act.run(() => download(`/cases/${c.id}/evidence-pack`), 'Evidence pack downloaded.')}>Download</Button></Section>}
      <Section title="AI use on this case" note={me.ai_provider === 'offline' ? 'These steps ran on built-in rules, so they used no tokens and cost nothing.' : 'Priced from the token counts the provider reports.'}>
        {c.ai_cost.length === 0 ? <p className="soft">None.</p> : <div className="scroll"><table><thead><tr><th>Step</th><th>Report</th><th className="num">Calls</th><th className="num">Not usable</th><th className="num">Tokens in</th><th className="num">Tokens out</th><th className="num">Cost</th></tr></thead><tbody>
          {c.ai_cost.map((a) => <tr key={a.step + a.stage}><td>{STEP[a.step] ?? a.step}</td><td>{a.stage ? plain(a.stage) : 'Whole case'}</td><td className="num">{a.calls}</td><td className="num">{a.failed}</td><td className="num">{a.tokens_in.toLocaleString('en-GB')}</td><td className="num">{a.tokens_out.toLocaleString('en-GB')}</td><td className="num">{money(a.cost_usd)}</td></tr>)}
          <tr><td><strong>Total</strong></td><td /><td className="num">{c.ai_cost.reduce((n, a) => n + a.calls, 0)}</td><td /><td /><td /><td className="num"><strong>{money(c.cost_usd)}</strong></td></tr></tbody></table></div>}
      </Section>
      <Section title="Ledger" note="Every action on this case, newest first. Entries cannot be changed.">
        {can('ledger.read') ? <Region q={q} what="the ledger" empty={<Empty title="No entries" />}>{(rows) => <Entries rows={rows} />}</Region> : <p className="soft">Approvers, admins and auditors can read the ledger.</p>}
      </Section>
    </>
  )
}
