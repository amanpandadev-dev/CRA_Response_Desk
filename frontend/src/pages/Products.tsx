import { useQuery } from '@tanstack/react-query'
import { Plus, RefreshCw, Upload } from 'lucide-react'
import { useState } from 'react'
import { get, post } from '../lib/api'
import { Button, count, Empty, Region, Section, useAct, useAsk, useCan, useMe, When } from '../ui/kit'
import { sendUnits, UnitsDialog, type UnitsFile } from '../ui/units'

interface Version { id: string; version: string; format: string | null; spec_version: string | null; component_count: number | null; skipped: number | null; without_version: number; sbom_at: string | null; uploads: number }
interface Product { id: string; code: string; name: string; category: string; versions: Version[]; installed: { version: string; country: string; confidence: string; units: number }[] }

export function Products() {
  const q = useQuery({ queryKey: ['products'], queryFn: () => get<Product[]>('/products') }), can = useCan(), act = useAct(), me = useMe(), [dialog, ask] = useAsk(), [parts, setParts] = useState<string | null>(null), [units, setUnits] = useState<UnitsFile | null>(null)
  const write = can('product.write')
  const upload = (v: Version, p: Product) => ask({ title: `Parts list for ${p.code} ${v.version}`, submit: 'Upload', done: 'Parts list loaded.', note: 'CycloneDX JSON or SPDX JSON, up to 20 MB. The newest upload counts. Older ones are kept.', fields: [{ name: 'file', label: 'File', type: 'file', accept: '.json' }], send: (x) => { const f = new FormData(); f.set('file', x.file); return post(`/versions/${v.id}/sbom`, f) } })
  const customers = () => ask({
    title: 'Upload customers and units', submit: 'Check the file', note: <>A CSV file, up to 5 MB. Nothing is saved until you have seen the result. <a href="/customers-and-units.csv" download>Download an example</a></>,
    fields: [{ name: 'file', label: 'File', type: 'file', accept: '.csv,text/csv', hint: 'The first line names the columns: id, product, version, customer, contact, country, units, confidence. Version, contact and confidence may be left out.' },
      { name: 'whole', label: 'What the file holds', type: 'radio', initial: 'no', options: [['no', 'Some customers. Add and update these, keep all others'], ['yes', 'Every customer. Remove the records that are not in it']] }],
    send: async (v) => { const x = { file: v.file as File, whole: v.whole === 'yes' }; setUnits({ ...x, result: await sendUnits(x, true) }) },
  })
  return (
    <>
      {dialog}{units && <UnitsDialog it={units} close={() => setUnits(null)} />}
      <div className="head"><div><h1>Products</h1><p>What you ship, what is inside it and where it runs. A version without a parts list cannot be checked.</p></div>
        {write && <div className="row"><Button onClick={customers}><Upload className="i" aria-hidden />Upload customers and units</Button><Button busy={act.busy} onClick={() => act.run(() => post('/installed-base/sync'), 'The ERP was read.')}>{!act.busy && <RefreshCw className="i" aria-hidden />}Read from the ERP</Button><Button kind="main" onClick={() => ask({ title: 'Add a product', submit: 'Add product', done: 'Product added.', fields: [{ name: 'code', label: 'Code' }, { name: 'name', label: 'Name' }, { name: 'category', label: 'Category', type: 'select', initial: 'connected_product', options: Object.entries(me.library.categories) }], send: (v) => post('/products', v) })}><Plus className="i" aria-hidden />Add a product</Button></div>}</div>
      <Region q={q} what="products" empty={<Empty title="No products yet">{write ? 'Add the first one to start matching.' : 'A tenant admin adds products.'}</Empty>}>{(rows) => <>{rows.map((p) => (
        <Section key={p.id} mark={p.versions.length > 0 && p.versions.every((v) => v.format) ? 'done' : 'late'} title={`${p.code}, ${p.name}`} note={`${p.versions.every((v) => v.format) ? '' : `${count(p.versions.filter((v) => !v.format).length, 'version')} cannot be checked until a parts list is uploaded. `}${me.library.categories[p.category]}. ${count(p.installed.reduce((n, u) => n + u.units, 0), 'unit')} installed in ${count(new Set(p.installed.map((u) => u.country)).size, 'country', 'countries')}.`} side={write && <Button onClick={() => ask({ title: `Add a version of ${p.code}`, submit: 'Add version', done: 'Version added.', fields: [{ name: 'version', label: 'Version' }], send: (v) => post(`/products/${p.id}/versions`, v) })}>Add version</Button>}>
          <div className="scroll"><table><thead><tr><th>Version</th><th>Parts list</th><th className="num">Parts</th><th className="num">Units</th><th><span className="sr">Actions</span></th></tr></thead><tbody>{p.versions.map((v) => (
            <tr key={v.id}><td><strong>{v.version}</strong></td><td>{v.format ? <>{v.format === 'cyclonedx' ? 'CycloneDX' : v.format === 'spdx' ? 'SPDX' : v.format} {v.spec_version}, <When at={v.sbom_at!} />{v.without_version > 0 && <span className="soft">, {count(v.without_version, 'part')} without a version</span>}</> : <span className="late-text">Missing</span>}</td>
              <td className="num">{v.component_count ?? ''}</td><td className="num">{p.installed.filter((u) => u.version === v.version).reduce((n, u) => n + u.units, 0).toLocaleString('en-GB')}</td><td className="num"><div className="row" style={{ justifyContent: 'flex-end', flexWrap: 'nowrap' }}>{v.format && <Button kind="plain" aria-expanded={parts === v.id} onClick={() => setParts(parts === v.id ? null : v.id)}>{parts === v.id ? 'Hide parts' : 'Show parts'}</Button>}{write && <Button onClick={() => upload(v, p)}>{v.format ? 'Replace' : 'Upload'}</Button>}</div></td></tr>))}</tbody></table></div>
          {p.installed.some((u) => u.version === 'unknown') && <p className="hint">{count(p.installed.filter((u) => u.version === 'unknown').reduce((n, u) => n + u.units, 0), 'unit')} with no version on record.</p>}
          {p.versions.some((v) => v.id === parts) && <Parts id={parts!} />}
        </Section>))}</>}</Region>
    </>
  )
}

function Parts({ id }: { id: string }) {
  const [text, setText] = useState('')
  const q = useQuery({ queryKey: ['parts', id, text], queryFn: () => get<{ name: string; version: string | null; ecosystem: string | null; licence: string | null }[]>(`/versions/${id}/parts?q=${encodeURIComponent(text)}`), placeholderData: (old) => old })
  return <div style={{ marginTop: 16 }}><input aria-label="Find a part" placeholder="Find a part" value={text} onChange={(e) => setText(e.target.value)} style={{ maxWidth: 320, marginBottom: 8 }} /><Region q={q} what="parts" empty={<Empty title="No part with that name" />}>{(rows) => <div className="scroll"><table><thead><tr><th>Part</th><th>Version</th><th>Source</th><th>Licence</th></tr></thead><tbody>{rows.map((r, i) => <tr key={i}><td style={{ overflowWrap: 'anywhere' }}>{r.name}</td><td>{r.version ?? <span className="late-text">Missing</span>}</td><td>{r.ecosystem}</td><td>{r.licence}</td></tr>)}</tbody></table></div>}</Region></div>
}
