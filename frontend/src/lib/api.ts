let csrf = ''
export const setCsrf = (t: string) => { csrf = t }

export class ApiError extends Error {
  status: number
  requestId?: string
  constructor(status: number, message: string, requestId?: string) {
    super(message)
    this.status = status
    this.requestId = requestId
  }
}

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  if (method !== 'GET') headers['x-csrf-token'] = csrf
  const form = body instanceof FormData
  if (body !== undefined && !form) headers['content-type'] = 'application/json'
  let r: Response
  try {
    r = await fetch(`/api${path}`, { method, headers, credentials: 'same-origin', body: form ? body : body === undefined ? undefined : JSON.stringify(body) })
  } catch {
    throw new ApiError(0, 'The Desk could not be reached. Check your connection and try again.')
  }
  const data = await r.json().catch(() => null)
  if (!r.ok) throw new ApiError(r.status, data?.error ?? 'Something went wrong. Try again.', data?.request_id)
  return data as T
}

export const get = <T,>(path: string) => send<T>('GET', path)
export const post = <T = { ok: boolean }>(path: string, body?: unknown) => send<T>('POST', path, body ?? {})
export const put = <T = { ok: boolean }>(path: string, body?: unknown) => send<T>('PUT', path, body ?? {})
export const patch = <T = { ok: boolean }>(path: string, body?: unknown) => send<T>('PATCH', path, body ?? {})

export async function download(path: string): Promise<void> {
  const r = await fetch(`/api${path}`, { credentials: 'same-origin' })
  if (!r.ok) throw new ApiError(r.status, (await r.json().catch(() => null))?.error ?? 'The file could not be downloaded.')
  const name = /filename="([^"]+)"/.exec(r.headers.get('content-disposition') ?? '')?.[1] ?? 'download'
  const a = document.createElement('a')
  a.href = URL.createObjectURL(await r.blob())
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000)
}
