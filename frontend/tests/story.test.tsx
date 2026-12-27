import { renderToStaticMarkup as html } from 'react-dom/server'
import { expect, it } from 'vitest'
import { Hours, Reminders, Sources, Stack, Steps } from '../src/pages/Story'

const text = (s: string) => s.replace(/<[^>]+>/g, '')

it('quotes every example fact word for word in the message', () => {
  const out = html(<Sources />), message = text(out.match(/<blockquote>(.*?)<\/blockquote>/s)![1])
  const facts = [...out.matchAll(/<dd>(.*?)<\/dd>/g)].map((m) => m[1])
  expect(facts).toHaveLength(4)
  for (const f of facts) expect(message).toContain(f)
})
it('starts the pinned clock at awareness and shows one block an hour', () => {
  expect(html(<Hours />)).toContain('You record when you became aware.')
  expect(html(<Reminders />).match(/<i /g)).toHaveLength(12 + 6 + 2)
})
it('gives each picture a text', () => {
  expect(html(<Stack />)).toMatch(/role="img" aria-label="A case is/)
  expect(html(<Steps />).match(/role="img" aria-label="[^"]+"/g)).toHaveLength(4)
})
