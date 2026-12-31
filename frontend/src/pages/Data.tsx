import { useQuery } from '@tanstack/react-query'
import { Boxes, Building2, ClipboardList, Globe, type LucideIcon, MessageSquare, Package, Plus, RefreshCw, Upload } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { Link, Navigate, NavLink, Route, Routes } from 'react-router-dom'
import { get, post } from '../lib/api'
import { useAdd } from '../ui/add'
import { Button, count, Empty, plain, Region, Section, useAct, When } from '../ui/kit'
import { type ErpRun, news } from './Admin'

type Way = { source: string; n: number }
export interface Fed {
  products: { n: number; versions: number; at: string | null }; parts: { n: number; parts: number; missing: number; at: string | null }; customers: { n: number; units: number; countries: number; at: string | null }
  vulnerabilities: { n: number; new: number; in_case: number; at: string | null }; messages: { n: number; in_cases: number; at: string | null }; public: { n: number; exploited: number; yours: number; at: string | null }
  ways: { customers: Way[]; vulnerabilities: Way[] }; erp: { enabled: boolean; last: ErpRun | null }
}
export interface Entry { signal_id: string; id: string; title: string; cve: string | null; where: string | null; component: string | null; found_by: string | null; found_on: string | null; details: string; source: string; received_at: string; status: 'new' | 'in_case' | 'dismissed'; dismissed_reason: string | null; added_by_name: string | null; case_id: string | null; case_ref: string | null }
interface Customer { id: string; customer: string; contact: string | null; country: string; product: string; version: string | null; units: number; confidence: string; source: string; updated_at: string }

const WAY: Record<string, string> = { supabase: 'ERP connection', erp: 'ERP connection', csv: 'CSV file', manual: 'By hand', company: 'Form or file', 'erp-simulated': 'Sample ERP file' }
const ways = (w: Way[]) => w.map((x) => `${WAY[x.source] ?? plain(x.source)}: ${x.n.toLocaleString('en-GB')}`).join(', ')
type Add = ReturnType<typeof useAdd>

/** Everything the company feeds the Desk with: what it is, how it comes in, and what is here now. */
export function Data() {
  const add = useAdd()
  return (
    <>
      {add.dialogs}
      <div className="head"><div><h1>Data</h1><p>Everything the Desk works with: what it is, how it comes in and what is here now. Only admins see this page.</p></div></div>
      <nav className="tabs" aria-label="Data"><NavLink to="/data" end>Overview</NavLink><NavLink to="/data/vulnerabilities">Vulnerabilities</NavLink><NavLink to="/data/customers">Customers and units</NavLink></nav>
      <Routes>
        <Route index element={<Overview add={add} />} />
        <Route path="vulnerabilities" element={<Vulnerabilities add={add} />} />
        <Route path="customers" element={<Customers add={add} />} />
        <Route path="*" element={<Navigate to="/data" replace />} />
      </Routes>
    </>
  )
}

function Overview({ add }: { add: Add }) {
  const q = useQuery({ queryKey: ['data'], queryFn: () => get<Fed>('/data') }), act = useAct()
  return (
    <Region q={q} what="your data">{(d) => (
      <>
        <Section title="ERP connection" side={d.erp.enabled ? <Button busy={act.busy} onClick={() => act.run(() => post('/installed-base/sync'), 'The ERP was read.')}>{!act.busy && <RefreshCw className="i" aria-hidden />}Read now</Button> : <Link className="button" to="/admin">Set it up</Link>}
          note={d.erp.enabled ? 'On. The Desk reads products, parts lists, customers and your vulnerability list every five minutes.' : 'Off. With it, products, parts lists, customers and your vulnerability list come in by themselves.'}>
          {d.erp.enabled && d.erp.last && <p className={d.erp.last.ok ? 'soft' : 'late-text'}><When prefix="Last read" at={d.erp.last.at} />. {d.erp.last.ok ? news(d.erp.last.new ?? {}) : d.erp.last.message}</p>}
        </Section>
        <Cards d={d} add={add} />
      </>)}
    </Region>
  )
}

