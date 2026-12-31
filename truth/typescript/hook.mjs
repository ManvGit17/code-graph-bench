// Loaded before the tests (NODE_OPTIONS=--import). instrument.js put a call to __cgb at the start
// of every named function. Here the real call stack tells who called it.
//
// CGB_ROOT is the copy of the repo, CGB_OUT the folder for one raw-<process id>.jsonl per process:
//   {"c": 12, "t": "test/a.test.ts"}   function 12 ran while this test file was running
//   {"h": 12, "s": [frame, ...]}       the repo code on the stack, function 12 itself first
//   {"x": "..."}                       something this file did not expect
// frame = [file, line, column, is it a constructor, what was in between, function name]
// In between: 0 nothing, 1 only a generator's own next(), 2 library code or a built-in.
import { openSync, writeSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const root = process.env.CGB_ROOT.replaceAll('\\', '/').toLowerCase() + '/'
const out = openSync(`${process.env.CGB_OUT}/raw-${process.pid}.jsonl`, 'a')
const write = writeSync // kept, so a test that replaces parts of `fs` changes nothing here
const seen = new Set()
const RealError = Error // a test may put its own function in place of the global one
let vitestPrepare // see positions()

// The path inside the copy, or null for libraries, Node itself and built-ins.
const known = new Map()
function repoFile(name) {
  if (!name) return null
  if (!known.has(name)) known.set(name, inRepo(name))
  return known.get(name)
}

function inRepo(name) {
  let file = name.startsWith('file:') ? fileURLToPath(name) : name
  file = file.replaceAll('\\', '/').split('?')[0]
  if (!file.toLowerCase().startsWith(root)) return null
  file = file.slice(root.length)
  return file.includes('node_modules/') ? null : file
}

function record(row) {
  const line = JSON.stringify(row)
  if (seen.has(line)) return
  seen.add(line)
  write(out, line + '\n')
}

// Vitest runs a changed copy of each file and knows how to map a position back to the file.
// Its function for that is in Error.prepareStackTrace before any test starts. The first one seen is
// kept, because React and some tests change that setting for a while.
// It returns text: one "at name (file:line:column)" per frame.
function positions(error, sites) {
  if (!vitestPrepare) {
    return sites.map((s) => [s.getFileName(), s.getLineNumber(), s.getColumnNumber()])
  }
  const lines = String(vitestPrepare(error, sites)).split('\n').filter((l) => /^\s+at /.test(l))
  if (lines.length !== sites.length) return null
  return lines.map((l) => {
    const m = /(?:\(|at (?:async )?)([^()]+):(\d+):(\d+)\)?$/.exec(l)
    return m ? [m[1], Number(m[2]), Number(m[3])] : [null, 0, 0]
  })
}

function capture(limit) {
  const globalError = globalThis.Error
  const before = RealError.prepareStackTrace
  const beforeLimit = RealError.stackTraceLimit
  if (typeof before === 'function') vitestPrepare ??= before
  const error = {}
  try {
    if (globalError !== RealError) globalThis.Error = RealError // Node reads the setting from there
    RealError.stackTraceLimit = limit
    RealError.prepareStackTrace = (_, sites) => sites
    RealError.captureStackTrace(error, globalThis.__cgb)
    return [error, error.stack]
  } finally {
    RealError.prepareStackTrace = before
    RealError.stackTraceLimit = beforeLimit
    if (globalError !== RealError) globalThis.Error = globalError
  }
}

// `frames`: how much repo code to look for, the function itself included.
function enter(number, frames) {
  let error, sites, used
  for (const limit of [16, 400]) {
    ;[error, sites] = capture(limit)
    // While a stack text is being written, V8 gives no second stack. The only repo code that can run
    // then is a getter such as an error's `name`, read by whoever writes the text.
    if (!Array.isArray(sites)) return record({ x: `function ${number} ran while a stack text was being written` })
    // Functions waiting on an `await` come last, marked async. They did not make this call.
    const waiting = sites.findIndex((s) => s.isAsync())
    if (waiting >= 0) sites = sites.slice(0, waiting)
    used = []
    for (let i = 0; i < sites.length && used.length < frames; i++) {
      if (repoFile(sites[i].getScriptNameOrSourceURL())) used.push(i)
    }
    if (used.length === frames || waiting >= 0 || sites.length < limit) break
  }
  // The same function reached from the same places again: nothing new to say.
  const key = number + used.map((i) => {
    const s = sites[i]
    return `|${s.getScriptNameOrSourceURL()}:${s.getLineNumber()}:${s.getColumnNumber()}`
  }).join('')
  if (seen.has(key)) return
  seen.add(key)
  const mapped = positions(error, sites)
  if (!mapped) return record({ x: `could not read the stack of function ${number}` })
  let previous = -1
  record({
    h: number,
    s: used.map((i) => {
      const skipped = sites.slice(previous + 1, i)
      previous = i
      const own = (s) => s.isNative() || !s.getFileName()
      const between = !skipped.length ? 0
        : skipped.every((s) => own(s) && s.getFunctionName() === 'next') ? 1 : 2
      const [file, line, column] = mapped[i]
      return [repoFile(file), line, column - 1, sites[i].isConstructor(), between, sites[i].getFunctionName() || '']
    }),
  })
}

globalThis.__cgb = (number, frames = 2) => {
  const test = repoFile(globalThis.__vitest_worker__?.filepath ?? process.env.CGB_TEST_FILE)
  if (test && !seen.has(`${number} ${test}`)) {
    seen.add(`${number} ${test}`)
    record({ c: number, t: test })
  }
  try {
    enter(number, frames)
  } catch (problem) { // must never reach the repo's code: h3 answered such an error by trying again for ever
    try { record({ x: `the hook failed in function ${number}: ${problem}` }) } catch {}
  }
}
