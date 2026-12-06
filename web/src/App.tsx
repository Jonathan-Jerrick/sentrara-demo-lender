import { useCallback, useEffect, useRef, useState } from 'react'

import { ComposerBox, MessageView } from './components/Chat.tsx'
import { Consent, Meter, MyData, type ReportState } from './components/Side.tsx'
import {
  type Allowance,
  api,
  type ApiError,
  type Message,
  post,
  put,
  send,
  type Session,
  type StreamEvent,
} from './lib/api.ts'
import { composer, type Refusal } from './lib/states.ts'

const BANNER = "A demo of a fictional lender. Please don't enter real personal details."
const POLL_MS = 10_000
// Sentrara records a streamed call just after its last byte, so the meter
// read at the end of an answer can miss it; it is read again a moment later.
const ALLOWANCE_RECHECK_MS = 1_500

function Banner() {
  return (
    <div className="bg-gold-soft px-4 py-2 text-center text-sm font-medium text-gold" role="note">
      {BANNER}
    </div>
  )
}

function Header({ onNewChat, busy = false }: { onNewChat?: () => void; busy?: boolean }) {
  return (
    <header className="flex items-center justify-between gap-3 px-4 py-3 sm:px-6">
      <div className="flex items-center gap-2.5">
        <span aria-hidden="true" className="grid size-9 place-items-center rounded-xl bg-teal text-lg font-bold text-white">
          D
        </span>
        <div>
          <p className="font-bold leading-tight">Demo Lender</p>
          <p className="text-xs text-ink-2">Borrower help</p>
        </div>
      </div>
      {onNewChat && (
        <button className="btn btn-quiet" onClick={onNewChat} disabled={busy}>
          New chat
        </button>
      )}
    </header>
  )
}

