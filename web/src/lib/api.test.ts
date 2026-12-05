// @vitest-environment jsdom
import assert from 'node:assert/strict'
import { afterEach, expect, test, vi } from 'vitest'

import { parseEvents, send, type StreamEvent } from './api.ts'

test('server-sent events are read across chunk boundaries', () => {
  const first = parseEvents('event: meta\ndata: {"call_id":"c1","outcome":"allowed","redacted_types":["pan"],"allowance_warning":false}\n\nevent: delta\ndata: {"te')
  assert.equal(first.events.length, 1)
  assert.equal(first.events[0]?.event, 'meta')
  const second = parseEvents(first.rest + 'xt":"Hi"}\n\n')
  assert.deepEqual(second.events, [{ event: 'delta', data: { text: 'Hi' } }])
  assert.equal(second.rest, '')
})

const accepted = ['accepted', { message_id: 'm1', sources: [] }] as const
const meta = ['meta', { call_id: 'c1', outcome: 'allowed', redacted_types: [], allowance_warning: false }] as const
const done = ['done', { message_id: 'm2', finish_reason: 'stop' }] as const

/** A response whose body sends these events, then ends cleanly or breaks off. */
function sse(events: (readonly [string, unknown])[], end: 'close' | 'error' = 'close'): Response {
  const bytes = new TextEncoder().encode(
    events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join(''),
  )
  let sent = false
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (!sent) {
        sent = true
        controller.enqueue(bytes)
        return
      }
      if (end === 'error') controller.error(new TypeError('network error'))
      else controller.close()
    },
  })
  return new Response(body, { headers: { 'content-type': 'text/event-stream' } })
}

function serve(...responses: Response[]) {
  const fetch = vi.fn(async () => responses.shift() ?? Response.error())
  vi.stubGlobal('fetch', fetch)
  return fetch
}

const keys = (fetch: ReturnType<typeof serve>) =>
  fetch.mock.calls.map((call) => JSON.parse(String((call as unknown[] as [string, RequestInit])[1].body)).idempotency_key)

afterEach(() => {
  vi.unstubAllGlobals()
})

test('a body that breaks off after the headers is retried with the same key', async () => {
  const fetch = serve(
    sse([accepted, meta, ['delta', { text: 'Your EMI ' }]], 'error'),
    sse([accepted, meta, ['delta', { text: 'Your EMI is due on the 5th.' }], done]),
  )
  const events: StreamEvent[] = []
  await send('When is my EMI due?', (event) => events.push(event))
  expect(fetch).toHaveBeenCalledTimes(2)
  const [first, second] = keys(fetch)
  expect(first).toBeTruthy()
  expect(second).toBe(first)
  // Both attempts reach the page in order; the second stream starts over with its own meta.
  expect(events.map((e) => e.event)).toEqual(['accepted', 'meta', 'delta', 'accepted', 'meta', 'delta', 'done'])
})

test('a stream that ends without done or refused is retried, then reported as interrupted', async () => {
  const fetch = serve(
    sse([accepted, meta, ['delta', { text: 'Your EMI' }]]),
    sse([accepted, meta, ['delta', { text: 'Your EMI' }]]),
  )
  await expect(send('When is my EMI due?', () => undefined)).rejects.toMatchObject({ status: 0, code: 'interrupted' })
  expect(fetch).toHaveBeenCalledTimes(2)
})

test('a finished or refused stream is not retried', async () => {
  let fetch = serve(sse([accepted, meta, ['delta', { text: 'Hi' }], done]))
  await send('Hi', () => undefined)
  expect(fetch).toHaveBeenCalledTimes(1)
  const refused = ['refused', { status: 403, code: 'policy_blocked', message: 'No.', call_id: 'c1', retry_at: null, resets_on: null }] as const // prettier-ignore
  fetch = serve(sse([accepted, refused]))
  await send('Hi', () => undefined)
  expect(fetch).toHaveBeenCalledTimes(1)
})
