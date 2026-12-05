// An effect may return a cleanup function and nothing else. With an expression
// body it returns whatever the expression does, and scrollIntoView returns a
// Promise in current Chrome: React would call it as the cleanup and the app
// would go blank. So every effect gets a block body.

import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

import { test } from 'vitest'

const SRC = fileURLToPath(new URL('..', import.meta.url))
const EFFECT = /\buse(?:Layout|Insertion)?Effect\s*\(/g
const BLOCK = /^\s*\(\s*\)\s*=>\s*\{/

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return sources(path)
    return /\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [path] : []
  })
}

test('every effect has a block body', () => {
  const found: string[] = []
  let effects = 0
  for (const file of sources(SRC)) {
    const text = readFileSync(file, 'utf8')
    for (const match of text.matchAll(EFFECT)) {
      effects += 1
      if (!BLOCK.test(text.slice(match.index + match[0].length))) {
        const line = text.slice(0, match.index).split('\n').length
        found.push(`${relative(SRC, file)}:${line}`)
      }
    }
  }
  assert.ok(effects > 0, 'no effects found: the scan is looking in the wrong place')
  assert.deepEqual(found, [], `effects without a block body: ${found.join(', ')}`)
})
