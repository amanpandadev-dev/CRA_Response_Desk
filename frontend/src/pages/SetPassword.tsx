import { type FormEvent, useState } from 'react'
import { post } from '../lib/api'
import { Button } from '../ui/kit'

/** Opened from a password link, signed in or not. */
export function SetPassword() {
  const [code] = useState(() => window.location.hash.slice(1)), [one, setOne] = useState(''), [two, setTwo] = useState('')
  const [error, setError] = useState(code ? '' : 'This link is not complete. Copy all of it, or ask for a new one.'), [busy, setBusy] = useState(false), [done, setDone] = useState<{ organisation: string; email: string } | null>(null)
  async function submit(e: FormEvent) {
    e.preventDefault()
    if (one !== two) return setError('The two passwords are not the same.')
    setBusy(true)
    setError('')
    try {
      setDone(await post('/password/set', { code, password: one }))
      window.history.replaceState(null, '', '/set-password')
    } catch (x) {
      setError((x as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="wrap" style={{ maxWidth: 460, paddingTop: 88, display: 'grid', gap: 20 }}>
      <p className="brand"><img src="/favicon.svg" alt="" />CRA Response Desk</p>
      {done ? <><h1>Password saved</h1><p>Sign in with the organisation “{done.organisation}” and the email {done.email}.</p><p><a className="button main" href="/">Go to sign-in</a></p></> : (
        <form onSubmit={submit} style={{ display: 'grid', gap: 20 }}>
          <h1>Choose your password</h1>
          <div className="field"><label htmlFor="p1">New password</label><input id="p1" type="password" required autoComplete="new-password" aria-describedby="p1-h" value={one} onChange={(e) => setOne(e.target.value)} /><p className="hint" id="p1-h">At least 12 characters. Only you will know it.</p></div>
          <div className="field"><label htmlFor="p2">The same password again</label><input id="p2" type="password" required autoComplete="new-password" value={two} onChange={(e) => setTwo(e.target.value)} /></div>
          {error && <p className="error" role="alert">{error}</p>}
          <Button kind="main" type="submit" busy={busy} disabled={!code}>Save the password</Button>
        </form>)}
    </main>
  )
}
