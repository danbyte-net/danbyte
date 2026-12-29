import { useEffect, useMemo, useRef, useState } from "react"

import { byAge, idHash } from "./cable-loops"
import type { LoopPoints } from "./cable-loops"
import type { SettleInput } from "./cable-settle"
import type { LoopTube } from "./loop-mesh"
import type { SettleAnswer, SettleJob } from "./settle-worker"
import type { Vec3 } from "./way-geometry"

/**
 * A rack's loops with the cords making way for each other (cable-settle),
 * worked out once in a worker. Until it answers, or when it takes too long
 * or there are too many cords, the loops stay as they were placed.
 */

/** A cord's pieces for the solver (m), and how many at least and at most. */
const PIECE_M = 0.007
const PIECES = [12, 44] as const
/** How much further out than it was placed a cord may go (m). */
const FURTHER_M = 0.025
/** A cord that moved less keeps the points it had (m). */
const MOVED_M = 0.0002
export const SETTLE_MAX = 1500
export const SETTLE_BUDGET_MS = 500
/** With no answer at all by then the worker is given up (ms). */
const GIVE_UP_MS = 5000

export interface SettleBounds {
  /** Half the rack's opening (m). */
  side: number
  /** A closed door (z, m), or null. */
  door: number | null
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
  tubes: readonly LoopTube[],
  { side, door }: SettleBounds
): { input: SettleInput; order: readonly LoopTube[] } {
  const order = [...tubes].sort((a, b) =>
    byAge(
      { id: a.cableId, numid: a.cord.numid },
      { id: b.cableId, numid: b.cord.numid }
    )
  )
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
      t.cableId,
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

/** One cord as a text that changes only when it is drawn differently. */
function signature(t: LoopTube): string {
  let h = 0
  for (const p of t.points)
    for (const v of p) h = (Math.imul(h, 31) + Math.round(v * 1e5)) | 0
  return `${t.cableId}:${h}:${t.radius}:${t.bend}:${t.color}:${t.cord.label}:${t.cord.ends
    .map((e) => `${e.device}/${e.port}`)
    .join()}`
}

/** The worker's side of one view: one job at a time, the newest wins. */
class Settler {
  private worker: Worker | null = null
  private next = 0
  private timer = 0

  run(input: SettleInput, done: (points: Float32Array | null) => void) {
    this.stop()
    if (typeof Worker === "undefined") return
    const id = ++this.next
    try {
      this.worker ??= new Worker(
        new URL("./settle-worker.ts", import.meta.url),
        { type: "module" }
      )
    } catch {
      return
    }
    this.worker.onmessage = (e: MessageEvent<SettleAnswer>) => {
      if (e.data.id !== id) return
      this.stop()
      done(e.data.points)
    }
    this.worker.onerror = () => this.end()
    this.timer = window.setTimeout(() => this.end(), GIVE_UP_MS)
    const job: SettleJob = { id, input, budget: SETTLE_BUDGET_MS }
    this.worker.postMessage(job)
  }

  private stop() {
    window.clearTimeout(this.timer)
    if (this.worker) this.worker.onmessage = null
  }

  end() {
    this.stop()
    this.worker?.terminate()
    this.worker = null
  }
}

/** How many settled states a view keeps (a filter there and back). */
const KEEP = 4

interface Settled {
  /** The points that moved, per state of the view, by cable. */
  states: ReadonlyMap<string, ReadonlyMap<string, LoopPoints>>
  /** The last settled points, with the cord they were for. */
  last: ReadonlyMap<string, { sign: string; points: LoopPoints }>
}
const NONE: Settled = { states: new Map(), last: new Map() }

export function useSettledLoops(
  placed: readonly LoopTube[],
  { side, door }: SettleBounds
): readonly LoopTube[] {
  // The same cords again (a refetch) are the same loops.
  const signs = placed.map(signature)
  const now = `${signs.length}:${idHash(signs.join("|"))}:${side}:${door}`
  const [view, setView] = useState({ key: now, tubes: placed })
  if (view.key !== now) setView({ key: now, tubes: placed })
  const { key, tubes } = view
  const [settled, setSettled] = useState(NONE)
  const done = settled.states.has(key)
  const settler = useRef<Settler | null>(null)
  useEffect(() => {
    if (done || tubes.length < 2 || tubes.length > SETTLE_MAX) return
    const pack = packLoops(tubes, { side, door })
    settler.current ??= new Settler()
    settler.current.run(pack.input, (points) => {
      if (!points) return
      const got = unpackLoops(pack, points)
      const last = new Map(
        tubes.map((t) => [
          t.cableId,
          { sign: signature(t), points: got.get(t.cableId) ?? t.points },
        ])
      )
      setSettled((s) => ({
        states: new Map([...s.states, [key, got] as const].slice(-KEEP)),
        last,
      }))
    })
  }, [tubes, key, done, side, door])
  useEffect(
    () => () => {
      settler.current?.end()
      settler.current = null
    },
    []
  )
  return useMemo(() => {
    const got = settled.states.get(key)
    return tubes.map((t) => {
      // Until the new ones have settled, the others stay where they were.
      const was = settled.last.get(t.cableId)
      const points = got
        ? got.get(t.cableId)
        : was?.sign === signature(t)
          ? was.points
          : undefined
      return points ? { ...t, points } : t
    })
  }, [tubes, key, settled])
}