export function Cards({ d, add }: { d: Fed; add: Pick<Add, 'product' | 'parts' | 'customer' | 'customerFile' | 'vulnerability' | 'vulnerabilityFile'> }) {
  return (
    <div className="feed">
      <Card icon={Package} title="Products and versions" n={d.products.n} unit={`${d.products.n === 1 ? 'product' : 'products'}, ${count(d.products.versions, 'version')}`} at={d.products.at}
        holds="Code, name, category and every version you ship." comes="By hand or from the ERP." used="A case names the versions that are affected."
        act={<><Button onClick={add.product}><Plus className="i" aria-hidden />Add a product</Button><Link className="button" to="/products">See all</Link></>} />
      <Card icon={Boxes} title="Parts lists (SBOM)" n={d.parts.n} unit={`${d.parts.n === 1 ? 'list' : 'lists'}, ${count(d.parts.parts, 'part')}`} at={d.parts.at} late={d.parts.missing > 0 && `${count(d.parts.missing, 'version')} without one. The Desk cannot check ${d.parts.missing === 1 ? 'it' : 'them'}.`}
        holds="Every software part inside a version. CycloneDX or SPDX, as a JSON file." comes="One file for each version, or from the ERP." used="Finding out which versions contain a vulnerable part."
        act={<><Button onClick={add.parts}><Upload className="i" aria-hidden />Upload a parts list</Button><Link className="button" to="/products">See all</Link></>} />
      <Card icon={Building2} title="Customers and units" n={d.customers.n} unit={`${d.customers.n === 1 ? 'record' : 'records'}, ${count(d.customers.units, 'unit')} in ${count(d.customers.countries, 'country', 'countries')}`} at={d.customers.at} from={ways(d.ways.customers)}
        holds="Customer, contact, country, product, version and number of units." comes="By hand, as a CSV file or from the ERP." used="Countries and numbers in the reports. Names and contacts never go to the AI."
        act={<><Button onClick={add.customer}><Plus className="i" aria-hidden />Add one</Button><Button onClick={add.customerFile}><Upload className="i" aria-hidden />Upload a file</Button><Link className="button" to="/data/customers">See all</Link></>} />
      <Card icon={ClipboardList} title="Your vulnerability list" n={d.vulnerabilities.n} unit={`${d.vulnerabilities.n === 1 ? 'entry' : 'entries'}, ${d.vulnerabilities.new} new, ${d.vulnerabilities.in_case} in a case`} at={d.vulnerabilities.at} from={ways(d.ways.vulnerabilities)}
        holds="Title, CVE, product, part, who found it and when." comes="By hand, as a CSV file or from the ERP." used="Each entry becomes a signal. An analyst decides which become a case."
        act={<><Button onClick={add.vulnerability}><Plus className="i" aria-hidden />Add one</Button><Button onClick={add.vulnerabilityFile}><Upload className="i" aria-hidden />Upload a file</Button><Link className="button" to="/data/vulnerabilities">See all</Link></>} />
      <Card icon={MessageSquare} title="Messages and tickets" n={d.messages.n} unit={`${d.messages.n === 1 ? 'message' : 'messages'}, ${count(d.messages.in_cases, 'more source')} inside cases`} at={d.messages.at}
        holds="Support tickets, customer messages, threat notes and engineering reports." comes="An analyst enters them." used="Evidence in a case."
        act={<Link className="button" to="/signals">See all signals</Link>} />
      <Card icon={Globe} title="Public vulnerability lists" n={d.public.n} unit={`${d.public.n === 1 ? 'entry' : 'entries'}, ${d.public.exploited.toLocaleString('en-GB')} known to be exploited`} at={d.public.at}
        holds="CISA KEV, ENISA EUVD and the GitHub Advisory Database." comes="The Desk reads them by itself, every six hours." used={`Compared with your parts lists. A hit becomes a signal, ${d.public.yours} so far.`}
        act={<Link className="button" to="/signals">See all signals</Link>} />
    </div>
  )
}

