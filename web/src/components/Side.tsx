import { useState } from 'react'

import type { Allowance, Borrower } from '../lib/api.ts'
import { type AccessReport, allowanceView, reportView } from '../lib/states.ts'

export function Meter({ allowance }: { allowance: Allowance | null }) {
  if (!allowance) return <p className="text-sm text-ink-3">Loading your allowance…</p>
  const view = allowanceView(allowance)
  const bar = view.tone === 'full' ? 'bg-clay' : view.tone === 'warn' ? 'bg-gold' : 'bg-teal'
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between">
        <h2 className="text-sm font-semibold">This month's allowance</h2>
        <span className="text-xs tabular-nums text-ink-2">{view.percent}%</span>
      </div>
      <div
        className="h-2.5 overflow-hidden rounded-full bg-sand"
        role="progressbar"
        aria-valuenow={view.percent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Allowance used"
      >
        <div className={`h-full ${bar}`} style={{ width: `${Math.min(view.percent, 100)}%` }} />
      </div>
      <p className="text-xs text-ink-2">{view.line}</p>
      {view.tone === 'warn' && (
        <p className="rounded-lg bg-gold-soft px-2.5 py-1.5 text-xs text-gold">
          You've used over 80% of this month's allowance.
        </p>
      )}
      {allowance.by_reason.length > 0 && (
        <ul className="flex flex-col gap-1 text-xs text-ink-2">
          {allowance.by_reason.map((reason) => (
            <li key={reason.label}>
              <span className="tabular-nums">{Math.round(reason.share * 100)}%</span> {reason.label}
              {reason.tip && <span className="block text-ink-3">Tip: {reason.tip}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function Consent({
  borrower,
  onChange,
}: {
  borrower: Borrower
  onChange: (training: boolean) => Promise<void>
}) {
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  return (
    <div className="flex flex-col gap-1.5">
      <label className="flex items-start gap-3 text-sm">
        {/* Controlled by the server's copy: it changes only once the server has saved it. */}
        <input
          type="checkbox"
          className="mt-1 size-4 accent-teal"
          checked={borrower.consent_training}
          disabled={busy}
          onChange={async (event) => {
            setBusy(true)
            setFailed(false)
            try {
              await onChange(event.target.checked)
            } catch {
              setFailed(true)
            } finally {
              setBusy(false)
            }
          }}
        />
        <span>
          <span className="font-semibold">Help improve the safety checks</span>
          <span className="block text-xs text-ink-2">
            Off by default. When on, messages with no personal details may be kept to train the
            checks. Turning it off asks for anything kept to be deleted.
          </span>
        </span>
      </label>
      {failed && (
        <p className="pl-7 text-xs text-clay" role="alert">
          That did not save. Please try again.
        </p>
      )}
    </div>
  )
}

export type ReportState = { status: string | null; report: AccessReport | null }

function Report({ report }: { report: AccessReport }) {
  const [raw, setRaw] = useState(false)
  const view = reportView(report)
  return (
    <div className="flex flex-col gap-2 rounded-lg bg-sand/60 p-2.5 text-xs">
      <p className="font-semibold">
        Your report{view.generated && <span className="font-normal text-ink-2"> · made {view.generated}</span>}
      </p>
      {view.calls.length === 0 ? (
        <p className="text-ink-2">No calls to the assistant are recorded for you.</p>
      ) : (
        // Boxes that scroll are focusable, so a keyboard can scroll them too.
        <ol className="flex max-h-72 flex-col gap-2 overflow-auto" tabIndex={0} aria-label="Calls in your report">
          {view.calls.map((call, index) => (
            <li key={index} className="rounded-md bg-card p-2">
              <p className="font-semibold">{call.time}</p>
              <p>
                {call.happened}: {call.reason}
              </p>
              {call.reviewed && <p className="font-medium text-teal">{call.reviewed}</p>}
              <p className="text-ink-2">
                Personal data removed: {call.removed} · {call.tokens} tokens
              </p>
            </li>
          ))}
        </ol>
      )}
      <p>
        Messages kept to train the safety checks: <span className="tabular-nums">{view.trainingCount}</span>
      </p>
      {view.note && <p className="text-ink-2">{view.note}</p>}
      <button className="self-start text-teal underline" onClick={() => setRaw((open) => !open)} aria-expanded={raw}>
        {raw ? 'Hide the raw report' : 'Show the raw report'}
      </button>
      {raw && (
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words" tabIndex={0} role="region" aria-label="Raw report">
          {JSON.stringify(report, null, 2)}
        </pre>
      )}
    </div>
  )
}

export function MyData({
  report,
  onReport,
  onErase,
}: {
  report: ReportState
  onReport: () => Promise<void>
  onErase: () => Promise<void>
}) {
  const [confirming, setConfirming] = useState(false)
  const pending = report.status !== null && !report.report && !['rejected', 'expired'].includes(report.status)
  return (
    <div className="flex flex-col gap-3 text-sm">
      <h2 className="font-semibold">My data</h2>
      <div className="flex flex-col gap-1.5">
        <button className="btn btn-quiet" onClick={onReport} disabled={pending}>
          {pending ? 'Report requested…' : 'Get my report'}
        </button>
        {pending && <p className="text-xs text-ink-2">Demo Lender's privacy team approves it; this page checks for it.</p>}
        {report.status === 'rejected' && <p className="text-xs text-clay">The request was not approved.</p>}
        {report.report && <Report report={report.report} />}
      </div>
      {!confirming ? (
        <button className="btn btn-quiet text-clay" onClick={() => setConfirming(true)}>
          Delete everything
        </button>
      ) : (
        <div className="rounded-lg border border-clay/30 bg-clay-soft p-2.5 text-xs">
          <p>This deletes your chats here now and asks Demo Lender to erase what its assistant service holds about you.</p>
          <div className="mt-2 flex gap-2">
            <button className="btn bg-clay px-3 py-1 text-xs text-white" onClick={onErase}>
              Delete everything
            </button>
            <button className="btn btn-quiet px-3 py-1 text-xs" onClick={() => setConfirming(false)}>
              Keep my data
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
