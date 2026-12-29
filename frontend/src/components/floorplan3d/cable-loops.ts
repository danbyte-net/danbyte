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

/** Per kind: the bend limit (m) when the connector's model names none. */
const BEND_M: Record<CordKind, number> = {
  copper: 0.025,
  fibre: 0.03,
  twinax: 0.035,
}

/** How far apart (m, up and down) two ports may be: three units, and half
 * a unit for ports not in the middle of theirs. */
export const LOOP_SPAN_M = 3.5 * 0.04445
/** Between two cords' jackets (m). */
const GAP_M = 0.0004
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
   * nearer end: a door in front of it. It never bends a cord past its
   * limit. Null: no limit. */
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

export interface LoopShape {
  /** Straight out of the ports before the first bend (m). */
  stub: number
  /** The radius of its bends (m). */
  bend: number
  /** The radius the loop curls down with, for ports side by side (1/m). */
  curl: number
  /** How far its middle hangs (m); `loopCurve` keeps it to what the bend
   * limit allows. */
  sag: number
  /** The bend limit (m). */
  limit: number
}

const PI2 = Math.PI * Math.PI

/** A cord's own shape before it makes way for others. */
export function loopShape(c: LoopInput): LoopShape {
  const limit = c.minBendMm ? c.minBendMm / 1000 : BEND_M[c.kind]
  const dx = Math.abs(c.b.p[0] - c.a.p[0])
  const d = Math.hypot(dx, c.b.p[1] - c.a.p[1])
  const flat = d > 1e-6 ? dx / d : 0
  const h = idHash(c.id)
  // Ports closer than a half circle: the loop widens past them, as tight as
  // it may. Else its bends are softer, as far as the room goes.
  const tight = limit * (1.03 + 0.3 * flat)
  const wide = d >= 2 * tight
  const room = c.roomM ?? Infinity
  const bend = wide
    ? Math.max(tight, Math.min(d / 2, 1.5 * limit, room))
    : tight
  const spare = room - loopReach(d, bend)
  return {
    stub: Math.max(0, Math.min((h % 7) / 1000, spare)),
    bend,
    curl: flat / ((wide ? 3 : 2) * limit),
    // Side by side, a cord hangs; one above the other, it hardly does.
    sag: 0.004 + 0.22 * dx * flat * flat + ((h >>> 8) % 5) * 0.0006,
    limit,
  }
}

/** How far a loop between ports `d` apart stands out with this bend. */
function loopReach(d: number, bend: number): number {
  return bend * (1 + 2 * Math.sin(openBy(d, bend)))
}

/** The angle a loop first opens by, so a half circle's bend fits ports
 * closer than its width. */
function openBy(d: number, bend: number): number {
  return d >= 2 * bend ? 0 : Math.acos((1 + d / (2 * bend)) / 2)
}

/** Weight of a cord's length beside its bends when its points are dealt
 * out (rad per m). */
const LENGTH_WEIGHT = 7

/**
 * The curve of a loop: arcs of one radius and straight pieces, first in the
 * plane out of the face through both ports, then curled and let down by
 * what the bend limit leaves. So no cord bends tighter than its limit,
 * however near its ports are. Its points lie closest where it bends.
 */
