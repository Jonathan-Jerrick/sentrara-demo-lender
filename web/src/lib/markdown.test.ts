import { expect, test } from 'vitest'

import { blocks } from './markdown.ts'

test('a list straight after an introductory line is still a list', () => {
  expect(blocks('Steps:\n1. Open the app\n2. Pay the **EMI**')).toEqual([
    { kind: 'paragraph', parts: [{ kind: 'text', text: 'Steps:' }] },
    {
      kind: 'list',
      ordered: true,
      items: [
        [{ kind: 'text', text: 'Open the app' }],
        [{ kind: 'text', text: 'Pay the ' }, { kind: 'bold', text: 'EMI' }],
      ],
    },
  ])
})

test('paragraph, bullets, numbers and paragraph again in one chunk come out in order', () => {
  const out = blocks('You can:\n- pay early\n- pay late\n1. first\nThat is all.')
  expect(out.map((b) => (b.kind === 'list' ? `${b.ordered ? 'ol' : 'ul'}:${b.items.length}` : 'p'))).toEqual([
    'p',
    'ul:2',
    'ol:1',
    'p',
  ])
})

test('a list on its own and plain paragraphs are unchanged', () => {
  expect(blocks('- a\n- b')).toEqual([
    { kind: 'list', ordered: false, items: [[{ kind: 'text', text: 'a' }], [{ kind: 'text', text: 'b' }]] },
  ])
  expect(blocks('one\ntwo\n\nthree')).toEqual([
    { kind: 'paragraph', parts: [{ kind: 'text', text: 'one\ntwo' }] },
    { kind: 'paragraph', parts: [{ kind: 'text', text: 'three' }] },
  ])
})
