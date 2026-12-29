import type { LoopInput } from "./cable-loops"
import { SETTLE_BUDGET_MS, solveLoops } from "./loop-solve"
import type { SettleBounds } from "./loop-solve"

/** Works out a rack's hanging cords off the page's own thread. */

export interface LoopJob {
  id: number
  cords: readonly LoopInput[]
  segments: number
  bounds: SettleBounds
}
export interface LoopAnswer {
  id: number
  /** Every cord's points, x, y, z, in the job's order. */
  points: Float32Array
}

const port = self as unknown as {
  onmessage: ((e: MessageEvent<LoopJob>) => void) | null
  postMessage: (a: LoopAnswer, transfer: Transferable[]) => void
}
port.onmessage = ({ data: { id, cords, segments, bounds } }) => {
  const until = performance.now() + SETTLE_BUDGET_MS
  const got = solveLoops(
    cords,
    segments,
    bounds,
    () => performance.now() > until
  )
  const points = new Float32Array(cords.length * (segments + 1) * 3)
  let at = 0
  for (const c of cords)
    for (const p of got.get(c.id)!) {
      points.set(p, at)
      at += 3
    }
  port.postMessage({ id, points }, [points.buffer])
}
