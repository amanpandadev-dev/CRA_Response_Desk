import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { get, post } from '../lib/api'
import { useAsk, useMe, useSay, words } from './kit'
import { EntriesDialog, type EntriesFile, sendEntries, sendUnits, UnitsDialog, type UnitsFile } from './units'

export interface Version { id: string; version: string; format: string | null; spec_version: string | null; component_count: number | null; skipped: number | null; without_version: number; sbom_at: string | null; uploads: number }
export interface Product { id: string; code: string; name: string; category: string; versions: Version[]; installed: { version: string; country: string; confidence: string; units: number }[] }

/** Every way in which a company admin adds data, for the pages that offer it. */
export function useAdd() {
  const me = useMe(), qc = useQueryClient(), say = useSay(), [dialog, ask] = useAsk(), [units, setUnits] = useState<UnitsFile | null>(null), [entries, setEntries] = useState<EntriesFile | null>(null)
  const products = { queryKey: ['products'], queryFn: () => get<Product[]>('/products') }
  useQuery(products) // keeps the list up to date while the page is open
  // A form that offers products opens once they are here. Opened sooner, it would offer none.
  const withProducts = (open: (p: Product[]) => void) => () => { qc.ensureQueryData(products).then(open, (e) => say(words(e), true)) }
  const codes = (l: Product[]) => l.map((p): [string, string] => [p.code, `${p.code}, ${p.name}`]), versions = (l: Product[]) => l.flatMap((p) => p.versions.map((v): [string, string] => [v.id, `${p.code} ${v.version}${v.format ? '' : ', has none yet'}`]))
  const sbom = (id: string, file: File) => { const f = new FormData(); f.set('file', file); return post(`/versions/${id}/sbom`, f) }
  const partsFile = { name: 'file', label: 'File', type: 'file' as const, accept: '.json' }, partsNote = 'CycloneDX JSON or SPDX JSON, up to 20 MB. The newest upload counts. Older ones are kept.'
  return {
    ask, dialogs: <>{dialog}{units && <UnitsDialog it={units} close={() => setUnits(null)} />}{entries && <EntriesDialog it={entries} close={() => setEntries(null)} />}</>,
    product: () => ask({ title: 'Add a product', submit: 'Add product', done: 'Product added.', fields: [{ name: 'code', label: 'Code' }, { name: 'name', label: 'Name' }, { name: 'category', label: 'Category', type: 'select', initial: 'connected_product', options: Object.entries(me.library.categories) }], send: (v) => post('/products', v) }),
    partsOf: (v: Version, p: Product) => ask({ title: `Parts list for ${p.code} ${v.version}`, submit: 'Upload', done: 'Parts list loaded.', note: partsNote, fields: [partsFile], send: (x) => sbom(v.id, x.file) }),
    parts: withProducts((l) => ask({ title: 'Upload a parts list', submit: 'Upload', done: 'Parts list loaded.', note: partsNote, fields: [{ name: 'version', label: 'Product and version', type: 'select', options: versions(l) }, partsFile], send: (v) => sbom(v.version, v.file) })),
    customer: withProducts((l) => ask({
      title: 'Add a customer record', submit: 'Add', done: 'Customer record added.', note: 'One record is one customer with one product version in one country.',
      fields: [{ name: 'id', label: 'Id', hint: 'The number of this record in your own system.' }, { name: 'customer', label: 'Customer' }, { name: 'contact', label: 'Contact', optional: true, hint: 'Used for the message to users. It never goes to the AI.' }, { name: 'country', label: 'Country', hint: 'Two letters, such as DE.' },
        { name: 'product', label: 'Product', type: 'select', options: codes(l) }, { name: 'version', label: 'Version', optional: true, hint: 'Leave it empty when it is not known.' }, { name: 'units', label: 'Units', type: 'number' },
        { name: 'confidence', label: 'How sure', type: 'radio', initial: 'likely', options: [['confirmed', 'Confirmed'], ['likely', 'Likely'], ['unknown', 'Unknown']] }],
      send: (v) => post('/data/customers', v),
    })),
    customerFile: () => ask({
      title: 'Upload customers and units', submit: 'Check the file', note: <>A CSV file, up to 5 MB. Nothing is saved until you have seen the result. <a href="/customers-and-units.csv" download>Download an example</a></>,
      fields: [{ name: 'file', label: 'File', type: 'file', accept: '.csv,text/csv', hint: 'The first line names the columns: id, product, version, customer, contact, country, units, confidence. Version, contact and confidence may be left out.' },
        { name: 'whole', label: 'What the file holds', type: 'radio', initial: 'no', options: [['no', 'Some customers. Add and update these, keep all others'], ['yes', 'Every customer. Remove the records that are not in it']] }],
      send: async (v) => { const x = { file: v.file as File, whole: v.whole === 'yes' }; setUnits({ ...x, result: await sendUnits(x, true) }) },
    }),
    vulnerability: withProducts((l) => ask({
      title: 'Add a vulnerability', submit: 'Add', done: 'Vulnerability added. It is now a signal.', note: 'It goes to your own list only, not to a public one. An analyst decides whether it becomes a case.',
      fields: [{ name: 'id', label: 'Id', hint: 'Its number in your own list, such as VL-12.' }, { name: 'title', label: 'Title' }, { name: 'cve', label: 'CVE identifier', optional: true, hint: 'Such as CVE-2021-44228.' }, { name: 'product', label: 'Product', type: 'select', optional: true, options: codes(l) }, { name: 'version', label: 'Version', optional: true },
        { name: 'component', label: 'Part', optional: true, hint: 'Such as log4j-core 2.14.1.' }, { name: 'details', label: 'What is known', type: 'textarea', optional: true }, { name: 'found_by', label: 'Found by', optional: true }, { name: 'found_on', label: 'Found on', type: 'date', optional: true }],
      send: (v) => post('/data/vulnerabilities', v),
    })),
    vulnerabilityFile: () => ask({
      title: 'Upload a vulnerability list', submit: 'Check the file', note: <>A CSV file with up to 1,000 entries. Nothing is saved until you have seen the result. <a href="/vulnerability-list.csv" download>Download an example</a></>,
      fields: [{ name: 'file', label: 'File', type: 'file', accept: '.csv,text/csv', hint: 'The first line names the columns: id, title, cve, product, version, component, details, found_by, found_on. Only id and title are needed.' }],
      send: async (v) => setEntries({ file: v.file, result: await sendEntries(v.file, true) }),
    }),
  }
}
