import type { SceneCord, Vec3 } from "./way-geometry"

/**
 * Patch cords as hanging loops (docs/architecture/racks.md → Natural
 * cables): the shape of a cord between two ports of one rack face, and
 * where each of many stands so they do not run through each other. Pure:
 * cable-loops-3d draws it. A loop is a picture - no route, no length.
 *
 * All in the rack's frame (m): +y up, the front plane on -z.
 */

/** Where a cord leaves its plug: the point and the way out (unit). */
export interface LoopEnd {
  p: Vec3
  dir: Vec3
}

/** What a cord's end is like, for how far it runs before it turns. */
export type CordKind = "copper" | "fibre" | "twinax"

export function cordKind(type: string | null | undefined): CordKind {
  const t = (type ?? "").toLowerCase()
  if (/dac|aoc|twinax/.test(t)) return "twinax"
  if (/smf|mmf|fib|os[12]|om[1-5]/.test(t)) return "fibre"
  return "copper"
}

/** Per kind: the curve's handle (m) and the bend limit it goes with. */
const SHAPE: Record<CordKind, { handle: number; bend: number; sag: number }> = {
  copper: { handle: 0.04, bend: 0.025, sag: 0.005 },
  fibre: { handle: 0.053, bend: 0.03, sag: 0.006 },
  twinax: { handle: 0.08, bend: 0.035, sag: 0.003 },
}

/** How far apart (m, up and down) two ports may be: three units, and half
 * a unit for ports not in the middle of theirs. */
export const LOOP_SPAN_M = 3.5 * 0.04445
/** Between two cords' jackets (m). */
const GAP_M = 0.0004
/** The least handle: a cord never turns inside its boot. */
const HANDLE_MIN_M = 0.012

export interface LoopInput {
  id: string
  numid: number | null
  kind: CordKind
  /** Half its width (m). */
  radius: number
  a: LoopEnd
  b: LoopEnd
  minBendMm?: number | null
  /** How far the cord may stand out of its ports (m), measured from the
   * nearer end: a door in front of it. Null: no limit. */
  roomM?: number | null
}

/** The points of a loop, port to port. */
export type LoopPoints = Vec3[]

/** A stable number for an id (FNV-1a, 32 bits): small differences between
 * cords come from it, so a cord looks the same every time. */