function Card({ icon: Icon, title, n, unit, at, late, from, holds, comes, used, act }: { icon: LucideIcon; title: string; n: number; unit: string; at: string | null; late?: string | false; from?: string; holds: string; comes: string; used: string; act: ReactNode }) {
  return (
    <section className="section" aria-label={title}>
      <h2><Icon className="i" aria-hidden />{title}</h2>
      <p className="reading m">{n.toLocaleString('en-GB')}<small>{unit}</small></p>
      {late && <p className="late-text">{late}</p>}
      <dl>{[['Holds', holds], ['Comes in', <>{comes}{from && <span className="soft"> Now: {from}.</span>}</>], ['Used for', used], ['Last change', at ? <When at={at} /> : 'Nothing yet']].map(([k, v]) => <div key={k as string}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <div className="row">{act}</div>
    </section>
  )
}

function useFind<T>(path: string) {
  const [text, setText] = useState(''), q = useQuery({ queryKey: ['data', path, text], queryFn: () => get<{ total: number; rows: T[] }>(`/data/${path}?q=${encodeURIComponent(text)}`), placeholderData: (old) => old })
  return { q, text, field: (label: string) => <input aria-label={label} placeholder={label} value={text} onChange={(e) => setText(e.target.value)} style={{ maxWidth: 320, marginBottom: 8 }} /> }
}
const more = (d: { total: number; rows: unknown[] }) => d.total > d.rows.length && <p className="hint">The first {d.rows.length} of {d.total.toLocaleString('en-GB')} are shown. Search to find the others.</p>

function Vulnerabilities({ add }: { add: Add }) {
  const { q, text, field } = useFind<Entry>('vulnerabilities')
  return (
    <Section title="Your vulnerability list" note="Each entry is also a signal. An analyst opens a case from it, or dismisses it with a reason." side={<><Button onClick={add.vulnerabilityFile}><Upload className="i" aria-hidden />Upload a file</Button><Button kind="main" onClick={add.vulnerability}><Plus className="i" aria-hidden />Add a vulnerability</Button></>}>
      {field('Find a vulnerability')}
      <Region q={q} what="your vulnerability list">{(d) => d.rows.length === 0 ? <Empty title={text ? 'No entry with these words' : 'Your list is empty'}>{!text && 'Add the first entry, upload a file or connect your ERP.'}</Empty> : <><EntryTable rows={d.rows} />{more(d)}</>}</Region>
    </Section>
  )
}

export function EntryTable({ rows }: { rows: Entry[] }) {
  return (
    <div className="scroll"><table className="fold"><thead><tr><th>Id</th><th>Vulnerability</th><th>Product and part</th><th>Came in</th><th>State</th></tr></thead><tbody>{rows.map((r) => (
      <tr key={r.signal_id}><td style={{ whiteSpace: 'nowrap' }}>{r.id}</td>
        <td><strong>{r.title}</strong>{r.cve && <><br />{r.cve}</>}{(r.details || r.found_by || r.found_on) && <details><summary className="soft">Details</summary>{r.details && <p className="quote">{r.details}</p>}<p className="soft">{r.found_by && `Found by ${r.found_by}`}{r.found_on && `${r.found_by ? ' on' : 'Found on'} ${r.found_on}`}</p></details>}</td>
        <td>{r.where ?? <span className="soft">No product given</span>}{r.component && <><br /><span className="soft">{r.component}</span></>}</td>
        <td>{r.source === 'erp' ? 'ERP connection' : r.added_by_name ? `Added by ${r.added_by_name}` : 'Form or file'}<br /><span className="soft"><When at={r.received_at} /></span></td>
        <td>{r.case_id ? <Link style={{ whiteSpace: 'nowrap' }} to={`/cases/${r.case_id}`}>{r.case_ref}</Link> : r.status === 'dismissed' ? <>Dismissed<br /><span className="soft">{r.dismissed_reason}</span></> : 'New'}</td></tr>))}</tbody></table></div>
  )
}

function Customers({ add }: { add: Add }) {
  const { q, text, field } = useFind<Customer>('customers')
  return (
    <Section title="Customers and units" note="Reports use the countries and numbers. Names and contacts never go to the AI, to auditors or to support." side={<><Button onClick={add.customerFile}><Upload className="i" aria-hidden />Upload a file</Button><Button kind="main" onClick={add.customer}><Plus className="i" aria-hidden />Add a customer record</Button></>}>
      {field('Find a customer or product')}
      <Region q={q} what="customers">{(d) => d.rows.length === 0 ? <Empty title={text ? 'No record with these words' : 'No customers yet'}>{!text && 'Add the first record, upload a file or connect your ERP.'}</Empty> : <>
        <div className="scroll"><table className="fold"><thead><tr><th>Id</th><th>Customer</th><th>Country</th><th>Product</th><th className="num">Units</th><th>Came in</th></tr></thead><tbody>{d.rows.map((r) => (
          <tr key={`${r.source}:${r.id}`}><td style={{ whiteSpace: 'nowrap' }}>{r.id}</td><td><strong>{r.customer}</strong>{r.contact && <><br /><span className="soft">{r.contact}</span></>}</td><td>{r.country}</td><td>{r.product} {r.version ?? <span className="soft">unknown version</span>}</td>
            <td className="num">{r.units.toLocaleString('en-GB')}</td><td>{WAY[r.source] ?? plain(r.source)}, {r.confidence}<br /><span className="soft"><When at={r.updated_at} /></span></td></tr>))}</tbody></table></div>{more(d)}</>}</Region>
    </Section>
  )
}
