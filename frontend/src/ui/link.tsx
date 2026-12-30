import { useEffect, useRef, useState } from 'react'
import { Button, When } from './kit'

export interface PasswordLink { code: string; name: string; email: string; expires_at: string }
/** The code stays behind the #, which a browser never sends to a server, so it is in no log. */
export const linkFor = (code: string) => `${window.location.origin}/set-password#${code}`

/** Shows a new link once. The Desk keeps only a hash of it. */
export function LinkDialog({ link, close }: { link: PasswordLink; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null), box = useRef<HTMLTextAreaElement>(null), [copied, setCopied] = useState(false)
  useEffect(() => { ref.current?.showModal() }, [])
  async function copy() {
    box.current?.select()
    try { await navigator.clipboard.writeText(linkFor(link.code)); setCopied(true) } catch { setCopied(false) /* it is selected, so the keyboard still works */ }
  }
  return (
    <dialog ref={ref} onClose={close} aria-labelledby="link-t"><form method="dialog">
      <h2 id="link-t">Password link for {link.name}</h2>
      <p className="note">Send it only to {link.email}, and only after you have checked that you speak with this person. Whoever opens it chooses the password. It works once, <When prefix="until" at={link.expires_at} />, and is not shown again.</p>
      <div className="field"><label htmlFor="link-u">Link</label><textarea id="link-u" ref={box} readOnly rows={4} value={linkFor(link.code)} onFocus={(e) => e.target.select()} /></div>
      <footer><Button onClick={() => ref.current?.close()}>Done</Button><Button kind="main" onClick={copy}>{copied ? 'Copied' : 'Copy the link'}</Button></footer>
    </form></dialog>
  )
}
