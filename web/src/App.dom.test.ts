// @vitest-environment jsdom
// The whole app in a DOM, with Element.scrollIntoView returning a Promise as it
// does in current Chrome. An effect that returned it would make React call the
// Promise as its cleanup on the next message and unmount the app to a blank page.

import assert from 'node:assert/strict'

import { createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterAll, test } from 'vitest'

import App from './App.tsx'

// Driven as a browser drives it, outside act(): React must not expect act here.
;(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = false
Element.prototype.scrollIntoView = function () {
  return Promise.resolve() as unknown as undefined
}

const errors: unknown[][] = []
const consoleError = console.error
console.error = (...args: unknown[]) => {
  errors.push(args)
}

const profile = { id: 'personal', title: 'Personal loan', summary: '₹3,00,000 over 36 months' }
const borrower = { profile, consent_training: false, created_at: '2026-11-29T10:00:00Z' }
const sources = [{ id: 'emi-dates#1', title: 'EMI dates', text: 'Your EMI is due on the date in your loan agreement.' }]
const allowance = { used: 0, limit: 20000, left: 20000, resets_on: '2026-12-01', share: 0, warning: false, exhausted: false, by_reason: [] }  // prettier-ignore
let allowanceReads = 0
let signedIn = true

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
}

function stream(...items: [string, unknown][]): Response {
  const text = items.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('')
  return new Response(text, { headers: { 'content-type': 'text/event-stream' } })
}

;(globalThis as Record<string, unknown>).fetch = async (input: unknown, init?: RequestInit) => {
  const route = `${init?.method ?? 'GET'} ${String(input)}`
  switch (route) {
    case 'GET /api/session':
      return json({ borrower: signedIn ? borrower : null, profiles: [profile], max_message_chars: 2000 })
    case 'GET /api/conversation':
      return json({ messages: [] })
    case 'GET /api/allowance':
      // The first read after an answer misses it, as when the gateway has not yet
      // recorded the stream; the read a moment later sees it.
      allowanceReads += 1
      return json(allowanceReads <= 2 ? allowance : { ...allowance, used: 420, left: 19580, share: 0.021 })
    case 'GET /api/my-data/report':
      return json({ status: null, report: null })
    case 'POST /api/messages':
      return stream(
        ['accepted', { message_id: 'm1', sources }],
        ['meta', { call_id: 'c1', outcome: 'allowed', redacted_types: [], allowance_warning: false }],
        ['delta', { text: 'Your EMI is due on the 5th.' }],
        ['done', { message_id: 'm2', finish_reason: 'stop' }],
      )
    case 'POST /api/my-data/erase':
      signedIn = false
      return json({ reference: 'dr-1' })
    default:
      return json({ error: { code: 'not_found', message: 'Not found.' } }, 404)
  }
}

const uncaught: unknown[] = []

afterAll(() => {
  console.error = consoleError
})

async function until(check: () => boolean, what: string): Promise<void> {
  for (let i = 0; i < 300; i++) {
    if (check()) return
    await new Promise((resolve) => setTimeout(resolve, 10))
  }
  assert.fail(`timed out waiting for ${what}`)
}

function button(label: string): HTMLButtonElement | undefined {
  const found = [...document.querySelectorAll('button')].filter((b) => b.textContent?.trim() === label)
  return found[found.length - 1]
}

test('sending a message and deleting everything keep the app on screen', async () => {
  const root = document.createElement('div')
  root.id = 'root'
  document.body.replaceChildren(root)
  const shows = (text: string) => root.textContent?.includes(text) ?? false
  createRoot(root, { onUncaughtError: (error) => uncaught.push(error) }).render(createElement(App))

  await until(() => Boolean(document.getElementById('composer')), 'the composer')
  const box = document.getElementById('composer') as HTMLTextAreaElement
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set?.call(box, 'When is my EMI due?')
  box.dispatchEvent(new Event('input', { bubbles: true }))
  await until(() => button('Send')?.disabled === false, 'the send button')
  button('Send')?.click()

  await until(() => shows('Your EMI is due on the 5th.'), 'the answer')
  assert.ok(shows('Sources: EMI dates'))
  // The meter moves without a reload.
  await until(() => shows('420 of 20,000 tokens used'), 'the allowance meter to update')
  assert.deepEqual(uncaught, [])

  button('Delete everything')?.click()
  await until(() => shows('Keep my data'), 'the confirmation')
  button('Delete everything')?.click()
  await until(() => shows('Your chats are deleted'), 'the erased page')
  assert.deepEqual(uncaught, [])
  assert.deepEqual(errors, [])
})
