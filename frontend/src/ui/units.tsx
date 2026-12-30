import { useEffect, useRef } from 'react'
import { post } from '../lib/api'
import { Button, count, useAct } from './kit'

export interface UnitsResult { added: number; changed: number; same: number; removed: number; refused: { line: number; id: string; why: string }[]; refused_count: number; no_version: number; units: number; countries: string[]; customers: string[]; ignored: string[] }
export interface UnitsFile { file: File; whole: boolean; result: UnitsResult }

export function sendUnits(x: { file: File; whole: boolean }, check: boolean) {
  const f = new FormData()
  f.set('file', x.file)
  f.set('whole', String(x.whole))
  f.set('check', String(check))
  return post<UnitsResult>('/installed-base/upload', f)
}

export const saves = (r: UnitsResult) => r.added + r.changed + r.removed

/** What the file would do, before anything is saved. */
export function UnitsResultView({ r }: { r: UnitsResult }) {
  const facts: [string, string | number][] = [['New', r.added], ['Changed', r.changed], ['Unchanged', r.same], ['Removed', r.removed], ['Units in the file', r.units.toLocaleString('en-GB')], ['Countries', r.countries.join(', ')], ['First customers', r.customers.join(', ')]]
  return (
    <>
      <dl className="facts">{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v || (v === 0 ? 0 : 'None')}</dd></div>)}</dl>
      {r.no_version > 0 && <p className="note">{count(r.no_version, 'record')} without a version you have under Products. They are counted as “unknown version”.</p>}
      {r.ignored.length > 0 && <p className="note">Columns that are not used: {r.ignored.join(', ')}.</p>}
      {r.refused_count > 0 && <div><p className="late-text">{count(r.refused_count, 'line')} will not be saved. Correct them and upload the file again.</p>
        <div className="scroll"><table><thead><tr><th>Line</th><th>Id</th><th>Why</th></tr></thead><tbody>{r.refused.map((x) => <tr key={x.line}><td>{x.line}</td><td style={{ whiteSpace: 'nowrap' }}>{x.id}</td><td>{x.why}</td></tr>)}</tbody></table></div>
        {r.refused_count > r.refused.length && <p className="hint">The first {r.refused.length} are shown.</p>}</div>}
    </>
  )
}

export function UnitsDialog({ it, close }: { it: UnitsFile; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null), act = useAct(), r = it.result
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} onClose={close} aria-labelledby="units-t"><form method="dialog">
      <h2 id="units-t">{saves(r) ? 'Save these records?' : 'Nothing to save'}</h2>
      <p className="note">{it.file.name}. {saves(r) > 0 && 'Open cases then use the new numbers. A report that was approved with other numbers needs a new approval.'}</p>
      <UnitsResultView r={r} />
      <footer><Button onClick={() => ref.current?.close()}>{saves(r) ? 'Cancel' : 'Close'}</Button>{saves(r) > 0 && <Button kind="main" busy={act.busy} onClick={() => act.run(async () => { try { await sendUnits(it, false) } finally { close() /* a message is not visible behind a dialog */ } }, 'Customers and units saved.')}>Save</Button>}</footer>
    </form></dialog>
  )
}
