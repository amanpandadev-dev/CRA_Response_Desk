import { describe, expect, it } from 'vitest'
import type { CaseRow } from '../src/lib/types'
import { nowStep, steps } from '../src/ui/path'

const row = (over: Partial<CaseRow>): CaseRow => ({ id: 'x', ref: 'CRA-1', title: 't', kind: 'vulnerability', status: 'open', version: 1, cve: null, csirt_country: null, opened_at: '', closed_at: null, assignee: null, confirmed_products: 1, open_matches: 0, rejected_matches: 0, updates: {},
  aware: true, aware_at: '2026-12-27T12:00:00Z', awareness_pending: false, reports: {}, clocks: [], products: ['RX-100'], open_differences: 0, cost_usd: 0, next: { who: 'analyst', text: '', tab: 'overview' }, due_at: null, ...over })

describe('the marked step', () => {
  it('asks for the CSIRT before the early warning', () => {
    expect(nowStep(row({}))).toBe('csirt')
    expect(nowStep(row({ csirt_country: 'DE', next: { who: 'analyst', text: '', tab: 'early_warning' } }))).toBe('early_warning')
  })
  it('says when no product is left', () => {
    expect(steps(row({ confirmed_products: 0, products: [], rejected_matches: 2 }))[0].note).toBe('None left after your decisions')
  })
})

describe('a product nobody has decided on', () => {
  it('keeps the first step from looking done', () => {
    const s = steps(row({ open_matches: 2, csirt_country: 'DE', next: { who: 'analyst', text: '', tab: 'early_warning' } }))[0]
    expect(s.is).toBe('late')
    expect(s.note).toBe('RX-100. 2 matches still to decide')
  })
})
