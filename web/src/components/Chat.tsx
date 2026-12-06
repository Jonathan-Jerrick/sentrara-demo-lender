import { useState } from 'react'

import type { Message } from '../lib/api.ts'
import { type Composer, disputeLabel, REASONS, redactionNotice, refusalView } from '../lib/states.ts'
import { Answer } from './Answer.tsx'

export function MessageView({
  message,
  onDispute,
}: {
  message: Message
  onDispute: (id: string, reason: string) => Promise<void>
}) {
  const [choosing, setChoosing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const mine = message.role === 'user'
  const notice = redactionNotice(message.redacted_types)
  const refusal = message.refusal ? refusalView(message.refusal) : null
  const disputed = disputeLabel(message.dispute)
  return (
    <div className={`flex flex-col gap-1.5 ${mine ? 'items-end' : 'items-start'}`}>
      <div
        className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-[15px] ${
          mine ? 'rounded-br-md bg-teal text-white' : 'rounded-bl-md border border-sand bg-card'
        }`}
      >
        {mine ? <p className="whitespace-pre-wrap">{message.text}</p> : <Answer text={message.text} />}
        {message.finish_reason === 'content_filter' && (
          <p className="mt-2 text-sm text-clay">The rest of this answer was withheld.</p>
        )}
      </div>
      {notice && (
        <p className="flex max-w-[85%] items-center gap-1.5 text-xs text-ink-2">
          <span aria-hidden="true">🛡</span>
          {notice}
        </p>
      )}
      {!mine && message.sources.length > 0 && (
        <details className="max-w-[85%] text-xs text-ink-2">
          <summary className="cursor-pointer select-none">
            Sources: {[...new Set(message.sources.map((s) => s.title))].join(' · ')}
          </summary>
          <ul className="mt-1.5 flex flex-col gap-1.5">
            {message.sources.map((source) => (
              <li key={source.id} className="rounded-lg bg-sand/60 p-2">
                <span className="font-semibold">{source.title}.</span> {source.text}
              </li>
            ))}
          </ul>
        </details>
      )}
      {refusal && (
        <div className="max-w-[85%] rounded-2xl border border-clay/30 bg-clay-soft px-4 py-3 text-sm" role="status">
          <p className="font-semibold text-clay">{refusal.title}</p>
          <p className="mt-0.5 text-ink">{refusal.body}</p>
          {refusal.disputable && !disputed && (
            <div className="mt-2">
              {!choosing ? (
                <button className="btn btn-quiet px-3 py-1 text-xs" onClick={() => setChoosing(true)}>
                  This was a mistake
                </button>
              ) : (
                <fieldset className="flex flex-wrap gap-1.5">
                  <legend className="mb-1 text-xs text-ink-2">What happened?</legend>
                  {failed && <p className="w-full text-xs text-clay">That did not go through. Please try again.</p>}
                  {REASONS.map((reason) => (
                    <button
                      key={reason.code}
                      className="btn btn-quiet px-3 py-1 text-xs"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true)
                        try {
                          await onDispute(message.id, reason.code)
                          setChoosing(false)
                        } catch {
                          // Left open to try again; the reasons stay on screen.
                          setFailed(true)
                        } finally {
                          setBusy(false)
                        }
                      }}
                    >
                      {reason.label}
                    </button>
                  ))}
                </fieldset>
              )}
            </div>
          )}
          {disputed && <p className="mt-2 text-xs font-medium text-teal">{disputed}</p>}
        </div>
      )}
    </div>
  )
}

export function ComposerBox({
  state,
  max,
  sending,
  onSend,
}: {
  state: Composer
  max: number
  sending: boolean
  onSend: (text: string) => Promise<boolean>
}) {
  const [text, setText] = useState('')
  if (!state.open) {
    return (
      <div className="rounded-2xl border border-gold/30 bg-gold-soft p-4 text-sm" role="status">
        <p className="font-semibold text-gold">
          {state.reason === 'suspended'
            ? 'The assistant is unavailable for now'
            : state.reason === 'allowance'
              ? "This month's allowance is used up"
              : state.reason === 'resting'
                ? 'The demo is resting'
                : 'Slow down a little'}
        </p>
        <p className="mt-0.5">{state.explanation}</p>
      </div>
    )
  }
  const over = text.length > max
  return (
    <form
      className="card flex items-end gap-2 p-2"
      onSubmit={async (event) => {
        event.preventDefault()
        // Enter submits the form even while the Send button is disabled.
        if (sending || !text.trim() || over) return
        // Cleared once the message is in the chat, answered or refused; kept
        // when it never got there (too long to check, the network failed),
        // and kept if it was edited while this one was sending.
        const submitted = text
        if (await onSend(submitted.trim())) setText((current) => (current === submitted ? '' : current))
      }}
    >
      <label htmlFor="composer" className="sr-only">
        Your message
      </label>
      <textarea
        id="composer"
        className="max-h-40 min-h-11 flex-1 resize-none bg-transparent px-2 py-2 text-[15px] outline-none"
        placeholder="Ask about your loan, EMIs, fees…"
        rows={1}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault()
            event.currentTarget.form?.requestSubmit()
          }
        }}
      />
      <div className="flex flex-col items-end gap-1">
        <span className={`text-[11px] tabular-nums ${over ? 'text-clay' : 'text-ink-3'}`}>
          {text.length.toLocaleString('en-IN')}/{max.toLocaleString('en-IN')}
        </span>
        <button className="btn btn-primary" type="submit" disabled={sending || !text.trim() || over}>
          {sending ? 'Sending…' : 'Send'}
        </button>
      </div>
    </form>
  )
}