function Start({ session, onStarted }: { session: Session; onStarted: () => Promise<void> }) {
  const [profile, setProfile] = useState('personal')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <main className="mx-auto flex w-full max-w-xl flex-col gap-5 px-4 py-8">
      <div>
        <h1 className="text-2xl font-bold">Questions about your loan?</h1>
        <p className="mt-1 text-ink-2">
          Start as a new borrower: you get a private, made-up account in this browser only. It is
          deleted after 7 days without use. There is nothing to sign up for.
        </p>
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-semibold">Pick a loan to try it with</legend>
        {session.profiles.map((p) => (
          <label
            key={p.id}
            className={`card flex cursor-pointer items-center gap-3 p-3 ${profile === p.id ? 'border-teal ring-2 ring-teal/20' : ''}`}
          >
            <input
              type="radio"
              name="profile"
              value={p.id}
              checked={profile === p.id}
              onChange={() => setProfile(p.id)}
              className="accent-teal"
            />
            <span>
              <span className="font-semibold">{p.title}</span>
              <span className="block text-sm text-ink-2">{p.summary}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {error && <p className="text-sm text-clay">{error}</p>}
      <button
        className="btn btn-primary py-3 text-base"
        disabled={busy}
        onClick={async () => {
          setBusy(true)
          setError(null)
          try {
            await post('/api/borrowers', { profile })
            await onStarted()
          } catch (failure) {
            setError((failure as ApiError).message)
          } finally {
            setBusy(false)
          }
        }}
      >
        Start as a new borrower
      </button>
    </main>
  )
}

function Erased({ reference, onAgain }: { reference: string; onAgain: () => void }) {
  return (
    <main className="mx-auto flex max-w-xl flex-col gap-3 px-4 py-10">
      <h1 className="text-2xl font-bold">Your chats are deleted</h1>
      <p className="text-ink-2">
        Everything this app held about you is gone. Demo Lender's privacy team will also erase what
        its assistant service holds. Request reference: <span className="font-mono">{reference}</span>
      </p>
      <button className="btn btn-primary self-start" onClick={onAgain}>
        Start as a new borrower
      </button>
    </main>
  )
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [allowance, setAllowance] = useState<Allowance | null>(null)
  const [report, setReport] = useState<ReportState>({ status: null, report: null })
  const [limited, setLimited] = useState<{ message: string; until: string } | null>(null)
  const [sending, setSending] = useState(false)
  // A new chat starts with an empty composer.
  const [chat, setChat] = useState(0)
  const [failure, setFailure] = useState<string | null>(null)
  const [erased, setErased] = useState<string | null>(null)
  const [erasing, setErasing] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)
  // Bumped when the borrower goes; a late answer for the old one is ignored.
  const generation = useRef(0)
  const recheck = useRef<ReturnType<typeof setTimeout> | null>(null)

  const load = useCallback(async () => {
    const fresh = await api<Session>('/api/session')
    setSession(fresh)
    if (fresh.borrower) {
      const conversation = await api<{ messages: Message[] }>('/api/conversation')
      setMessages(conversation.messages)
      api<Allowance>('/api/allowance').then(setAllowance, () => setAllowance(null))
      api<ReportState>('/api/my-data/report').then(setReport, () => undefined)
    }
  }, [])

  useEffect(() => {
    load().catch(() => setFailure('Cannot reach the server. Reload to try again.'))
  }, [load])

  // A block body: scrollIntoView returns a Promise in current Chrome, and an
  // effect that returns anything but a function makes React call it on cleanup.
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'end' })
  }, [messages.length])

  // A dispute's outcome and a report arrive later: polled while one is waiting.
  const waiting =
    messages.some((m) => m.dispute?.status === 'open') ||
    (report.status !== null && !report.report && !['rejected', 'expired'].includes(report.status))
  useEffect(() => {
    if (!waiting) return
    // Each read on its own: a failed one is tried again on the next tick.
    const timer = setInterval(() => {
      api<{ disputes: Record<string, Message['dispute']> }>('/api/disputes').then(
        ({ disputes }) =>
          setMessages((current) => current.map((m) => (disputes[m.id] ? { ...m, dispute: disputes[m.id] ?? null } : m))),
        () => undefined,
      )
      api<ReportState>('/api/my-data/report').then(setReport, () => undefined)
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [waiting])

  if (failure && !session) {
    return (
      <>
        <Banner />
        <p className="p-6 text-center text-clay">{failure}</p>
      </>
    )
  }
  if (!session) {
    return (
      <>
        <Banner />
        <p className="p-6 text-center text-ink-2">Loading…</p>
      </>
    )
  }
  if (erased) {
    return (
      <>
        <Banner />
        <Header />
        <Erased
          reference={erased}
          onAgain={() => {
            // Nothing of the erased borrower carries over to the next one.
            setErased(null)
            setMessages([])
            setReport({ status: null, report: null })
            setAllowance(null)
            setLimited(null)
            void load()
          }}
        />
      </>
    )
  }
  if (!session.borrower) {
    return (
      <>
        <Banner />
        <Header />
        <Start session={session} onStarted={load} />
      </>
    )
  }

  const borrower = session.borrower
  const refusals = messages.map((m) => m.refusal).filter((r): r is Refusal => r !== null)
  const state = composer(refusals, allowance, limited)

  const ask = async (text: string): Promise<boolean> => {
    setSending(true)
    setFailure(null)
    const now = new Date().toISOString()
    let userId = `pending-${now}`
    let replyId = `reply-${now}`
    let accepted = false
    setMessages((m) => [
      ...m,
      { id: userId, role: 'user', text, created_at: now, call_id: null, outcome: null, redacted_types: [],
        sources: [], refusal: null, finish_reason: null, dispute: null },
    ])  // prettier-ignore
    const update = (id: string, change: Partial<Message>) =>
      setMessages((m) => m.map((x) => (x.id === id ? { ...x, ...change } : x)))
    try {
      await send(text, (event: StreamEvent) => {
        if (event.event === 'accepted') {
          accepted = true
          update(userId, { id: event.data.message_id, sources: event.data.sources })
          userId = event.data.message_id
        } else if (event.event === 'meta') {
          update(userId, { call_id: event.data.call_id, redacted_types: event.data.redacted_types })
          // The ids as they are now: React may run these updaters after a later
          // event in the same chunk ('done') has already moved them on.
          const [reply, asked] = [replyId, userId]
          setMessages((m) => {
            const fresh: Message = {
              id: reply, role: 'assistant', text: '', created_at: now, call_id: event.data.call_id,
              outcome: event.data.outcome, redacted_types: [], sources: m.find((x) => x.id === asked)?.sources ?? [],
              refusal: null, finish_reason: null, dispute: null,
            }  // prettier-ignore
            // A retried stream sends its answer again from the start: it replaces the partial one.
            return m.some((x) => x.id === reply) ? m.map((x) => (x.id === reply ? fresh : x)) : [...m, fresh]
          })
        } else if (event.event === 'delta') {
          const reply = replyId
          setMessages((m) => m.map((x) => (x.id === reply ? { ...x, text: x.text + event.data.text } : x)))
        } else if (event.event === 'done') {
          update(replyId, { id: event.data.message_id, finish_reason: event.data.finish_reason })
          replyId = event.data.message_id
        } else if (event.event === 'refused') {
          update(userId, {
            call_id: event.data.call_id,
            refusal: { code: event.data.code, message: event.data.message, retry_at: event.data.retry_at,
                       resets_on: event.data.resets_on },
          })  // prettier-ignore
        }
      })
      const asked = generation.current
      const refresh = () =>
        api<Allowance>('/api/allowance').then(
          (fresh) => {
            if (generation.current === asked) setAllowance(fresh)
          },
          () => undefined,
        )
      void refresh()
      if (recheck.current) clearTimeout(recheck.current)
      recheck.current = setTimeout(() => void refresh(), ALLOWANCE_RECHECK_MS)
      // Answered or refused, the message is in the chat now.
      return true
    } catch (error) {
      const problem = error as ApiError
      if (accepted) {
        // The server has the message: show what it kept. Awaited while still
        // sending, so the reload cannot overwrite a message sent after it.
        await api<{ messages: Message[] }>('/api/conversation').then(
          (conversation) => setMessages(conversation.messages),
          () => undefined,
        )
      } else {
        setMessages((m) => m.filter((x) => x.id !== userId))
      }
      if (problem.status === 429 && problem.retryAfter) {
        setLimited({ message: problem.message, until: new Date(Date.now() + problem.retryAfter * 1000).toISOString() })
      } else {
        setFailure(problem.message)
      }
      // In the chat only if the server took it; otherwise it stays to be sent again.
      return accepted
    } finally {
      setSending(false)
    }
  }

  return (
    <>
      <Banner />
      {/* Not while an answer streams (it would land in the new chat) or an erase is pending. */}
      <Header
        busy={sending || erasing}
        onNewChat={async () => {
          // Emptied at once, so a draft typed while the new chat is made is kept.
          setChat((n) => n + 1)
          await post('/api/conversations')
          setMessages([])
        }}
      />
      <div className="mx-auto grid w-full max-w-6xl gap-4 px-4 pb-6 sm:px-6 lg:grid-cols-[1fr_300px]">
        <main className="flex min-h-[70vh] flex-col gap-3">
          <p className="text-sm text-ink-2">
            {borrower.profile.title} · {borrower.profile.summary}
          </p>
          <section className="flex flex-1 flex-col gap-4" aria-live="polite" aria-label="Conversation">
            {erasing && <div className="card p-5 text-sm text-ink-2">Deleting your chats…</div>}
            {!erasing && messages.length === 0 && (
              <div className="card p-5 text-sm text-ink-2">
                Ask anything about your loan: your EMI date, fees, closing early, your NACH mandate, KYC.
                Answers come from Demo Lender's policies, shown as sources.
              </div>
            )}
            {!erasing && messages.map((message) => (
              <MessageView
                key={message.id}
                message={message}
                onDispute={async (id, reason) => {
                  const filed = await post<{ status: string; reason: string }>(`/api/messages/${id}/dispute`, { reason })
                  setMessages((m) => m.map((x) => (x.id === id ? { ...x, dispute: filed } : x)))
                }}
              />
            ))}
            <div ref={bottom} />
          </section>
          {failure && <p className="text-sm text-clay" role="alert">{failure}</p>}
          {/* Hidden, not unmounted, so a draft survives an erase that fails. */}
          <div hidden={erasing}>
            <ComposerBox key={chat} state={state} max={session.max_message_chars} sending={sending} onSend={ask} />
          </div>
        </main>
        <aside className="flex flex-col gap-4">
          <div className="card p-4">
            <Meter allowance={allowance} />
          </div>
          <div className="card p-4">
            <Consent
              borrower={borrower}
              onChange={async (training) => {
                const updated = await put<Session['borrower']>('/api/consent', { training })
                setSession({ ...session, borrower: updated })
              }}
            />
          </div>
          <div className="card p-4">
            <MyData
              report={report}
              onReport={async () => {
                const asked = await post<{ status: string }>('/api/my-data/report')
                setReport({ status: asked.status, report: null })
              }}
              onErase={async () => {
                // Hidden at once, and nothing new sent meanwhile; gone from the
                // server once the request is accepted. Hidden rather than cleared,
                // so a failed erase shows the messages as they are now.
                setErasing(true)
                try {
                  const done = await post<{ reference: string }>('/api/my-data/erase')
                  generation.current += 1
                  // No late read for a borrower that no longer exists (it would 401).
                  if (recheck.current) clearTimeout(recheck.current)
                  setErased(done.reference)
                  setSession({ ...session, borrower: null })
                } catch (error) {
                  setFailure((error as ApiError).message)
                } finally {
                  setErasing(false)
                }
              }}
            />
          </div>
        </aside>
      </div>
    </>
  )
}
