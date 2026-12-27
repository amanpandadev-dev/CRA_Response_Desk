import { useState } from 'react'

export type Theme = 'paper' | 'ink'
const KEY = 'desk-theme'

function saved(): Theme {
  try { return localStorage.getItem(KEY) === 'ink' ? 'ink' : 'paper' } catch { return 'paper' }
}
export function applyTheme(t: Theme = saved()) {
  const root = document.documentElement
  root.classList.add('still') // every surface changes at once, not one by one
  root.dataset.theme = t
  setTimeout(() => root.classList.remove('still'), 80)
}
export function useTheme(): [Theme, () => void] {
  const [t, set] = useState(saved)
  return [t, () => {
    const next = t === 'paper' ? 'ink' : 'paper'
    try { localStorage.setItem(KEY, next) } catch { /* the choice then lasts until the page is closed */ }
    applyTheme(next)
    set(next)
  }]
}
