import { type RefObject, useEffect, useRef } from 'react'

/** Motion for the whole Desk. Nothing is ever hidden by a style: a thing plays its entrance when it comes into view and is simply there otherwise.
 *  With "reduce motion" switched on, or in a background tab, nothing here runs. */
const still = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches
const EASE = 'cubic-bezier(.2, .7, .2, 1)'
type Frame = Record<string, string | number>
type Scene = { on: string; from: Frame; to?: Frame; ms: number; step: number; wait?: number }

const SCENES: Scene[] = [
  { on: '[data-rise]', from: { opacity: 0, transform: 'translateY(28px)' }, ms: 700, step: 90 },
  { on: '.app :is(.head, .lead, .next, .section, .timeline, .stages, .figures, .board, .tabs, .state)', from: { opacity: 0, transform: 'translateY(14px)' }, ms: 420, step: 55 },
  { on: ':is(.board a.r, .list:not(.tight) > li, .trail > li, .app tbody tr, .facts > div, .rf, .path li, .people li, .demo li, .hands > div)', from: { opacity: 0, transform: 'translateY(8px)' }, ms: 320, step: 32, wait: 60 },
  { on: '.bars', from: { clipPath: 'inset(0 100% 0 0)' }, to: { clipPath: 'inset(0 0 0 0)' }, ms: 900, step: 60, wait: 120 },
  { on: '.meter i, .share', from: { transform: 'scaleX(0)' }, ms: 800, step: 90, wait: 160 },
  { on: '.reel > span', from: { transform: 'translateY(0)' }, ms: 900, step: 70, wait: 100 },
  { on: ':is(.app, .demo) .mark:is(.done, .now, .late)', from: { transform: 'scale(.3)' }, ms: 300, step: 45, wait: 160 },
  { on: '.pic g', from: { opacity: 0, transform: 'translateY(10px)' }, ms: 420, step: 110, wait: 150 },
  { on: '.pic .ln:not([stroke-dasharray]), .pic .ln-hot', from: { strokeDasharray: '0 400' }, to: { strokeDasharray: '400 0' }, ms: 900, step: 160, wait: 350 },
]
const ALL = SCENES.map((s) => s.on).join(', ')

function play(els: Element[]) {
  for (const s of SCENES) els.filter((el) => el.matches(s.on)).forEach((el, i) =>
    el.animate([{ offset: 0, ...s.from }, ...(s.to ? [{ offset: 1, ...s.to }] : [])], { duration: s.ms, delay: (s.wait ?? 0) + Math.min(i, 9) * s.step, easing: EASE, fill: 'backwards' }))
}

function inView(el: Element) {
  const r = el.getBoundingClientRect(), film = el.closest('.film')?.getBoundingClientRect()
  return r.top < innerHeight && r.bottom > 0 && r.left < innerWidth && r.right > 0 && (!film || (r.left < film.right - 1 && r.right > film.left + 1))
}

/** Watches the page and plays each entrance once: at once for what appears on screen, later for what is scrolled to. */
export function startMotion(root: Element) {
  if (still() || !('IntersectionObserver' in window)) return
  const eye = new IntersectionObserver((seen) => {
    const now = seen.filter((e) => e.isIntersecting).map((e) => e.target)
    now.forEach((el) => eye.unobserve(el))
    if (!document.hidden && !still()) play(now)
  })
  new MutationObserver((changes) => {
    const fresh = new Set<Element>()
    for (const c of changes) for (const n of c.addedNodes) if (n instanceof Element && n.isConnected) {
      if (n.matches(ALL)) fresh.add(n)
      n.querySelectorAll(ALL).forEach((el) => fresh.add(el))
    }
    if (!fresh.size || document.hidden || still()) return
    const now: Element[] = []
    for (const el of fresh) if (inView(el)) now.push(el); else eye.observe(el)
    play(now)
  }).observe(root, { childList: true, subtree: true })
}

const part = (n: number) => Math.min(1, Math.max(0, n))
/** Ties a scene to the scrollbar: `--p` runs from 0 to 1 on the element.
 *  `pin` while a tall track passes its pinned scene, `enter` while the element comes up the screen, `leave` while it goes. */
export function useScrub<T extends HTMLElement>(kind: 'pin' | 'enter' | 'leave', tell?: (p: number) => void): RefObject<T | null> {
  const ref = useRef<T>(null), said = useRef(tell)
  said.current = tell
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const set = (p: number) => { el.style.setProperty('--p', p.toFixed(4)); said.current?.(p) }
    if (still()) return set(kind === 'leave' ? 0 : 1)
    let frame = 0
    const draw = () => {
      frame = 0
      const r = el.getBoundingClientRect(), h = innerHeight
      set(part(kind === 'pin' ? -r.top / Math.max(1, r.height - h) : kind === 'enter' ? (h - r.top) / (h * .7) : -r.top / (r.height * .7)))
    }
    const ask = () => { frame ||= requestAnimationFrame(draw) }
    draw()
    window.addEventListener('scroll', ask, { passive: true })
    window.addEventListener('resize', ask)
    return () => { cancelAnimationFrame(frame); window.removeEventListener('scroll', ask); window.removeEventListener('resize', ask) }
  }, [kind])
  return ref
}
