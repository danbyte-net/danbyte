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
const GAP_M = 0.00025
/** The straight bit every cord has before it bends (m). */
const STUB_M = 0.003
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

/** How tight a cord may bend (m). */
export function bendLimit(c: Pick<LoopInput, "kind" | "minBendMm">): number {
  return c.minBendMm ? c.minBendMm / 1000 : BEND_M[c.kind]
}

/** A cord's own shape before it makes way for others. */
export function loopShape(c: LoopInput): LoopShape {
  const limit = bendLimit(c)
  const dx = Math.abs(c.b.p[0] - c.a.p[0])
  const d = Math.hypot(dx, c.b.p[1] - c.a.p[1])
  const flat = d > 1e-6 ? dx / d : 0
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
    stub: Math.max(0, Math.min(STUB_M, spare)),
    bend,
    curl: flat / ((wide ? 3 : 2) * limit),
    // Side by side, a cord hangs; one above the other, it hardly does.
    sag: 0.005 + 0.22 * dx * flat * flat,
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

/** How many cable widths further out a cord may go to pass the others. */
const LAYERS = 10
/** Ports this near in height are one row (m). */
const ROW_M = 0.008
const CELL_M = 0.01
/** Between two places a cord is checked at (m). */
const CHECK_M = 0.003

/** Rows from top to bottom, and in a row the ports from side to side: the
 * cords of one bundle after one another. */
function byPort(a: LoopInput, b: LoopInput): number {
  const key = ({ a: p, b: q }: LoopInput) => {
    const [hi, lo] = p.p[1] >= q.p[1] ? [p.p, q.p] : [q.p, p.p]
    return [
      -Math.round(hi[1] / ROW_M),
      -Math.round(lo[1] / ROW_M),
      Math.round((hi[0] + lo[0]) * 2000),
    ]
  }
  const [ka, kb] = [key(a), key(b)]
  for (let i = 0; i < 3; i++) if (ka[i] !== kb[i]) return ka[i] - kb[i]
  return byAge(a, b)
}

/** Places along a cord close enough to find what it meets. */
function checked(pts: LoopPoints): number[] {
  const out: number[] = []
  for (let i = 1; i < pts.length; i++) {
    const [a, b] = [pts[i - 1], pts[i]]
    const d = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
    const n = Math.max(1, Math.ceil(d / CHECK_M))
    for (let k = 0; k < n; k++)
      for (let v = 0; v < 3; v++) out.push(a[v] + ((b[v] - a[v]) * k) / n)
  }
  return out
}

/**
 * The points of every cord's loop, by id. The cords of a bundle go in the
 * order of their ports, all in one shape, so they run beside each other;
 * one that would meet another goes one cable width further out, or two. So
 * they lie in layers. With no free place it takes the least crossed one,
 * and cable-settle parts what is left.
 */
export function placeLoops(
  cords: readonly LoopInput[],
  segments: number
): Map<string, LoopPoints> {
  const out = new Map<string, LoopPoints>()
  // The placed cords' places on the face: x, y, z, radius.
  const cells = new Map<number, number[]>()
  const cell = (x: number, y: number) => (x + 4096) * 8192 + y
  const taken = (at: number[], radius: number, best: number): number => {
    let n = 0
    for (let q = 0; q < at.length; q += 3) {
      const cx = Math.floor(at[q] / CELL_M)
      const cy = Math.floor(at[q + 1] / CELL_M)
      let hit = false
      for (let i = -1; i <= 1 && !hit; i++)
        for (let j = -1; j <= 1 && !hit; j++) {
          const c = cells.get(cell(cx + i, cy + j))
          if (!c) continue
          for (let k = 0; k < c.length; k += 4) {
            const dx = c[k] - at[q]
            const dy = c[k + 1] - at[q + 1]
            const dz = c[k + 2] - at[q + 2]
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
  for (const c of [...cords].sort(byPort)) {
    const want = loopShape(c)
    const d = Math.hypot(c.b.p[0] - c.a.p[0], c.b.p[1] - c.a.p[1])
    const most =
      c.roomM == null
        ? Infinity
        : Math.max(0, c.roomM - loopReach(d, want.bend))
    let best: LoopPoints = []
    let bestAt: number[] = []
    let crossed = Infinity
    let last = NaN
    for (let layer = 0; layer < LAYERS && crossed; layer++) {
      const stub = Math.min(want.stub + layer * (2 * c.radius + GAP_M), most)
      if (stub === last) break
      last = stub
      const pts = loopCurve(c.a, c.b, { ...want, stub }, segments)
      const at = checked(pts)
      const n = taken(at, c.radius, crossed)
      if (n < crossed) [crossed, best, bestAt] = [n, pts, at]
    }
    for (let q = 0; q < bestAt.length; q += 3) {
      const k = cell(
        Math.floor(bestAt[q] / CELL_M),
        Math.floor(bestAt[q + 1] / CELL_M)
      )
      const list = cells.get(k)
      const [x, y, z] = [bestAt[q], bestAt[q + 1], bestAt[q + 2]]
      if (list) list.push(x, y, z, c.radius)
      else cells.set(k, [x, y, z, c.radius])
    }
    out.set(c.id, best)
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

/** One rack's worked out loops, for when it is near again. */
export interface KeptLoops {
  /** What they were worked out from, as one text. */
  key: string
  /** The same per cord. */
  signs: ReadonlyMap<string, string>
  points: ReadonlyMap<string, LoopPoints>
}

/** How many states of one rack are kept (a filter there and back). */
const KEEP = 4

/** The loops one view draws, per rack, and the ones it worked out. */
export class LoopStore {
  private racks = new Map<string, ReadonlyMap<string, DrawnLoop>>()
  private merged: ReadonlyMap<string, DrawnLoop> = new Map()
  private laid = new Map<string, ReadonlyMap<string, LoopPoints>>()
  private kept = new Map<string, readonly KeptLoops[]>()
  private listeners = new Set<() => void>()
  private version = 0

  subscribe = (fn: () => void) => {
    this.listeners.add(fn)
    return () => {
      this.listeners.delete(fn)
    }
  }

  getVersion = () => this.version

  /** Every loop drawn, by cable. */
  get all(): ReadonlyMap<string, DrawnLoop> {
    return this.merged
  }

  /** One rack's, by cable. */
  of(rackId: string): ReadonlyMap<string, DrawnLoop> | undefined {
    return this.racks.get(rackId)
  }

  set(rackId: string, loops: ReadonlyMap<string, DrawnLoop>) {
    const was = this.racks.get(rackId)
    if (loops === was || (!loops.size && !was)) return
    if (loops.size) this.racks.set(rackId, loops)
    else this.racks.delete(rackId)
    this.merged = new Map([...this.racks.values()].flatMap((m) => [...m]))
    this.version++
    this.listeners.forEach((fn) => fn())
  }

  /** One rack's ways as laid through its managers, by way id. */
  laidOf(rackId: string): ReadonlyMap<string, LoopPoints> | undefined {
    return this.laid.get(rackId)
  }

  setLaid(rackId: string, ways: ReadonlyMap<string, LoopPoints>) {
    if (!ways.size && !this.laid.has(rackId)) return
    if (ways.size) this.laid.set(rackId, ways)
    else this.laid.delete(rackId)
    this.version++
    this.listeners.forEach((fn) => fn())
  }

  recall(rackId: string, key: string): KeptLoops | undefined {
    return this.kept.get(rackId)?.find((k) => k.key === key)
  }

  keep(rackId: string, loops: KeptLoops) {
    const rest = (this.kept.get(rackId) ?? []).filter(
      (k) => k.key !== loops.key
    )
    this.kept.set(rackId, [...rest, loops].slice(-KEEP))
  }

  /** The camera left this rack far behind. */
  forget(rackId: string) {
    this.kept.delete(rackId)
  }
}
