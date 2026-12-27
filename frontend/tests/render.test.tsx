import { renderToStaticMarkup as html } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Clock } from '../src/lib/types'
import { Marked } from '../src/pages/CaseEvidence'
import { clockWords, nextClock, Rail } from '../src/ui/clock'
import { count, plain } from '../src/ui/kit'

const clock = (over: Partial<Clock> = {}): Clock => ({ stage: 'early_warning', starts_at: '2026-12-27T12:00:00Z', due_at: '2026-12-28T12:00:00Z', state: 'running', met_at: null, ...over })

describe('source texts', () => {
  it('shows hostile text as text', () => {
    const out = html(<Marked text={'<img src=x onerror=alert(1)> hello'} quotes={['<img src=x']} />)
    expect(out).not.toContain('<img')
    expect(out).toContain('<mark>&lt;img src=x</mark>')
  })
  it('marks exact quotes once and ignores ones that are not there', () => {
    const out = html(<Marked text="one two three two" quotes={['two', 'four', 'two three']} />)
    expect(out.replace(/<[^>]+>/g, '')).toBe('one two three two')
    expect(out.match(/<mark>/g)).toHaveLength(1)
  })
})

describe('clocks', () => {
  const t = Date.parse('2026-12-28T11:00:00Z')
  it('puts the state in words', () => {
    expect(clockWords(clock(), t)).toBe('1 h left')
    expect(clockWords(clock({ state: 'overdue' }), t + 2 * 3_600_000)).toBe('1 h late')
    expect(clockWords(clock({ state: 'met' }), t)).toBe('Filed in time')
    expect(clockWords(clock({ state: 'met_late' }), t)).toBe('Filed late')
    expect(clockWords(clock({ state: 'stopped' }), t)).toBe('Stopped')
  })
  it('picks the first deadline that still runs', () => {
    expect(nextClock({ clocks: [clock({ state: 'met' }), clock({ stage: 'notification', state: 'overdue' })] })?.stage).toBe('notification')
    expect(nextClock({ clocks: [clock({ state: 'met' })] })).toBeUndefined()
  })
  it('says so when no clock runs, and gives the picture a text', () => {
    expect(html(<Rail c={{ clocks: [], aware_at: null, status: 'open' }} />)).toContain('No clock yet')
    expect(html(<Rail c={{ clocks: [clock({ state: 'met', met_at: '2026-12-27T13:00:00Z' })], aware_at: '2026-12-27T12:00:00Z', status: 'open' }} />)).toContain('Early warning: Filed in time')
  })
})

it('counts and words', () => {
  expect(count(1, 'field')).toBe('1 field')
  expect(count(2, 'country', 'countries')).toBe('2 countries')
  expect(plain('tenant_admin')).toBe('Tenant admin')
})
