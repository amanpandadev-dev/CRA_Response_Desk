import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

/** Asks for fresh data as soon as anybody in the company changes something. The pages keep their slower refresh as a safety net. */
export function useLive(): boolean {
  const client = useQueryClient(), [on, setOn] = useState(false)
  useEffect(() => {
    const src = new EventSource('/api/live')
    let t: number | undefined, down: number | undefined
    // One action often writes several entries, so they are gathered into one refresh.
    const refresh = () => { window.clearTimeout(t); t = window.setTimeout(() => { client.invalidateQueries() }, 200) }
    src.onmessage = refresh
    src.onopen = () => { window.clearTimeout(down); down = undefined; setOn(true); refresh() } // something may have changed while it was closed
    src.onerror = () => { down ??= window.setTimeout(() => setOn(false), 5000) } // it reconnects by itself every two minutes
    return () => { src.close(); window.clearTimeout(t); window.clearTimeout(down) }
  }, [client])
  return on
}
