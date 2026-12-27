import { Cpu, ListChecks, Lock, User } from 'lucide-react'
import type { ReactNode } from 'react'
import { Bars } from '../ui/clock'
import { By, Dot, type Mark } from '../ui/kit'

/** Small, still pieces of the real screens, filled with the fictional demo companies. The page before sign-in shows them. */
const Panel = ({ title, side, children }: { title: string; side?: ReactNode; children: ReactNode }) => <div className="demo"><header><strong>{title}</strong>{side}</header>{children}</div>

const WAY: [string, string, Mark][] = [['Affected product', 'RX-100', 'done'], ['Classification', 'Exploited vulnerability', 'done'], ['Awareness', 'Sun 02:14', 'done'], ['Early warning', 'Draft, 9 h left', 'now'], ['72-hour notification', '57 h left', 'open'], ['Final report', 'After the fix', 'open']]
const Way = () => (
  <Panel title="Unknown admin login on RX-100" side={<span className="soft">9 h left</span>}>
    <Bars n={72} on={57} />
    <ol className="way">{WAY.map(([k, v, is]) => <li key={k} className={is}><Dot is={is} /><span>{k}</span><span>{v}</span></li>)}</ol>
  </Panel>
)

const Voices = () => (
  <Panel title="Is log4j-core 2.14.1 in our products?" side={<span className="soft">3 answers</span>}>
    <ul className="says">
      <li><By who="rule" /><p>RX-100 version 4.2 lists exactly this part and version.</p></li>
      <li><By who="ai" /><p>RX-200 lists a part with a similar name. This could be the same one.</p></li>
      <li><By who="person">Lena Vogt</By><p>Confirms RX-100. Rejects RX-200, because the name belongs to another part.</p></li>
    </ul>
    <footer><span>In the report</span><strong>RX-100, version 4.2</strong></footer>
  </Panel>
)

const HANDS: [string, string, string][] = [['Prepared', 'Lena Vogt', 'Sun 17:40'], ['Approved', 'Marta Klein', 'Sun 18:05'], ['Filed with ENISA by hand', 'Marta Klein', 'Sun 18:30']]
const Hands = () => (
  <Panel title="Early warning, RX-100" side={<span className="shutlock"><Lock aria-hidden />Text locked</span>}>
    <blockquote>An unknown admin login on RX-100 routers shows that a known flaw is being exploited. Version 4.2 is affected.</blockquote>
    <dl className="hands">{HANDS.map(([what, who, when]) => <div key={what}><dt>{what}</dt><dd>{who}</dd><dd className="m">{when}</dd></div>)}</dl>
    <footer><span>Receipt number</span><strong className="m">SRP-SYN-0001</strong></footer>
  </Panel>
)

const CHAIN: ['person' | 'ai' | 'rule', string, string, string][] = [['rule', 'Match found', 'Rule', '5b1e'], ['person', 'Match confirmed', 'Lena Vogt', '9f2c'], ['ai', 'Draft written', 'AI step', 'e310'], ['person', 'Report approved', 'Marta Klein', '41ab'], ['person', 'Receipt saved', 'Marta Klein', 'c07e']]
const Chain = () => (
  <Panel title="Ledger" side={<span className="soft">5 entries, intact</span>}>
    <ol className="chain">{CHAIN.map(([k, what, who, hash], i) => { const Icon = { ai: Cpu, rule: ListChecks, person: User }[k]; return <li key={hash}><span className={`node ${k}`}><Icon aria-hidden /></span><span>{what}<small>{who}</small></span><span className="m">{i ? `${CHAIN[i - 1][3]} → ` : ''}{hash}</span></li> })}</ol>
  </Panel>
)

export const STEPS: { title: string; text: string; you: string; desk: string; alt: string; demo: ReactNode }[] = [
  { title: 'Follow the marked step', text: 'Open a case from a message and confirm the product. From then on, one step is always marked as next.', you: 'Do the marked step.', desk: 'Counts the hours and drafts the wording.', alt: 'A case with its steps: product, classification and awareness are done, the early warning is next with 9 hours left.', demo: <Way /> },
  { title: 'The colour tells you who said it', text: 'A dashed label is a fixed rule. Blue is the AI, and only a suggestion. Cream is a person who decided.', you: 'Confirm or reject, and say why.', desk: 'Compares every parts list by exact version first.', alt: 'A rule finds an exact match, the AI suggests a similar one, and a person confirms the first and rejects the second.', demo: <Voices /> },
  { title: 'Two people, then a filing by hand', text: 'Whoever prepares a report cannot approve it. A named representative then files it with ENISA.', you: 'Prepare or approve, never both.', desk: 'Locks the approved text and keeps the receipt.', alt: 'An early warning prepared by one person, approved by another, filed by hand, with its receipt number.', demo: <Hands /> },
  { title: 'Every action leaves proof', text: 'Each entry is sealed with the one before it, so a later change shows.', you: 'Export a whole case for an audit.', desk: 'Writes a signed checkpoint every night.', alt: 'Five ledger entries, each carrying the seal of the one before.', demo: <Chain /> },
]

export const LIMITS: [string, string, ReactNode][] = [
  ['It never files a report', 'A named person enters it on the ENISA platform and saves the receipt here.', <div key="a" className="bit"><span>Filed by hand</span><strong>Marta Klein</strong><span className="m">SRP-SYN-0001</span></div>],
  ['It never depends on the AI', 'Switch the AI off, and clocks, rules and approvals go on. People write the wording.', <div key="b" className="bit"><span>Use AI</span><span className="switch"><i /></span><span>Clocks</span><Bars n={36} on={22} /></div>],
  ['It never shares what it learns', 'A correction made in your company improves the Desk for your company only.', <div key="c" className="bit"><span>Correction</span><strong>In use at Acme</strong><span>Other companies</span><strong>Not visible</strong></div>],
]
