// @vitest-environment jsdom
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'

import { Consent } from './Side.tsx'

const borrower = {
  profile: { id: 'personal', title: 'Personal loan', summary: '₹3,00,000 over 36 months' },
  consent_training: false,
  created_at: '2026-11-29T10:00:00Z',
}

test('consent stays as it was while the change is saved', async () => {
  let finish: () => void = () => undefined
  render(<Consent borrower={borrower} onChange={() => new Promise<void>((resolve) => (finish = resolve))} />)
  const box = screen.getByRole('checkbox')
  await userEvent.click(box)
  expect(box).not.toBeChecked()
  expect(box).toBeDisabled()
  await act(async () => finish())
  expect(box).toBeEnabled()
})

test('a consent change that fails says so beside the checkbox and keeps the old value', async () => {
  render(<Consent borrower={borrower} onChange={() => Promise.reject({ status: 503, message: 'Busy.' })} />)
  const box = screen.getByRole('checkbox')
  await userEvent.click(box)
  expect(await screen.findByRole('alert')).toHaveTextContent('did not save')
  expect(box).not.toBeChecked()
  expect(box).toBeEnabled()
})
