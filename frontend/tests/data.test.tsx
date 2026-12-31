import { renderToStaticMarkup as html } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { expect, it } from 'vitest'
import type { Me } from '../src/lib/types'
import { Cards, type Entry, EntryTable, type Fed } from '../src/pages/Data'
import { pagesFor } from '../src/ui/menu'
import { EntriesResultView } from '../src/ui/units'

const none = () => {}
const at = '2026-12-30T10:00:00Z'
const fed: Fed = {
  products: { n: 1, versions: 2, at }, parts: { n: 1, parts: 1204, missing: 1, at }, customers: { n: 3, units: 1500, countries: 1, at }, vulnerabilities: { n: 5, new: 4, in_case: 1, at }, messages: { n: 0, in_cases: 2, at: null }, public: { n: 9, exploited: 7, yours: 2, at },
  ways: { customers: [{ source: 'csv', n: 2 }, { source: 'manual', n: 1 }], vulnerabilities: [{ source: 'erp', n: 4 }, { source: 'company', n: 1 }] }, erp: { enabled: false, last: null },
}
const entry: Entry = { signal_id: 's', id: 'VL-1', title: '<b>Old part</b>', cve: null, where: null, component: null, found_by: 'Scan', found_on: '2026-12-01', details: '', source: 'company', received_at: at, status: 'new', dismissed_reason: null, added_by_name: 'Elena Conti', case_id: null, case_ref: null }

it('shows every kind of data with its count and the way it came in', () => {
  const out = html(<MemoryRouter><Cards d={fed} add={{ product: none, parts: none, customer: none, customerFile: none, vulnerability: none, vulnerabilityFile: none }} /></MemoryRouter>)
  for (const x of ['product, 2 versions', 'list, 1,204 parts', '1 version without one. The Desk cannot check it.', 'records, 1,500 units in 1 country', 'CSV file: 2, By hand: 1', 'entries, 4 new, 1 in a case', 'ERP connection: 4, Form or file: 1', 'Nothing yet', 'CISA KEV']) expect(out).toContain(x)
  expect(out.match(/<section/g)).toHaveLength(6)
})

it('lists an entry as text, with who added it and what became of it', () => {
  const show = (e: Partial<Entry>) => html(<MemoryRouter><EntryTable rows={[{ ...entry, ...e }]} /></MemoryRouter>)
  for (const x of ['&lt;b&gt;Old part', 'Added by Elena Conti', 'Found by Scan on 2026-12-01', 'No product given', '>New<']) expect(show({})).toContain(x)
  expect(show({ status: 'in_case', case_id: 'c1', case_ref: 'CRA-2026-001' })).toContain('href="/cases/c1"')
  expect(show({ status: 'dismissed', dismissed_reason: 'Not in our build' })).toContain('Not in our build')
  expect(show({ found_by: null })).toContain('Found on 2026-12-01')
})

it('says what a vulnerability file would do', () => {
  const out = html(<EntriesResultView r={{ added: 2, same: 1, with_cve: 1, titles: ['A', 'B'], refused: [{ line: 5, id: 'VL-4', why: 'No product has this code.' }], refused_count: 1, ignored: [] }} />)
  for (const x of ['A, B', 'already in your list stay as they are', '1 line will not be saved', 'VL-4']) expect(out).toContain(x)
})

it('is in the menu of the company admin only', () => {
  const pages = (permissions: string[]) => pagesFor({ role: 'x', permissions } as Me).map((p) => p.to)
  expect(pages(['data.manage', 'product.read'])).toEqual(['/data', '/products'])
  expect(pages(['product.read'])).toEqual(['/products'])
})
