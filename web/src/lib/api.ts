/** The app's own backend. The borrower is an HttpOnly cookie the browser sends
 * by itself; the CSRF token is copied from its cookie into a header on every
 * write. Sentrara's key is never here: only the backend holds it. */

import type { Allowance, Dispute, Refusal } from './states.ts'

export type Source = { id: string; title: string; text: string }
export type Message = {
  id: string
  role: 'user' | 'assistant'
  text: string
  created_at: string
  call_id: string | null
  outcome: string | null
  redacted_types: string[]
  sources: Source[]
  refusal: Refusal | null
  finish_reason: string | null
  dispute: Dispute
}
export type Profile = { id: string; title: string; summary: string }
export type Borrower = { profile: Profile; consent_training: boolean; created_at: string }
export type Session = { borrower: Borrower | null; profiles: Profile[]; max_message_chars: number }
export type ApiError = { status: number; code: string; message: string; retryAfter: number | null }

function csrf(): string {
  const match = document.cookie.match(/(?:^|;\s*)(?:__Host-)?lender_csrf=([^;]+)/)
  return match?.[1] ? decodeURIComponent(match[1]) : ''
}

async function toError(response: Response): Promise<ApiError> {
  let code = 'error'
  let message = 'Something went wrong. Please try again.'
  try {
    const body = await response.json()
    code = body?.error?.code ?? code
    message = body?.error?.message ?? message
  } catch {
    // Not JSON: something in front of the app answered.
  }
  const retry = response.headers.get('retry-after')
  return { status: response.status, code, message, retryAfter: retry ? Number(retry) : null }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('accept', 'application/json')
  if (init.body) headers.set('content-type', 'application/json')
  if ((init.method ?? 'GET') !== 'GET') headers.set('x-csrf-token', csrf())
  const response = await fetch(path, { ...init, headers, credentials: 'same-origin' })
  if (!response.ok) throw await toError(response)
  return (await response.json()) as T
}

export const post = <T>(path: string, body?: unknown) =>
  api<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
export const put = <T>(path: string, body: unknown) =>
  api<T>(path, { method: 'PUT', body: JSON.stringify(body) })

export type StreamEvent =
  | { event: 'accepted'; data: { message_id: string; sources: Source[] } }
  | { event: 'meta'; data: { call_id: string; outcome: string; redacted_types: string[]; allowance_warning: boolean } }
  | { event: 'delta'; data: { text: string } }
  | { event: 'done'; data: { message_id: string; finish_reason: string } }
  | { event: 'refused'; data: Refusal & { status: number; call_id: string | null } }

export function parseEvents(buffer: string): { events: StreamEvent[]; rest: string } {
  const events: StreamEvent[] = []
  const blocks = buffer.split('\n\n')
  const rest = blocks.pop() ?? ''
  for (const block of blocks) {
    let event = ''
    let data = ''
    for (const line of block.split('\n')) {
      if (line.startsWith('event: ')) event = line.slice(7)
      else if (line.startsWith('data: ')) data += line.slice(6)
    }
    if (event && data) events.push({ event, data: JSON.parse(data) } as StreamEvent)
  }
  return { events, rest }
}

const INTERRUPTED: ApiError = {
  status: 0,
  code: 'interrupted',
  message: 'The answer was interrupted. Please try again.',
  retryAfter: null,
}

/** One message, streamed back. A dropped connection, or a stream that ends
 * before `done` or `refused`, is retried once with the same key, so the backend
 * keeps one message rather than two. The retry streams the answer again from
 * the start (Sentrara replays only calls it stored, and it does not store
 * streamed ones), so the caller replaces a partial answer on the second `meta`. */
export async function send(text: string, onEvent: (event: StreamEvent) => void): Promise<void> {
  const key = crypto.randomUUID().replace(/-/g, '')
  for (let attempt = 0; attempt < 2; attempt++) {
    const last = attempt === 1
    let response: Response
    try {
      response = await fetch('/api/messages', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json', 'x-csrf-token': csrf() },
        body: JSON.stringify({ text, idempotency_key: key }),
      })
    } catch {
      if (last) throw { status: 0, code: 'offline', message: 'Cannot reach the server.', retryAfter: null }
      continue
    }
    if (!response.ok || !response.body) throw await toError(response)
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let finished = false
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>
      try {
        chunk = await reader.read()
      } catch {
        break
      }
      if (chunk.done) break
      buffer += decoder.decode(chunk.value, { stream: true })
      const parsed = parseEvents(buffer)
      buffer = parsed.rest
      for (const event of parsed.events) {
        if (event.event === 'done' || event.event === 'refused') finished = true
        onEvent(event)
      }
    }
    if (finished) return
    if (last) throw INTERRUPTED
  }
}

export type { Allowance }
