import { expect, it } from 'vitest'
import { news } from '../src/pages/Admin'

it('says what the last read of the ERP brought', () => {
  expect(news({ products: 0, customers: 6, vulnerabilities: 4 })).toBe('New since the time before: customer records: 6, vulnerabilities: 4.')
  expect(news({})).toBe('Nothing was new.')
})
