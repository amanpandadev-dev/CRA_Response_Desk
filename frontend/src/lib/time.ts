/** Times are kept in UTC and shown in the organisation's own time zone. The server's clock counts, not this computer's. */
let zone = 'UTC'
let skew = 0

export function setClock(tz: string, serverNow: string) {
  zone = tz
  skew = new Date(serverNow).getTime() - Date.now()
}
export const now = () => Date.now() + skew
export const timeZone = () => zone

const memo = new Map<string, Intl.DateTimeFormat>()
function fmt(tz: string, o: Intl.DateTimeFormatOptions) {
  const k = tz + JSON.stringify(o)
  if (!memo.has(k)) memo.set(k, new Intl.DateTimeFormat('en-GB', { timeZone: tz, ...o }))
  return memo.get(k)!
}

export const dateTime = (iso: string, tz = zone) => fmt(tz, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(iso))
export const dayTime = (iso: string, tz = zone) => fmt(tz, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(new Date(iso))
export const date = (iso: string, tz = zone) => fmt(tz, { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(iso))
export const zoneName = (tz = zone, at = new Date(now())) => fmt(tz, { timeZoneName: 'short' }).formatToParts(at).find((p) => p.type === 'timeZoneName')?.value ?? tz

/** "3 h 12 min", "6 days 4 h". Rounded towards the deadline, so it never promises more time than there is. */
export function span(ms: number): string {
  const min = Math.floor(Math.abs(ms) / 60000)
  if (min < 1) return 'less than a minute'
  const d = Math.floor(min / 1440), h = Math.floor((min % 1440) / 60), m = min % 60
  if (d >= 2) return `${d} days${h ? ` ${h} h` : ''}`
  if (d * 24 + h) return `${d * 24 + h} h${m ? ` ${m} min` : ''}`
  return `${m} min`
}

export function left(due: string, at = now()): string {
  const ms = new Date(due).getTime() - at
  return ms >= 0 ? `${span(ms)} left` : `${span(ms)} late`
}

export function ago(iso: string, at = now()): string {
  const ms = at - new Date(iso).getTime()
  return ms < 60000 ? 'just now' : `${span(ms)} ago`
}

function wall(ms: number, tz: string): number {
  const p = Object.fromEntries(fmt(tz, { year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric', hourCycle: 'h23' }).formatToParts(new Date(ms)).map((x) => [x.type, x.value]))
  return Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute, +p.second)
}

/** A value from a datetime-local field, read in the organisation's zone, as UTC. */
export function toUtc(local: string, tz = zone): string {
  const want = Date.parse(`${local.length === 16 ? `${local}:00` : local}Z`)
  let t = want - (wall(want, tz) - want)
  t = want - (wall(t, tz) - t)
  return new Date(t).toISOString()
}

export function toLocal(iso: string | number, tz = zone): string {
  return new Date(wall(new Date(iso).getTime(), tz)).toISOString().slice(0, 16)
}
