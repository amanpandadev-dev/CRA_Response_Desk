import { type ReactNode, useEffect, useRef } from 'react'
import { post } from '../lib/api'
import { Button, count, useAct } from './kit'

interface Refused { refused: { line: number; id: string; why: string }[]; refused_count: number; ignored: string[] }
export interface UnitsResult extends Refused { added: number; changed: number; same: number; removed: number; no_version: number; units: number; countries: string[]; customers: string[] }
export interface UnitsFile { file: File; whole: boolean; result: UnitsResult }
export interface EntriesResult extends Refused { added: number; same: number; with_cve: number; titles: string[] }
export interface EntriesFile { file: File; result: EntriesResult }

export function sendUnits(x: { file: File; whole: boolean }, check: boolean) {
  const f = new FormData()
  f.set('file', x.file)
  f.set('whole', String(x.whole))
  f.set('check', String(check))
  return post<UnitsResult>('/installed-base/upload', f)
}
export function sendEntries(file: File, check: boolean) {
  const f = new FormData()
  f.set('file', file)
  f.set('check', String(check))
  return post<EntriesResult>('/data/vulnerabilities/upload', f)
}

export const saves = (r: UnitsResult) => r.added + r.changed + r.removed

const Facts = ({ rows }: { rows: [string, string | number][] }) => <dl className="facts">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v || (v === 0 ? 0 : 'None')}</dd></div>)}</dl>

function NotUsed({ r }: { r: Refused }) {
  return (
    <>
      {r.ignored.length > 0 && <p className="note">Columns that are not used: {r.ignored.join(', ')}.</p>}
      {r.refused_count > 0 && <div><p className="late-text">{count(r.refused_count, 'line')} will not be saved. Correct them and upload the file again.</p>
        <div className="scroll"><table><thead><tr><th>Line</th><th>Id</th><th>Why</th></tr></thead><tbody>{r.refused.map((x) => <tr key={x.line}><td>{x.line}</td><td style={{ whiteSpace: 'nowrap' }}>{x.id}</td><td>{x.why}</td></tr>)}</tbody></table></div>
        {r.refused_count > r.refused.length && <p className="hint">The first {r.refused.length} are shown.</p>}</div>}
    </>
  )
}

/** What the file would do, before anything is saved. */
export function UnitsResultView({ r }: { r: UnitsResult }) {
  return (
    <>
      <Facts rows={[['New', r.added], ['Changed', r.changed], ['Unchanged', r.same], ['Removed', r.removed], ['Units in the file', r.units.toLocaleString('en-GB')], ['Countries', r.countries.join(', ')], ['First customers', r.customers.join(', ')]]} />
      {r.no_version > 0 && <p className="note">{count(r.no_version, 'record')} without a version you have under Products. They are counted as “unknown version”.</p>}
      <NotUsed r={r} />
    </>
  )
}
export function EntriesResultView({ r }: { r: EntriesResult }) {
  return (
    <>
      <Facts rows={[['New', r.added], ['With a CVE', r.with_cve], ['Already in your list', r.same], ['First titles', r.titles.join(', ')]]} />
      {r.same > 0 && <p className="note">Entries that are already in your list stay as they are.</p>}
      <NotUsed r={r} />
    </>
  )
}

function Checked({ file, some, what, save, done, close, children }: { file: File; some: boolean; what: string; save: () => Promise<unknown>; done: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null), act = useAct()
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} onClose={close} aria-labelledby="units-t"><form method="dialog">
      <h2 id="units-t">{some ? 'Save these records?' : 'Nothing to save'}</h2>
      <p className="note">{file.name}. {some && what}</p>
      {children}
      <footer><Button onClick={() => ref.current?.close()}>{some ? 'Cancel' : 'Close'}</Button>{some && <Button kind="main" busy={act.busy} onClick={() => act.run(async () => { try { await save() } finally { close() /* a message is not visible behind a dialog */ } }, done)}>Save</Button>}</footer>
    </form></dialog>
  )
}

export const UnitsDialog = ({ it, close }: { it: UnitsFile; close: () => void }) => (
  <Checked file={it.file} some={saves(it.result) > 0} what="Open cases then use the new numbers. A report that was approved with other numbers needs a new approval." save={() => sendUnits(it, false)} done="Customers and units saved." close={close}><UnitsResultView r={it.result} /></Checked>
)
export const EntriesDialog = ({ it, close }: { it: EntriesFile; close: () => void }) => (
  <Checked file={it.file} some={it.result.added > 0} what="Each new entry becomes a signal. An analyst decides which of them become a case." save={() => sendEntries(it.file, false)} done="Vulnerabilities saved. They are now signals." close={close}><EntriesResultView r={it.result} /></Checked>
)
