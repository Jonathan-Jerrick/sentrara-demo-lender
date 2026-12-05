/** What the page shows for each state Sentrara can put a borrower in.
 * Pure functions, so the refusal, dispute and allowance states are tested
 * without a browser. */

export type Refusal = {
  code: string | null
  message: string | null
  retry_at: string | null
  resets_on: string | null
}

export type Dispute = { status: string; reason: string } | null

export type Allowance = {
  used: number
  limit: number | null
  left: number | null
  resets_on: string | null
  share: number
  warning: boolean
  exhausted: boolean
  by_reason: { label: string; share: number; tip: string | null }[]
}

export type Composer =
  | { open: true }
  | { open: false; reason: 'suspended' | 'allowance' | 'limited' | 'resting'; explanation: string; until: string | null }

export const TOO_LONG = 'Your message is too long for me to check. Please shorten it and try again.'

export const REASONS: { code: 'did_not_mean_that' | 'real_question' | 'other'; label: string }[] = [
  { code: 'did_not_mean_that', label: "I didn't mean that" },
  { code: 'real_question', label: 'This is a real question' },
  { code: 'other', label: 'Other' },
]

const IST: Intl.DateTimeFormatOptions = { timeZone: 'Asia/Kolkata' }

export function when(iso: string, locale = 'en-IN'): string {
  const date = new Date(iso)
  const time = date.toLocaleTimeString(locale, { ...IST, hour: 'numeric', minute: '2-digit' })
  const day = date.toLocaleDateString(locale, { ...IST, day: 'numeric', month: 'short' })
  return `${time} IST on ${day}`
}

export function day(isoDate: string, locale = 'en-IN'): string {
  return new Date(`${isoDate}T00:00:00+05:30`).toLocaleDateString(locale, {
    ...IST,
    day: 'numeric',
    month: 'long',
  })
}

/** Whether the borrower can write, and if not, why and until when. */
export function composer(
  refusals: Refusal[],
  allowance: Allowance | null,
  limited: { message: string; until: string } | null,
  now: Date = new Date(),
): Composer {
  if (limited && new Date(limited.until) > now) {
    const resting = limited.message.includes('resting')
    return {
      open: false,
      reason: resting ? 'resting' : 'limited',
      explanation: limited.message,
      until: limited.until,
    }
  }
  const last = refusals.at(-1)
  if (last?.code === 'customer_suspended' && last.retry_at && new Date(last.retry_at) > now) {
    return {
      open: false,
      reason: 'suspended',
      explanation: `The assistant is unavailable to you until ${when(last.retry_at)}. ${last.message ?? ''}`.trim(),
      until: last.retry_at,
    }
  }
  const resets = allowance?.exhausted ? allowance.resets_on : last?.code === 'allowance_exhausted' ? last.resets_on : null
  if (resets && new Date(`${resets}T00:00:00+05:30`) > now) {
    return {
      open: false,
      reason: 'allowance',
      explanation: `You've used this month's allowance. It resets on ${day(resets)}.`,
      until: resets,
    }
  }
  return { open: true }
}

/** How a refusal reads under the message it refused. */
export function refusalView(refusal: Refusal): { title: string; body: string; disputable: boolean } {
  switch (refusal.code) {
    case 'customer_suspended':
      return { title: 'Paused for now', body: refusal.message ?? '', disputable: false }
    case 'allowance_exhausted':
      return {
        title: 'Allowance used up',
        body: refusal.resets_on
          ? `You've used this month's allowance. It resets on ${day(refusal.resets_on)}.`
          : (refusal.message ?? ''),
        disputable: false,
      }
    case 'policy_blocked':
      if (refusal.message === TOO_LONG) {
        return { title: 'Too long to check', body: refusal.message, disputable: false }
      }
      return { title: 'Not sent to the assistant', body: refusal.message ?? '', disputable: true }
    default:
      return {
        title: 'Not answered',
        body: refusal.message ?? 'The assistant could not answer just now. Please try again.',
        disputable: false,
      }
  }
}

export function disputeLabel(dispute: Dispute): string | null {
  if (!dispute) return null
  switch (dispute.status) {
    case 'open':
      return 'Thanks. Someone at Demo Lender will look at this.'
    case 'upheld':
      return 'Reviewed: you were right, and this should not have been refused. Sorry.'
    case 'rejected':
      return 'Reviewed: the refusal stands. Contact support if you need more help.'
    default:
      return `Status: ${dispute.status}`
  }
}

/** The meter: how full, in words, and the warning at 80%. */
export function allowanceView(allowance: Allowance): {
  percent: number
  line: string
  tone: 'calm' | 'warn' | 'full'
} {
  const percent = Math.round(allowance.share * 100)
  if (allowance.limit === null) return { percent: 0, line: 'No monthly limit', tone: 'calm' }
  const resets = allowance.resets_on ? `, resets ${day(allowance.resets_on)}` : ''
  const line = `${allowance.used.toLocaleString('en-IN')} of ${allowance.limit.toLocaleString('en-IN')} tokens used${resets}`
  if (allowance.exhausted) return { percent: 100, line, tone: 'full' }
  return { percent, line, tone: allowance.warning ? 'warn' : 'calm' }
}

export const REDACTED_NAMES: Record<string, string> = {
  pan: 'PAN',
  aadhaar: 'Aadhaar number',
  card_number: 'card number',
  phone: 'phone number',
  email: 'email address',
  secret: 'secret key',
  name: 'name',
  address: 'address',
  dob: 'date of birth',
  passport_in: 'passport number',
}

export function redactionNotice(kinds: string[]): string | null {
  if (kinds.length === 0) return null
  const names = kinds.map((k) => REDACTED_NAMES[k] ?? k.replace(/_/g, ' '))
  const listed =
    names.length === 1 ? names[0] : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
  const plural = names.length > 1 ? 'were' : 'was'
  return `Your ${listed} ${plural} removed before this reached the assistant.`
}

/** Sentrara's access report, as it arrives. Older reports lack `reviewed`. */
export type AccessReport = {
  generated_at?: string
  calls?: { time: string; outcome: string; reason: string; reviewed?: string | null; removed?: string[]; tokens?: number }[]
  training_text?: unknown[]
  note?: string
}

const HAPPENED: Record<string, string> = {
  answered: 'Answered',
  redacted: 'Answered, with personal data removed',
  blocked: 'Not answered',
  refused: 'Not answered',
}

/** The report in plain words: each call's time, what happened, what was removed
 * and its tokens, and how many messages were kept for training. */
export function reportView(report: AccessReport, locale = 'en-IN'): {
  generated: string | null
  calls: { time: string; happened: string; reason: string; reviewed: string | null; removed: string; tokens: string }[]
  trainingCount: number
  note: string | null
} {
  return {
    generated: report.generated_at ? when(report.generated_at, locale) : null,
    calls: (report.calls ?? []).map((call) => ({
      time: when(call.time, locale),
      happened: HAPPENED[call.outcome] ?? call.outcome,
      reason: call.reason,
      reviewed: call.reviewed ?? null,
      removed: call.removed && call.removed.length > 0 ? call.removed.join(', ') : 'Nothing',
      tokens: (call.tokens ?? 0).toLocaleString(locale),
    })),
    trainingCount: report.training_text?.length ?? 0,
    note: report.note ?? null,
  }
}
