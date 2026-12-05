import type { ReactNode } from 'react'

import { blocks, type Inline } from '../lib/markdown.ts'

function parts(items: Inline[]): ReactNode[] {
  return items.map((part, index) =>
    part.kind === 'bold' ? (
      <strong key={index}>{part.text}</strong>
    ) : part.kind === 'code' ? (
      <code key={index} className="rounded bg-sand px-1 text-[0.9em]">
        {part.text}
      </code>
    ) : (
      <span key={index} className="whitespace-pre-wrap">
        {part.text}
      </span>
    ),
  )
}

/** The model's answer, as text: React escapes every string it is given. */
export function Answer({ text }: { text: string }) {
  return (
    <div className="flex flex-col gap-2 leading-relaxed">
      {blocks(text).map((block, index) =>
        block.kind === 'paragraph' ? (
          <p key={index}>{parts(block.parts)}</p>
        ) : block.ordered ? (
          <ol key={index} className="list-decimal pl-5">
            {block.items.map((item, i) => (
              <li key={i}>{parts(item)}</li>
            ))}
          </ol>
        ) : (
          <ul key={index} className="list-disc pl-5">
            {block.items.map((item, i) => (
              <li key={i}>{parts(item)}</li>
            ))}
          </ul>
        ),
      )}
    </div>
  )
}
