import { renderToString } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { expect, it } from 'vitest'
import type { Me } from '../src/lib/types'
import { type HelpRequest, stateOf } from '../src/ui/asks'
import { type Chat, moodOf, owes, type Said, Words } from '../src/ui/helper'
import { pagesFor } from '../src/ui/menu'

const said = (x: Partial<Said>): Said => ({ id: 1, sender: 'bot', name: 'Dex', body: 'Hi', sources: [], unsure: false, by_model: false, created_at: '2027-01-01T09:00:00Z', ...x })
const chat = (status: 'bot' | 'waiting' | 'live' | 'closed', ...messages: Said[]): Chat => ({ chat: { id: 'c', status, requested_at: null, agent_name: null, closed_at: null, solved: status === 'closed' }, messages, unread: 0 })

it('knows when Dex owes an answer, and what its face shows', () => {
  const question = said({ sender: 'person' })
  expect(owes(chat('bot', question))).toBe(true)
  expect(owes(chat('live', question))).toBe(false)
  expect(owes(chat('bot', question, said({})))).toBe(false)
  expect(moodOf(undefined, true)).toBe('think')
  expect(moodOf(undefined, false)).toBe('idle')
  expect(moodOf(chat('bot', said({ unsure: true })), false)).toBe('unsure')
  expect(moodOf(chat('bot', said({})), false)).toBe('happy')
  expect(moodOf(chat('closed', said({})), false)).toBe('happy')
})

it('says what a request waits for', () => {
  const r = { status: 'live', agent_id: 'me', agent_name: 'Olga', last_by: 'person' } as HelpRequest
  expect(stateOf(r, 'me')).toEqual({ text: 'Waiting for your answer', due: true })
  expect(stateOf({ ...r, last_by: 'team' }, 'me').due).toBe(false)
  expect(stateOf(r, 'other')).toEqual({ text: 'With Olga', due: false })
  expect(stateOf({ ...r, status: 'waiting' }, 'me').due).toBe(true)
})

it('shows typed text as text, and says when the AI wrote an answer', () => {
  const draw = (m: Said) => renderToString(<MemoryRouter><Words m={m} own={false} /></MemoryRouter>)
  expect(draw(said({ body: '<img src=x onerror=alert(1)>' }))).not.toContain('<img src=x')
  const s = [{ id: 'a', title: 'Open a case', to: '/signals', label: 'Open Signals' }]
  expect(draw(said({ sources: s, by_model: true }))).toContain('Written by AI')
  expect(draw(said({ sources: s }))).not.toContain('Written by AI')
})

it('shows the requests page to the development team only', () => {
  const me = (role: string, permissions: string[]) => pagesFor({ role, permissions } as unknown as Me).map((p) => p.to)
  expect(me('operator', ['ops.read', 'help.answer'])).toContain('/help-requests')
  expect(me('tenant_admin', ['tenant.admin', 'help.use'])).not.toContain('/help-requests')
})
