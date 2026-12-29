import { bendLimit, byAge, placeLoops } from "./cable-loops"
import type { LoopInput, LoopPoints } from "./cable-loops"
import { settle } from "./cable-settle"
import type { SettleInput } from "./cable-settle"
import type { Vec3 } from "./way-geometry"

/**
 * A rack's hanging cords from their ports to their final points: placed
 * (cable-loops), then settled (cable-settle). Pure, for the worker.
 */

/** A cord's pieces for the solver (m), and how many at least and at most. */
const PIECE_M = 0.007
const PIECES = [12, 44] as const
/** How much further out than it was placed a cord may go (m). */
const FURTHER_M = 0.025
/** A cord that moved less keeps the points it had (m). */
const MOVED_M = 0.0002
export const SETTLE_MAX = 1500
/** How long settling may take (ms). */
export const SETTLE_BUDGET_MS = 500

export interface SettleBounds {
  /** Half the rack's opening (m). */
  side: number
  /** A closed door (z, m), or null. */
  door: number | null
}

/** A cord where `placeLoops` put it. */
export interface PlacedLoop {
  id: string
  numid: number | null
  points: LoopPoints
  /** Half its width, and how tight it may bend (m). */
  radius: number
  bend: number
}

/** Lengths along a line of points, from 0. */
function lengths(pts: LoopPoints): number[] {
  const at = [0]
  for (let i = 1; i < pts.length; i++) {
    const [a, b] = [pts[i - 1], pts[i]]
    at.push(at[i - 1] + Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]))
  }
  return at
}

/** The cords for the solver, in pieces of one length; oldest first. */
export function packLoops(
  loops: readonly PlacedLoop[],
  { side, door }: SettleBounds
): { input: SettleInput; order: readonly PlacedLoop[] } {
  const order = [...loops].sort(byAge)
  const points: number[] = []
  const starts = [0]
  const n = order.length
  const f = () => new Float32Array(n)
  const input = {
    radius: f(),
    bend: f(),
    inner: f(),
    outer: f(),
    side: f(),
  }
  order.forEach((t, c) => {
    const pts = t.points
    const at = lengths(pts)
    const total = at[at.length - 1]
    const pieces = Math.max(
      PIECES[0],
      Math.min(PIECES[1], Math.round(total / PIECE_M))
    )
    let out = Infinity
    let wide = 0
    let j = 0
    for (let q = 0; q <= pieces; q++) {
      const want = (q / pieces) * total
      while (j < pts.length - 2 && at[j + 1] < want) j++
      const g = (want - at[j]) / Math.max(at[j + 1] - at[j], 1e-9)
      for (let k = 0; k < 3; k++)
        points.push(pts[j][k] + (pts[j + 1][k] - pts[j][k]) * g)
    }
    for (const p of pts) {
      out = Math.min(out, p[2])
      wide = Math.max(wide, Math.abs(p[0]))
    }
    starts.push(points.length / 3)
    input.radius[c] = t.radius
    input.bend[c] = t.bend
    // Never further in than its plugs reach out, nor through a door.
    input.inner[c] = Math.max(pts[0][2], pts[pts.length - 1][2])
    input.outer[c] =
      door == null
        ? out - FURTHER_M
        : Math.min(out, Math.max(out - FURTHER_M, door + t.radius))
    input.side[c] = Math.max(side - t.radius, wide)
  })
  return {
    input: {
      points: Float32Array.from(points),
      starts: Uint32Array.from(starts),
      ...input,
    },
    order,
  }
}

/** Each cord's drawn points moved as its pieces moved; one that hardly
 * moved is left out. */
export function unpackLoops(
  { input, order }: ReturnType<typeof packLoops>,
  settled: Float32Array
): Map<string, LoopPoints> {
  const out = new Map<string, LoopPoints>()
  order.forEach((t, c) => {
    const first = input.starts[c]
    const pieces = input.starts[c + 1] - first - 1
    const by = (q: number, k: number) => {
      const i = (first + Math.max(0, Math.min(pieces, q))) * 3 + k
      return settled[i] - input.points[i]
    }
    let most = 0
    for (let q = 0; q <= pieces; q++)
      most = Math.max(most, Math.hypot(by(q, 0), by(q, 1), by(q, 2)))
    if (most < MOVED_M) return
    const at = lengths(t.points)
    const total = at[at.length - 1]
    const last = t.points.length - 1
    let j = 0
    out.set(
      t.id,
      t.points.map((_, i): Vec3 => {
        // The points lie close in the bends and far apart where the cord ran
        // straight; it may now bend there, so half of them are dealt evenly.
        const want = (at[i] + (i / last) * total) / 2
        while (j < last - 1 && at[j + 1] < want) j++
        const f = (want - at[j]) / Math.max(at[j + 1] - at[j], 1e-9)
        const x = total > 0 ? (want / total) * pieces : 0
        const q = Math.min(pieces - 1, Math.floor(x))
        const g = x - q
        const v = (k: number) => {
          const [from, to] = [t.points[j][k], t.points[j + 1][k]]
          // A curve through the moves, so the cord gets no corner of its own.
          const [a, b, d, e] = [-1, 0, 1, 2].map((o) => by(q + o, k))
          return (
            from +
            (to - from) * f +
            b +
            0.5 *
              g *
              (d -
                a +
                g * (2 * a - 5 * b + 4 * d - e + g * (3 * (b - d) + e - a)))
          )
        }
        return [v(0), v(1), v(2)]
      })
    )
  })
  return out
}

/** Every cord's points. Settled when that is done in time and there are not
 * too many, else as placed. */
export function solveLoops(
  cords: readonly LoopInput[],
  segments: number,
  bounds: SettleBounds,
  outOfTime?: () => boolean
): Map<string, LoopPoints> {
  const placed = placeLoops(cords, segments)
  if (cords.length < 2 || cords.length > SETTLE_MAX) return placed
  const pack = packLoops(
    cords.map((c) => ({
      id: c.id,
      numid: c.numid,
      points: placed.get(c.id)!,
      radius: c.radius,
      bend: bendLimit(c),
    })),
    bounds
  )
  const settled = settle(pack.input, outOfTime)
  if (settled)
    for (const [id, points] of unpackLoops(pack, settled))
      placed.set(id, points)
  return placed
}
