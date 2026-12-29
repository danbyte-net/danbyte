import type { LoopInput, LoopPoints } from "./cable-loops"
import { LOOP_SEGMENTS } from "./loop-mesh"
import type { SettleBounds } from "./loop-solve"
import type { LoopAnswer, LoopJob } from "./settle-worker"

/**
 * The page's one worker for hanging cords: a rack after another, so a hall
 * full of them neither starts a worker per rack nor lands its answers all
 * in one frame. It ends with the last view that uses it.
 */

/** With no answer by then the worker is given up (ms). */
const GIVE_UP_MS = 5000

interface Waiting {
  cords: readonly LoopInput[]
  bounds: SettleBounds
  done: (points: Map<string, LoopPoints> | null) => void
}

let users = 0
let worker: Worker | null = null
let busy: Waiting | null = null
let line: Waiting[] = []
let nextId = 0
let timer = 0

/** One more user of the worker; call what it returns to leave. */
export function holdLoopWorker(): () => void {
  users++
  return () => {
    if (--users > 0) return
    end()
    line = []
  }
}

/** Work out one rack's cords. `done` gets null when no worker can. Returns
 * how to call it off. */
export function askForLoops(
  cords: readonly LoopInput[],
  bounds: SettleBounds,
  done: Waiting["done"]
): () => void {
  const job: Waiting = { cords, bounds, done }
  line.push(job)
  advance()
  return () => {
    line = line.filter((j) => j !== job)
    // One being worked on is finished, and its answer dropped.
    if (busy === job) busy.done = () => {}
  }
}

function end() {
  window.clearTimeout(timer)
  if (worker) worker.onmessage = worker.onerror = null
  worker?.terminate()
  worker = null
  busy = null
}

/** The one being worked on gets nothing; the next has a new worker. */
function giveUp() {
  const job = busy
  end()
  job?.done(null)
  advance()
}

function advance() {
  if (busy) return
  const job = line.shift()
  if (!job) return
  if (!worker)
    try {
      worker = new Worker(new URL("./settle-worker.ts", import.meta.url), {
        type: "module",
      })
    } catch {
      job.done(null)
      advance()
      return
    }
  busy = job
  const id = ++nextId
  worker.onerror = giveUp
  worker.onmessage = (e: MessageEvent<LoopAnswer>) => {
    if (e.data.id !== id) return
    window.clearTimeout(timer)
    busy = null
    const size = LOOP_SEGMENTS + 1
    const { points } = e.data
    const got = new Map<string, LoopPoints>()
    job.cords.forEach((c, n) =>
      got.set(
        c.id,
        Array.from({ length: size }, (_, i) => {
          const at = (n * size + i) * 3
          return [points[at], points[at + 1], points[at + 2]]
        })
      )
    )
    job.done(got)
    advance()
  }
  timer = window.setTimeout(giveUp, GIVE_UP_MS)
  const ask: LoopJob = {
    id,
    cords: job.cords,
    segments: LOOP_SEGMENTS,
    bounds: job.bounds,
  }
  worker.postMessage(ask)
}