export function idHash(id: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < id.length; i++) {
    h ^= id.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

/** The oldest cable first (its number, then its id): a new one is last and
 * moves nothing. */
export function byAge(
  a: { id: string; numid?: number | null },
  b: { id: string; numid?: number | null }
): number {
  const na = a.numid ?? Infinity
  const nb = b.numid ?? Infinity
  if (na !== nb) return na < nb ? -1 : 1
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0
}

interface Shape {
  handle: number
  sag: number
  lean: number
}

/** A cord's own shape before it makes way for others. */
export function loopShape(c: LoopInput): Shape {
  const s = SHAPE[c.kind]
  const bend = c.minBendMm ? c.minBendMm / 1000 : s.bend
  const dx = c.b.p[0] - c.a.p[0]
  const dy = c.b.p[1] - c.a.p[1]
  const d = Math.hypot(dx, dy)
  const h = idHash(c.id)
  // Closer than a half circle at the bend limit: further out, and it hangs.
  const tight = Math.max(0, 2 * bend - d)
  return {
    handle:
      s.handle + (bend - s.bend) * 1.2 + tight * 0.6 + ((h % 7) - 2) / 1000,
    // Side by side, a cord hangs; one above the other, it hardly does.
    sag:
      s.sag +
      tight * 0.25 +
      (d > 1e-6 ? 0.22 * Math.abs(dx) * (Math.abs(dx) / d) ** 2 : 0) +
      ((h >>> 8) % 5) * 0.0006,
    lean: (((h >>> 16) % 5) - 2) * 0.0006,
  }
}

/** The curve of a loop: a cubic Bezier from port to port, its handles
 * straight out of the plugs, its middle let down by the sag. */
export function loopCurve(
  a: LoopEnd,
  b: LoopEnd,
  s: Shape,
  segments: number
): LoopPoints {
  const out: LoopPoints = []
  const c1 = [0, 1, 2].map((i) => a.p[i] + a.dir[i] * s.handle)
  const c2 = [0, 1, 2].map((i) => b.p[i] + b.dir[i] * s.handle)
  for (let k = 0; k <= segments; k++) {
    const t = k / segments
    const u = 1 - t
    const w0 = u * u * u
    const w1 = 3 * u * u * t
    const w2 = 3 * u * t * t
    const w3 = t * t * t
    // Flat at both ends, so the cord still leaves its plug straight.
    const mid = 16 * t * t * u * u
    out.push([
      a.p[0] * w0 + c1[0] * w1 + c2[0] * w2 + b.p[0] * w3 + s.lean * mid,
      a.p[1] * w0 + c1[1] * w1 + c2[1] * w2 + b.p[1] * w3 - s.sag * mid,
      a.p[2] * w0 + c1[2] * w1 + c2[2] * w2 + b.p[2] * w3,
    ])
  }
  return out
}

/** The steps a cord tries when its place is taken (m, of its handle). */
const STEPS = [0, 3, -3, 6, -6, 9, 12, 16, 20].map((v) => v / 1000)
const CELL_M = 0.01
/** Points along a loop checked against the others. */
const CHECKS = 24

/**
 * The points of every cord's loop, by id. Each has a place of its own from
 * its id; oldest first, a cord whose place another one is in steps out or
 * in until it is free. With no free place it takes the least crossed one.
 */
export function placeLoops(
  cords: readonly LoopInput[],
  segments: number
): Map<string, LoopPoints> {
  const out = new Map<string, LoopPoints>()
  // The placed cords' check points by place on the face: x, y, z, radius.
  const cells = new Map<number, number[]>()
  const cell = (x: number, y: number) => (x + 4096) * 8192 + y
  const taken = (pts: LoopPoints, radius: number, best: number): number => {
    let n = 0
    for (const p of pts) {
      const cx = Math.floor(p[0] / CELL_M)
      const cy = Math.floor(p[1] / CELL_M)
      let hit = false
      for (let i = -1; i <= 1 && !hit; i++)
        for (let j = -1; j <= 1 && !hit; j++) {
          const c = cells.get(cell(cx + i, cy + j))
          if (!c) continue
          for (let k = 0; k < c.length; k += 4) {
            const dx = c[k] - p[0]
            const dy = c[k + 1] - p[1]
            const dz = c[k + 2] - p[2]
            const r = c[k + 3] + radius + GAP_M
            if (dx * dx + dy * dy + dz * dz < r * r) {
              hit = true
              break
            }
          }
        }
      if (hit && ++n >= best) return n
    }
    return n
  }
  for (const c of [...cords].sort(byAge)) {
    const want = loopShape(c)
    // A half-way point stands three quarters of the handle out.
    const most = c.roomM == null ? Infinity : Math.max(c.roomM, 0) / 0.75
    let best: Shape | null = null
    let bestPts: LoopPoints = []
    let crossed = Infinity
    let last = NaN
    for (const step of STEPS) {
      const free = Math.max(HANDLE_MIN_M, want.handle + step)
      const handle = Math.max(HANDLE_MIN_M, Math.min(free, most))
      if (handle === last) continue
      last = handle
      // No room to stand out: it hangs lower instead.
      const s = { ...want, handle, sag: want.sag + (free - handle) * 0.5 }
      const pts = loopCurve(c.a, c.b, s, CHECKS)
      const n = taken(pts, c.radius, crossed)
      if (n < crossed) {
        crossed = n
        best = s
        bestPts = pts
      }
      if (!n) break
    }
    for (const p of bestPts) {
      const k = cell(Math.floor(p[0] / CELL_M), Math.floor(p[1] / CELL_M))
      const list = cells.get(k)
      if (list) list.push(p[0], p[1], p[2], c.radius)
      else cells.set(k, [p[0], p[1], p[2], c.radius])
    }
    out.set(c.id, loopCurve(c.a, c.b, best ?? want, segments))
  }
  return out
}

/** A cord drawn as a loop, for what else reads it: the picked cable's
 * card and its trace. */
export interface DrawnLoop {
  cord: SceneCord
  points: LoopPoints
  color: string
  radius: number
}

/** The loops one view draws, by cable. */
export class LoopStore {
  private loops: ReadonlyMap<string, DrawnLoop> = new Map()
  private listeners = new Set<() => void>()
  private version = 0

  subscribe = (fn: () => void) => {
    this.listeners.add(fn)
    return () => {
      this.listeners.delete(fn)
    }
  }

  getVersion = () => this.version

  get all(): ReadonlyMap<string, DrawnLoop> {
    return this.loops
  }

  set(loops: ReadonlyMap<string, DrawnLoop>) {
    if (loops === this.loops || (!loops.size && !this.loops.size)) return
    this.loops = loops
    this.version++
    this.listeners.forEach((fn) => fn())
  }
}
