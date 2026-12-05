/** A tiny, safe subset of markdown for the assistant's answers: paragraphs,
 * bullet and numbered lists, **bold** and `code`. It produces tokens, not
 * HTML; the page turns them into React elements, so anything else in an
 * answer (a <script> tag, an <img onerror>) is shown as the text it is. */

export type Inline = { kind: 'text' | 'bold' | 'code'; text: string }
export type Block =
  | { kind: 'paragraph'; parts: Inline[] }
  | { kind: 'list'; ordered: boolean; items: Inline[][] }

const INLINE = /(\*\*[^*]+\*\*|`[^`]+`)/g

export function inline(text: string): Inline[] {
  const out: Inline[] = []
  for (const piece of text.split(INLINE)) {
    if (!piece) continue
    if (piece.startsWith('**') && piece.endsWith('**') && piece.length > 4) {
      out.push({ kind: 'bold', text: piece.slice(2, -2) })
    } else if (piece.startsWith('`') && piece.endsWith('`') && piece.length > 2) {
      out.push({ kind: 'code', text: piece.slice(1, -1) })
    } else {
      out.push({ kind: 'text', text: piece })
    }
  }
  return out
}

const BULLET = /^\s*[-*•]\s+/
const NUMBERED = /^\s*\d+[.)]\s+/

function lineKind(line: string): 'bullet' | 'numbered' | 'text' {
  return BULLET.test(line) ? 'bullet' : NUMBERED.test(line) ? 'numbered' : 'text'
}

export function blocks(source: string): Block[] {
  const out: Block[] = []
  for (const chunk of source.replace(/\r\n/g, '\n').split(/\n{2,}/)) {
    const lines = chunk.split('\n').filter((line) => line.trim() !== '')
    // Runs of the same kind of line, so "Steps:" straight above a list stays a paragraph.
    let start = 0
    while (start < lines.length) {
      const kind = lineKind(lines[start] ?? '')
      let end = start + 1
      while (end < lines.length && lineKind(lines[end] ?? '') === kind) end++
      const run = lines.slice(start, end)
      if (kind === 'text') {
        out.push({ kind: 'paragraph', parts: inline(run.join('\n')) })
      } else {
        out.push({
          kind: 'list',
          ordered: kind === 'numbered',
          items: run.map((line) => inline(line.replace(kind === 'bullet' ? BULLET : NUMBERED, ''))),
        })
      }
      start = end
    }
  }
  return out
}
