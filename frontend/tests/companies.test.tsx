import { expect, it } from 'vitest'
import type { Me } from '../src/lib/types'
import { adminState } from '../src/pages/Companies'
import { pagesFor } from '../src/ui/menu'

it('gives the product admin the companies page and nothing else', () => {
  const me = { role: 'product_admin', permissions: ['company.manage', 'ops.support', 'self.read', 'self.update'] } as unknown as Me
  expect(pagesFor(me).map((p) => p.to)).toEqual(['/companies'])
})

it('says first what needs attention', () => {
  const a = { disabled: false, awaiting_password: true, reset_asked_at: '2026-12-30T09:00:00Z' }
  expect(adminState(a)).toBe('Asked for a new password')
  expect(adminState({ ...a, disabled: true })).toBe('Access removed')
  expect(adminState({ ...a, reset_asked_at: null })).toBe('Has not chosen a password yet')
  expect(adminState({ disabled: false, awaiting_password: false, reset_asked_at: null })).toBe('Active')
})
