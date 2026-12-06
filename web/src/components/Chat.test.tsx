// @vitest-environment jsdom
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'

import { ComposerBox } from './Chat.tsx'

/** A composer whose sends stay pending until the test answers them. */
function composer() {
  let answer: (ok: boolean) => void = () => undefined
  const sent: string[] = []
  render(
    <ComposerBox
      state={{ open: true }}
      max={2000}
      sending={false}
      onSend={(text) => {
        sent.push(text)
        return new Promise<boolean>((resolve) => (answer = resolve))
      }}
    />,
  )
  return { box: screen.getByRole('textbox'), sent, answer: (ok: boolean) => act(async () => answer(ok)) }
}

test('a draft typed while the last message is sending survives its success', async () => {
  const { box, sent, answer } = composer()
  await userEvent.type(box, 'When is my EMI due?{Enter}')
  expect(sent).toEqual(['When is my EMI due?'])
  await userEvent.clear(box)
  await userEvent.type(box, 'And the fee?')
  await answer(true)
  expect(box).toHaveValue('And the fee?')
})

test('an unchanged draft is cleared once it is in the chat and kept when it never got there', async () => {
  const { box, answer } = composer()
  await userEvent.type(box, 'When is my EMI due?{Enter}')
  await answer(true)
  expect(box).toHaveValue('')

  await userEvent.type(box, 'Too long to check{Enter}')
  await answer(false)
  expect(box).toHaveValue('Too long to check')
})
