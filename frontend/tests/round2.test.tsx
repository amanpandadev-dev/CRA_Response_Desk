import { expect, it } from 'vitest'
import { type AskField, worthKeeping } from '../src/ui/kit'

it('keeps typed text for later, but never a password or a file', () => {
  const fields: AskField[] = [{ name: 'why', label: 'Why', type: 'textarea' }, { name: 'pw', label: 'Password', type: 'password' }, { name: 'proof', label: 'Proof', type: 'file' }, { name: 'kind', label: 'Kind' }]
  const first = { why: '', pw: '', proof: '', kind: 'a' }
  expect(worthKeeping(fields, first, { why: 'A long reason', pw: 'secret', proof: {}, kind: 'a' })).toEqual({ why: 'A long reason' })
  expect(worthKeeping(fields, first, first)).toEqual({})
})