export function loopCurve(
  a: LoopEnd,
  b: LoopEnd,
  s: LoopShape,
  segments: number
): LoopPoints {
  const dx = b.p[0] - a.p[0]
  const dy = b.p[1] - a.p[1]
  const d = Math.hypot(dx, dy)
  // Along the face from port to port, and across that, down.
  const e = d > 1e-6 ? [dx / d, dy / d] : [0, -1]
  const n = e[0] >= 0 ? [e[1], -e[0]] : [-e[1], e[0]]
  // Both ends start level: the one further in runs straight out first.
  const front = Math.min(a.p[2], b.p[2])
  const open = openBy(d, s.bend)
  const line = Math.max(0, d - 2 * s.bend)
  const half = open > 0 ? open + Math.PI / 2 : Math.PI / 2
  /** Turn (rad, + toward the other port) and length of each piece. */
  const pieces: [number, number][] = [
    [0, a.p[2] - front + s.stub],
    [-open, open * s.bend],
    [half, half * s.bend],
    [0, line],
    [half, half * s.bend],
    [-open, open * s.bend],
    [0, b.p[2] - front + s.stub],
  ]
  const weight = ([turn, len]: [number, number]) =>
    Math.abs(turn) + len * LENGTH_WEIGHT
  const total = pieces.reduce((t, p) => t + p[1], 0)
  const all = pieces.reduce((t, p) => t + weight(p), 0)
  const left = 1 / s.limit - Math.hypot(1 / s.bend, s.curl)
  const sag = Math.min(
    s.sag,
    (0.65 * Math.max(0, left) * total * total) / (2 * PI2)
  )
  const out: LoopPoints = []
  // Where the current piece starts: along, out, heading (0 is out).
  let [u, w, dir, run, done] = [0, 0, 0, 0, 0]
  const zero = a.p[2]
  let i = 0
  for (let k = 0; k <= segments; k++) {
    const want = (k / segments) * all
    while (i < pieces.length - 1 && done + weight(pieces[i]) < want - 1e-9) {
      const end = along(u, w, dir, pieces[i], 1)
      ;[u, w, dir] = end
      done += weight(pieces[i])
      run += pieces[i][1]
      i++
    }
    const g = weight(pieces[i])
    const f = g > 0 ? Math.min(1, Math.max(0, (want - done) / g)) : 0
    const at = along(u, w, dir, pieces[i], f)
    const len = run + pieces[i][1] * f
    // Curled over a cylinder once clear of the ports' own straight pieces.
    const o = Math.max(0, at[1] - (zero - front) - s.stub)
    const drop = s.curl > 0 ? (1 - Math.cos(o * s.curl)) / s.curl : 0
    const less = s.curl > 0 ? o - Math.sin(o * s.curl) / s.curl : 0
    const hang = sag * Math.sin((Math.PI * len) / total) ** 2
    // Out of the plug the way it points, where that is not straight out.
    const ta = lead(len)
    const tb = lead(total - len)
    out.push([
      a.p[0] + e[0] * at[0] + n[0] * drop + a.dir[0] * ta + b.dir[0] * tb,
      a.p[1] +
        e[1] * at[0] +
        n[1] * drop -
        hang +
        a.dir[1] * ta +
        b.dir[1] * tb,
      zero - at[1] + less,
    ])
  }
  out[0] = [...a.p]
  out[segments] = [...b.p]
  return out
}

/** The place a fraction `f` along a piece, from its start. */
function along(
  u: number,
  w: number,
  dir: number,
  [turn, len]: [number, number],
  f: number
): [number, number, number] {
  if (Math.abs(turn) < 1e-9)
    return [u + Math.sin(dir) * len * f, w + Math.cos(dir) * len * f, dir]
  const r = len / turn
  const to = dir + turn * f
  return [
    u + r * (Math.cos(dir) - Math.cos(to)),
    w + r * (Math.sin(to) - Math.sin(dir)),
    to,
  ]
}

/** How far a plug's own direction carries at `len` from it (m). */
const LEAD_M = 0.08
function lead(len: number): number {
  return len < LEAD_M ? len * (1 - len / LEAD_M) ** 2 : 0
}

/** The steps a cord tries when its place is taken (m, out or in). */
const STEPS = [0, 3, -3, 6, -6, 9, 12, 16, 20].map((v) => v / 1000)
const CELL_M = 0.01
/**
 * The points of every cord's loop, by id. Each has a place of its own from
 * its id; oldest first, a cord whose place another one is in steps out
 * or in until it is free. With no free place it takes the least crossed one.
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
    // Every second point: they lie closer than a cord is thick where it bends.
    for (let q = 0; q < pts.length; q += 2) {
      const p = pts[q]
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
    const d = Math.hypot(c.b.p[0] - c.a.p[0], c.b.p[1] - c.a.p[1])
    const most =
      c.roomM == null
        ? Infinity
        : Math.max(0, c.roomM - loopReach(d, want.bend))
    let bestPts: LoopPoints = []
    let crossed = Infinity
    let last = NaN
    for (const step of STEPS) {
      const stub = Math.max(0, Math.min(want.stub + step, most))
      if (stub === last) continue
      last = stub
      const pts = loopCurve(c.a, c.b, { ...want, stub }, segments)
      const n = taken(pts, c.radius, crossed)
      if (n < crossed) {
        crossed = n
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
    out.set(c.id, bestPts)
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
