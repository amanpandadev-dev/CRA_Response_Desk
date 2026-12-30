import { expect, it } from 'vitest'
import { flying } from '../src/ui/zoom'

it('comes towards you, far things first, and starts again without a seam', () => {
  const at = (t: number) => flying(15, t)
  for (const t of [0, .3, 4.2, 9, 1234.5]) {
    const z = at(t).map((x) => x.z)
    expect(z).toEqual([...z].sort((a, b) => b - a))
    expect(z[0]).toBeLessThanOrEqual(9)
    expect(z.at(-1)!).toBeGreaterThan(-1e-9)
  }
  // A moment later every thing that is still there is the same one, only nearer. One left, and one new one is far away.
  const a = at(5.99), b = at(6.01), was = new Map(a.map((x) => [x.id, x.z]))
  for (const x of b) if (was.has(x.id)) expect(was.get(x.id)! - x.z).toBeCloseTo(.02)
  const fresh = b.filter((x) => !was.has(x.id))
  expect(fresh).toHaveLength(1)
  expect(fresh[0].z).toBeGreaterThan(8.9)
})
