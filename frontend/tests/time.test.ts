import { describe, expect, it } from 'vitest'
import { ago, dayTime, left, setClock, now, span, toLocal, toUtc } from '../src/lib/time'

const BERLIN = 'Europe/Berlin'
const H = 3_600_000

describe('times typed in the organisation’s zone', () => {
  it.each([
    ['2026-12-27T13:04', '2026-12-27T12:04:00.000Z'], // winter, UTC+1
    ['2026-07-01T13:04', '2026-07-01T11:04:00.000Z'], // summer, UTC+2
    ['2027-03-28T01:59', '2027-03-28T00:59:00.000Z'], // the minute before clocks go forward
    ['2027-03-28T03:00', '2027-03-28T01:00:00.000Z'], // the minute after
    ['2026-10-25T01:59', '2026-10-24T23:59:00.000Z'], // before clocks go back
    ['2026-10-25T03:00', '2026-10-25T02:00:00.000Z'], // after
  ])('%s in Berlin is %s', (local, utc) => {
    expect(toUtc(local, BERLIN)).toBe(utc)
    expect(toLocal(utc, BERLIN)).toBe(local)
  })
  it('works west and east of UTC, and with half-hour zones', () => {
    expect(toUtc('2026-01-01T00:30', 'Asia/Kolkata')).toBe('2025-12-31T19:00:00.000Z')
    expect(toUtc('2026-01-01T20:30', 'America/New_York')).toBe('2026-01-02T01:30:00.000Z')
  })
  it('a 24-hour deadline stays 24 hours across a clock change', () => {
    const aware = toUtc('2027-03-27T12:00', BERLIN)
    expect(toLocal(Date.parse(aware) + 24 * H, BERLIN)).toBe('2027-03-28T13:00')
  })
  it('shows a deadline in the given zone', () => expect(dayTime('2026-12-28T12:04:00Z', BERLIN)).toBe('Mon 28 Dec, 13:04'))
})

describe('time left', () => {
  const due = '2026-12-28T12:00:00Z', at = (ms: number) => Date.parse(due) - ms
  it('never promises more time than there is', () => {
    expect(left(due, at(24 * H - 1))).toBe('23 h 59 min left')
    expect(left(due, at(3 * 24 * H - 1))).toBe('2 days 23 h left')
    expect(left(due, at(59_999))).toBe('less than a minute left')
  })
  it('says when it is late', () => expect(left(due, at(-90 * 60_000))).toBe('1 h 30 min late'))
  it('words spans', () => {
    expect(span(26 * H)).toBe('26 h')
    expect(span(48 * H)).toBe('2 days')
    expect(ago('2026-12-28T12:00:00Z', Date.parse(due) + 5000)).toBe('just now')
  })
})

it('counts by the server’s clock, not this computer’s', () => {
  setClock(BERLIN, new Date(Date.now() + 5 * H).toISOString())
  expect(Math.abs(now() - (Date.now() + 5 * H))).toBeLessThan(1000)
})
