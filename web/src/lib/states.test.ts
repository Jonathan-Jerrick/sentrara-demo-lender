import assert from 'node:assert/strict'
import { test } from 'vitest'

import { blocks } from './markdown.ts'
import {
  type Allowance,
  allowanceView,
  composer,
  disputeLabel,
  redactionNotice,
  refusalView,
  reportView,
  TOO_LONG,
} from './states.ts'

const now = new Date('2026-11-29T10:00:00Z')
const allowance = (over: Partial<Allowance>): Allowance => ({
  used: 0,
  limit: 4000,
  left: 4000,
  resets_on: '2026-12-01',
  share: 0,
  warning: false,
  exhausted: false,
  by_reason: [],
  ...over,
})

test('a policy refusal shows the rule’s message and can be disputed', () => {
  const view = refusalView({ code: 'policy_blocked', message: 'Please contact support.', retry_at: null, resets_on: null })
  assert.equal(view.body, 'Please contact support.')
  assert.equal(view.disputable, true)
})

test('too long to check is explained and is not a dispute', () => {
  const view = refusalView({ code: 'policy_blocked', message: TOO_LONG, retry_at: null, resets_on: null })
  assert.equal(view.title, 'Too long to check')
  assert.equal(view.disputable, false)
})

test('a suspension closes the composer and says until when, in IST', () => {
  const state = composer(
    [{ code: 'customer_suspended', message: 'Try again then.', retry_at: '2026-11-30T08:45:00Z', resets_on: null }],
    null,
    null,
    now,
  )
  assert.equal(state.open, false)
  if (!state.open) {
    assert.equal(state.reason, 'suspended')
    assert.match(state.explanation, /2:15 pm IST on 30 Nov/)
  }
})

test('a lifted suspension opens the composer again', () => {
  const state = composer(
    [{ code: 'customer_suspended', message: '', retry_at: '2026-11-29T09:00:00Z', resets_on: null }],
    null,
    null,
    now,
  )
  assert.deepEqual(state, { open: true })
})

test('an exhausted allowance closes the composer until it resets', () => {
  const state = composer([], allowance({ used: 4000, share: 1, exhausted: true, left: 0 }), null, now)
  assert.equal(state.open, false)
  if (!state.open) assert.match(state.explanation, /resets on 1 December/)
})

test('the demo resting closes the composer until midnight', () => {
  const state = composer([], null, { message: 'The demo is resting until midnight IST.', until: '2026-11-29T18:30:00Z' }, now)
  assert.equal(state.open, false)
  if (!state.open) assert.equal(state.reason, 'resting')
})

test('the meter warns at 80% and is full at 100%', () => {
  assert.equal(allowanceView(allowance({ used: 3300, share: 0.825, warning: true })).tone, 'warn')
  assert.equal(allowanceView(allowance({ used: 1000, share: 0.25 })).tone, 'calm')
  const full = allowanceView(allowance({ used: 4000, share: 1, exhausted: true }))
  assert.equal(full.tone, 'full')
  assert.match(full.line, /4,000 of 4,000 tokens used, resets 1 December/)
})

test('a dispute reads open, then resolved', () => {
  assert.match(disputeLabel({ status: 'open', reason: 'other' }) ?? '', /look at this/)
  assert.match(disputeLabel({ status: 'upheld', reason: 'other' }) ?? '', /you were right/)
  assert.match(disputeLabel({ status: 'rejected', reason: 'other' }) ?? '', /stands/)
  assert.equal(disputeLabel(null), null)
})

test('the redaction notice names the categories, never a value', () => {
  assert.equal(redactionNotice(['pan']), 'Your PAN was removed before this reached the assistant.')
  assert.equal(
    redactionNotice(['aadhaar', 'pan']),
    'Your Aadhaar number and PAN were removed before this reached the assistant.',
  )
  assert.equal(redactionNotice([]), null)
})

test('an answer with a script tag and an onerror image stays text', () => {
  const answer = 'Here:\n\n<script>alert(1)</script>\n\n<img src=x onerror=alert(2)> and **bold**'
  const out = blocks(answer)
  const texts = out.flatMap((b) => (b.kind === 'paragraph' ? b.parts : b.items.flat()))
  assert.ok(texts.some((p) => p.kind === 'text' && p.text === '<script>alert(1)</script>'))
  assert.ok(texts.some((p) => p.kind === 'text' && p.text.includes('<img src=x onerror=alert(2)>')))
  assert.ok(texts.some((p) => p.kind === 'bold' && p.text === 'bold'))
  // Tokens carry text only: there is no HTML kind to render.
  assert.ok(texts.every((p) => ['text', 'bold', 'code'].includes(p.kind)))
})

test('lists come out as lists', () => {
  const [list] = blocks('- first\n- second **two**')
  assert.ok(list && list.kind === 'list' && list.items.length === 2 && !list.ordered)
})

test('the report reads as plain lines, and an overturned refusal says so', () => {
  const view = reportView({
    generated_at: '2026-11-29T10:00:00Z',
    calls: [
      { time: '2026-11-29T09:00:00Z', outcome: 'answered', reason: 'Answered.', reviewed: null, removed: [], tokens: 1234 },
      { time: '2026-11-29T09:05:00Z', outcome: 'redacted', reason: 'We removed your PAN.', removed: ['PAN number'], tokens: 300 },
      { time: '2026-11-29T09:10:00Z', outcome: 'blocked', reason: "I can't help with that request here.",
        reviewed: 'Reviewed: this should not have been refused.', removed: [], tokens: 0 },
    ],
    training_text: [{}, {}],
    note: 'Your conversations themselves are kept by the company’s own app.',
  })  // prettier-ignore
  assert.equal(view.calls.length, 3)
  assert.equal(view.calls[0]?.time, '2:30 pm IST on 29 Nov')
  assert.equal(view.calls[0]?.tokens, '1,234')
  assert.equal(view.calls[0]?.removed, 'Nothing')
  assert.equal(view.calls[1]?.happened, 'Answered, with personal data removed')
  assert.equal(view.calls[1]?.removed, 'PAN number')
  assert.equal(view.calls[2]?.happened, 'Not answered')
  assert.equal(view.calls[2]?.reviewed, 'Reviewed: this should not have been refused.')
  assert.equal(view.trainingCount, 2)
  // An older report without the field still reads.
  assert.equal(reportView({ calls: [{ time: '2026-11-29T09:00:00Z', outcome: 'blocked', reason: 'No.' }] }).calls[0]?.reviewed, null)
})
