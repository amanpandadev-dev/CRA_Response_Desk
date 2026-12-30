import { renderToStaticMarkup as html } from 'react-dom/server'
import { expect, it } from 'vitest'
import { saves, type UnitsResult, UnitsResultView } from '../src/ui/units'

const r: UnitsResult = { added: 2, changed: 0, same: 0, removed: 0, refused: [{ line: 4, id: 'N-3', why: 'No product has this code.' }], refused_count: 1, no_version: 1, units: 10, countries: ['PL'], customers: ['<b>New</b>'], ignored: ['region'] }

it('shows what a file would do, with the lines that are refused', () => {
  const out = html(<UnitsResultView r={r} />)
  for (const x of ['1 line will not be saved', 'No product has this code.', '1 record without a version', 'region', '&lt;b&gt;New']) expect(out).toContain(x)
  expect(saves(r)).toBe(2)
  expect(saves({ ...r, added: 0 })).toBe(0)
  expect(saves({ ...r, added: 0, removed: 3 })).toBe(3)
})
