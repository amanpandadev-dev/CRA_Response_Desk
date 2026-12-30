import { Pause, Play } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Button } from './kit'

/** An infinite zoom: frames and sheets start far away, rush past, and new ones follow without a visible seam.
 *  It draws behind the sign-in form and stops when it is out of view, when the visitor pauses it, and from the start with "reduce motion" on. */
const FAR = 9, FRAMES = 15, SHEETS = 20, SPEED = .55
const KEY = 'desk-zoom'

const clamp = (n: number) => Math.min(1, Math.max(0, n))
/** The same "random" number for the same sheet, so nothing jumps between two pictures. */
const dice = (a: number, b: number) => { const x = Math.sin(a * 127.1 + b * 311.7) * 43758.5453; return x - Math.floor(x) }

export interface Flying { id: number; z: number }
/** Where each of n things is after it travelled t: z runs from far to 0, then the thing comes back far away as the next one. */
export function flying(n: number, t: number): Flying[] {
  const gap = FAR / n, first = Math.floor(t / gap)
  return Array.from({ length: n }, (_, i) => ({ id: first + n - i, z: (first + n - i) * gap - t })) // far ones first, so near ones cover them
}

interface View { w: number; h: number; x: number; y: number; reach: number; side: boolean }

function paint(c: CanvasRenderingContext2D, { w, h, x, y, reach, side }: View, t: number, ink: Record<string, string>) {
  c.clearRect(0, 0, w, h)
  const tall = reach * .72
  for (const { id, z } of flying(FRAMES, t)) {
    const s = 1 / Math.max(z, .02), mark = id % 5 === 0
    c.globalAlpha = Math.pow(clamp(1 - z / FAR), 1.6) * (mark ? 1 : .85)
    c.strokeStyle = mark ? ink.mark : ink.line
    c.lineWidth = Math.min(mark ? 5 : 2, (mark ? 2 : 1.1) * Math.max(1, s * .8))
    c.setLineDash(mark ? [] : [6 * Math.max(.6, s), 5 * Math.max(.6, s)])
    c.strokeRect(x - reach * s, y - tall * s, 2 * reach * s, 2 * tall * s)
  }
  c.setLineDash([])
  for (const { id, z } of flying(SHEETS, t)) {
    const s = 1 / Math.max(z, .02), turn = (55 + dice(id, 1) * 250) * Math.PI / 180, // not to the right, where the names of the sheets are
      out = .42 + dice(id, 2) * .5
    const wide = reach * .17 * s, high = wide * 1.28
    const px = x + Math.cos(turn) * reach * out * s, py = y + Math.sin(turn) * tall * out * s
    if (px + wide < 0 || px - wide > w || py + high < 0 || py - high > h) continue
    c.globalAlpha = clamp((1 - z / FAR) * 1.7) * clamp((z - .16) * 5)
    c.save()
    c.translate(px, py)
    c.rotate((dice(id, 3) - .5) * .5)
    c.fillStyle = ink.sheet
    c.strokeStyle = ink.edge
    c.lineWidth = Math.min(1.5, .6 + s * .3)
    c.fillRect(-wide / 2, -high / 2, wide, high)
    c.strokeRect(-wide / 2, -high / 2, wide, high)
    const u = wide / 10
    c.fillStyle = [ink.mark, ink.cool, ink.ok, ink.bar][id % 4]
    c.fillRect(-4 * u, -5.2 * u, 3 * u, 1.2 * u)
    c.fillStyle = ink.bar
    for (let i = 0; i < 5; i++) c.fillRect(-4 * u, (-2.8 + i * 1.6) * u, (5 + dice(id, 4 + i) * 3) * u, .55 * u)
    c.restore()
  }
  // Fades in from the side of the form, so nothing ends at a hard edge.
  const fade = side ? c.createLinearGradient(0, 0, 130, 0) : c.createLinearGradient(0, 0, 0, 60)
  fade.addColorStop(0, 'transparent')
  fade.addColorStop(1, '#000')
  c.globalAlpha = 1
  c.globalCompositeOperation = 'destination-in'
  c.fillStyle = fade
  c.fillRect(0, 0, w, h)
  c.globalCompositeOperation = 'source-over'
}

function wanted(): boolean {
  try {
    const said = localStorage.getItem(KEY)
    if (said) return said === 'on'
  } catch { /* storage is switched off */ }
  return typeof window !== 'undefined' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export function Zoom({ theme }: { theme: string }) {
  const ref = useRef<HTMLCanvasElement>(null), gone = useRef(3), [on, setOn] = useState(wanted)
  const flip = () => {
    try { localStorage.setItem(KEY, on ? 'off' : 'on') } catch { /* then it holds for this visit */ }
    setOn(!on)
  }
  useEffect(() => {
    const el = ref.current, box = el?.parentElement, c = el?.getContext('2d')
    if (!el || !box || !c) return
    const css = getComputedStyle(document.documentElement), v = (n: string) => css.getPropertyValue(n).trim()
    const ink = { line: v('--color-rule-2'), mark: v('--color-wait'), sheet: v('--color-paper-2'), edge: v('--color-rule-2'), bar: v('--color-bar'), cool: v('--color-cool-rule'), ok: v('--color-ok-fill') }
    let view: View | null = null, frame = 0, last = 0, seen = true
    const draw = () => { if (view) paint(c, view, gone.current, ink) }
    const size = () => {
      const r = box.getBoundingClientRect(), form = box.querySelector('.in')?.getBoundingClientRect(), to = box.querySelector('.stackup')?.getBoundingClientRect()
      if (!form || !to) return
      // Only the free space: beside the form, or on a narrow screen below it. No line ever crosses the words.
      const side = form.right <= to.left, left = side ? form.right - r.left : 0, top = side ? 0 : form.bottom - r.top
      const w = r.width - left, h = r.height - top, sharp = Math.min(devicePixelRatio || 1, 2)
      view = { w, h, side, x: to.left - r.left - left + to.width * .42, y: to.top - r.top - top + to.height * .5, reach: Math.max(r.width, 900) * .5 }
      Object.assign(el.style, { left: `${left}px`, top: `${top}px`, width: `${w}px`, height: `${h}px` })
      el.width = Math.round(w * sharp); el.height = Math.round(h * sharp)
      c.setTransform(sharp, 0, 0, sharp, 0, 0)
      draw()
    }
    const step = (now: number) => {
      gone.current += Math.min(.1, (now - last) / 1000) * SPEED
      last = now
      draw()
      frame = requestAnimationFrame(step)
    }
    const go = () => { cancelAnimationFrame(frame); if (on && seen) { last = performance.now(); frame = requestAnimationFrame(step) } }
    const fit = new ResizeObserver(size), eye = new IntersectionObserver(([e]) => { seen = e.isIntersecting; go() })
    size()
    fit.observe(box)
    eye.observe(box)
    return () => { cancelAnimationFrame(frame); fit.disconnect(); eye.disconnect() }
  }, [on, theme])
  return (
    <>
      <canvas className="zoom" ref={ref} aria-hidden />
      <Button kind="plain" className="icon zoomstop" aria-label={on ? 'Pause the animation' : 'Play the animation'} title={on ? 'Pause the animation' : 'Play the animation'} onClick={flip}>{on ? <Pause className="i" aria-hidden /> : <Play className="i" aria-hidden />}</Button>
    </>
  )
}
