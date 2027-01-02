/**
 * Patch cables laid in order through a rack's horizontal managers
 * (docs/architecture/racks.md → Cables in managers). Pure: way-lay turns a
 * rack into this and its answer into lines.
 *
 * All in one face's frame, mm: `x` right seen from that face, `y` behind the
 * front of the managers' ears, `z` up. A cable keeps one depth (column) from
 * its slot to its other slot, and one height (layer) along a channel, so two
 * cables only ever meet inside one column. A place is taken when the whole
 * line keeps its bend radius, touches no metal and no cable laid before it.
 */

import { comb } from "./comb-lay"

export type P3 = [number, number, number]

/** An opening in a manager's top (`side` 1) or bottom (-1). */
export interface LaySlot {
  name?: string
  side: 1 | -1
  x0: number
  x1: number
  /** Its open front and its closed rear. */
  y0: number
  y1: number
  z: number
  /** The metal round it is this thick; 0: there is none. */
  wall: number
}

/** A ring round the channel: cables go through it or past it. */
export interface LayRing {
  x: number
  half: number
  y0: number
  y1: number
  z0: number
  z1: number
  corner: number
}

export interface LayManager {
  key: string
  /** Its channel. */
  x0: number
  x1: number
  y0: number
  y1: number
  z0: number
  z1: number
  slots: LaySlot[]
  rings: LayRing[]
  /** A brush panel's opening, front to rear, in metal this deep. */
  brush?: { x0: number; x1: number; z0: number; z1: number; deep: number }
}

export interface LayVertical {
  key: string
  x0: number
  x1: number
  y0: number
  y1: number
  z0: number
  z1: number
  wall: number
  open: "front" | "inner"
}

export interface LayPort {
  p: P3
  /** The way out of it (unit). */
  dir: P3
}

export interface LayCable {
  id: string
  numid?: number | null
  /** Half its width. */
  r: number
  /** How tight it may bend. */
  bend: number
  a: LayPort
  /** Its other port, or the points it ends by from the vertical way on, and
   * how high it stays in its lane (else as high as the first of them). */
  b: LayPort | null
  tail?: P3[]
  level?: number
  /** The manager at each port, and the vertical way between them. None: it
   * passes in front of them all. `through`: a brush panel, its other port
   * being on the other face. */
  via: {
    a: string | null
    up: string | null
    b: string | null
    through?: string
  }
  /** The slot chosen for the cable at each port, by name. */
  slots?: { a?: string; b?: string }
  /** Cables of one bundle lie together, apart from the others. */
  bundle?: string
}

export interface LaidCable {
  points: P3[]
  /** It found no place in a manager and passes in front of it. */
  outside: boolean
  /** Nor beside the others there: it may touch them. */
  crowded: boolean
}

/** Between two cables, and between a cable and metal. */
const GAP = 0.25
export const METAL_GAP = 0.35
/** Half a panel's width. */
const PANEL_HALF = 241
/** How far a finger's folded tip reaches into the channel's height. */
const TIP = 20
/** Between two places a line is checked at. */
const CHECK = 3
const STEP = Math.PI / 20

const sub = (a: P3, b: P3): P3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
const plus = (a: P3, b: P3, k: number): P3 => [
  a[0] + b[0] * k,
  a[1] + b[1] * k,
  a[2] + b[2] * k,
]
/** How long it is: the quick way, as it is asked so often. */
const size = ([x, y, z]: P3) => Math.sqrt(x * x + y * y + z * z)
/** The tangent of half the angle whose cosine this is. */
const halfTan = (cos: number) =>
  cos > 0.999999 ? 0 : Math.sqrt((1 - cos) / Math.max(1e-6, 1 + cos))
const dot = (a: P3, b: P3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

interface Corner {
  at: P3
  u: P3
  v: P3
  turn: number
  t: number
}

/** The steepest a line may lean, to half square, to step aside by `d` with two
 * bends. */
const lean = (d: number, bend: number) =>
  Math.min(
    Math.PI / 4,
    0.99 * Math.acos(Math.max(0, 1 - Math.abs(d) / (2 * bend)))
  )

/** The corners of a line, or null where one has no room for the radius. */
function corners(line: readonly P3[], bend: number): Corner[] | null {
  const pts: P3[] = []
  for (const p of line) {
    const last = pts.at(-1)
    if (!last || size(sub(p, last)) > 1e-3) pts.push(p)
  }
  const out: Corner[] = []
  let used = 0
  for (let i = 1; i < pts.length; i++) {
    const d = sub(pts[i], pts[i - 1])
    const l = size(d)
    const u: P3 = [d[0] / l, d[1] / l, d[2] / l]
    let t = 0
    if (i < pts.length - 1) {
      const e = sub(pts[i + 1], pts[i])
      const m = size(e)
      const v: P3 = [e[0] / m, e[1] / m, e[2] / m]
      const turn = Math.acos(Math.max(-1, Math.min(1, dot(u, v))))
      if (turn > 2.8) return null
      t = bend * Math.tan(turn / 2)
      out.push({ at: pts[i], u, v, turn, t })
    }
    if (used + t > l + 1e-6) return null
    used = t
  }
  return out
}

/** A line with every corner an arc of `bend`, or null without room. */
export function bent(line: readonly P3[], bend: number): P3[] | null {
  const cs = corners(line, bend)
  if (!cs) return null
  const out: P3[] = [line[0]]
  for (const c of cs) {
    if (c.turn < 1e-3) continue
    const s = plus(c.at, c.u, -c.t)
    // Toward the arc's middle, square to the way in.
    const cos = Math.cos(c.turn)
    const sin = Math.sin(c.turn)
    const n: P3 = [
      (c.v[0] - c.u[0] * cos) / sin,
      (c.v[1] - c.u[1] * cos) / sin,
      (c.v[2] - c.u[2] * cos) / sin,
    ]
    const steps = Math.max(2, Math.ceil(c.turn / STEP))
    for (let k = 0; k <= steps; k++) {
      const w = (c.turn * k) / steps
      out.push(
        plus(plus(s, c.u, bend * Math.sin(w)), n, bend * (1 - Math.cos(w)))
      )
    }
  }
  out.push(line[line.length - 1])
  return out
}

/** Up (or down) from `p` and over to `q` in one soft sweep, upright at both
 * ends: its places between them. Null where it would bend too tight. */
export function sweep(p: P3, q: P3, bend: number): P3[] | null {
  const over = Math.hypot(q[0] - p[0], q[1] - p[1])
  const high = Math.abs(q[2] - p[2])
  if (over < 1 || high * high < 6.3 * bend * over) return null
  const n = 12
  return Array.from({ length: n - 1 }, (_, i) => {
    const t = (i + 1) / n
    const s = t * t * (3 - 2 * t)
    return [
      p[0] + (q[0] - p[0]) * s,
      p[1] + (q[1] - p[1]) * s,
      p[2] + (q[2] - p[2]) * t,
    ]
  })
}

/** From `p` to `q` the way a cable with slack hangs: off level, then up (or
 * down) into it in one curve. `out` and `up` say how far it keeps to each, as
 * a part of the way. Its places from just past `p` on, or null without room. */
export function drape(
  p: P3,
  q: P3,
  bend: number,
  out: number,
  up: number
): P3[] | null {
  const [dx, dy, dz] = sub(q, p)
  const far = Math.hypot(dx, dy)
  const lead = 1.05 * bend
  const over = far - lead
  if (over < bend || Math.abs(dz) < bend) return null
  const a: P3 = [p[0] + (dx * lead) / far, p[1] + (dy * lead) / far, p[2]]
  const b: P3 = [
    a[0] + (dx * out * over) / far,
    a[1] + (dy * out * over) / far,
    p[2],
  ]
  const c: P3 = [q[0], q[1], q[2] - dz * up]
  const n = 16
  return Array.from({ length: n + 1 }, (_, i) => {
    const t = i / n
    const s = 1 - t
    const [ka, kb, kc, kq] = [
      s * s * s,
      3 * s * s * t,
      3 * s * t * t,
      t * t * t,
    ]
    return [0, 1, 2].map(
      (k) => ka * a[k] + kb * b[k] + kc * c[k] + kq * q[k]
    ) as P3
  })
}

/** The curves a cable with slack tries, the one that hangs most first. */
const DRAPES = [
  [0.6, 0.55],
  [0.45, 0.45],
  [0.7, 0.3],
  [0.3, 0.6],
  [0.3, 0.3],
] as const

/** Places along a line, at most `step` apart. */
export function along(pts: readonly P3[], step: number): P3[] {
  const out: P3[] = pts.length ? [pts[0]] : []
  for (let i = 1; i < pts.length; i++) {
    const d = sub(pts[i], pts[i - 1])
    const n = Math.max(1, Math.ceil(size(d) / step))
    for (let k = 1; k <= n; k++) out.push(plus(pts[i - 1], d, k / n))
  }
  return out
}

/** What a manager reaches in height, and its walled slots by side. */
interface Walls {
  z0: number
  z1: number
  /** Nothing of it is ahead of this. */
  front: number
  rows: { side: 1 | -1; row: LaySlot[] }[]
}
const walls = new WeakMap<LayManager, Walls>()
function wallsOf(m: LayManager): Walls {
  let w = walls.get(m)
  if (!w) {
    const zs = [m.z0, m.z1, ...m.slots.map((s) => s.z)]
    const walled = m.slots.filter((s) => s.wall > 0)
    w = {
      z0: Math.min(...zs) - 10,
      z1: Math.max(...zs) + 10,
      front: Math.min(
        m.y0,
        ...(m.brush ? [0] : []),
        ...m.slots.map((s) => s.y0),
        ...m.rings.map((g) => g.y0 - 6)
      ),
      rows: ([1, -1] as const).flatMap((side) => {
        const row = walled.filter((s) => s.side === side)
        return row.length ? [{ side, row }] : []
      }),
    }
    walls.set(m, w)
  }
  return w
}

/** Whether a cable's middle at `p` is nearer to a manager's metal than its
 * radius and a hair. */
export function inManager(m: LayManager, p: P3, r: number): boolean {
  const [x, y, z] = p
  const need = r + METAL_GAP
  const { z0: low, z1: high, front, rows } = wallsOf(m)
  if (y < front - need) return false
  if (z < low - need || z > high + need) return false
  const b = m.brush
  if (b && y > -need && y < b.deep + need && Math.abs(x) < PANEL_HALF)
    return (
      x < b.x0 + need || x > b.x1 - need || z < b.z0 + need || z > b.z1 - need
    )
  for (const g of m.rings) {
    if (Math.abs(x - g.x) >= g.half + need) continue
    const [y0, y1, z0, z1] = [
      g.y0 + need,
      g.y1 - need,
      g.z0 + need,
      g.z1 - need,
    ]
    if (y >= y0 && y <= y1 && z >= z0 && z <= z1) {
      // Its corners are round.
      const c = Math.max(0, g.corner - need)
      const dy = Math.max(y0 + c - y, y - y1 + c, 0)
      const dz = Math.max(z0 + c - z, z - z1 + c, 0)
      if (Math.hypot(dy, dz) <= c + 1e-6 || !dy || !dz) continue
      return true
    }
    // Past it: clear of its steel all round.
    const o = need + 6
    if (y > g.y0 - o && y < g.y1 + o && z > g.z0 - o && z < g.z1 + o)
      return true
  }
  if (!rows.length || x < m.x0 - need || x > m.x1 + need) return false
  if (y > m.y1 - need && y < m.y1 + need && z > m.z0 && z < m.z1) return true
  for (const { side, row } of rows) {
    if (y > m.y1 + need) continue
    const s0 = row[0]
    const tip = s0.y0 - need
    if (y < tip) continue
    const h = (z - s0.z) * side
    // The folded tips stand ahead of the channel.
    const deep = y < m.y0 + need ? TIP : 0
    if (h > s0.wall / 2 + need || h < -s0.wall / 2 - need - deep) continue
    const open = row.some((s) => {
      const c = (s.x1 - s.x0) / 2
      const dx = Math.abs(x - (s.x0 + s.x1) / 2)
      if (dx > c - need) return false
      const back = y - (s.y1 - c)
      return back <= 0 || Math.hypot(dx, back) <= c - need
    })
    if (!open) return true
  }
  return false
}

/** Whether a cable's middle at `p` is in a vertical way's sides. */
export function inVertical(v: LayVertical, p: P3, r: number): boolean {
  const [x, y, z] = p
  const n = r + METAL_GAP
  if (z < v.z0 || z > v.z1) return false
  if (x < v.x0 - n || x > v.x1 + n || y < v.y0 - n || y > v.y1 + n) return false
  const w = v.wall + n
  const free = {
    x0: v.x0 + w,
    x1: v.x1 - w,
    y0: v.y0 + w,
    y1: v.y1 - w,
  }
  // Open to the front, or to the rack's middle.
  if (v.open === "front") free.y0 = -Infinity
  else if (v.x0 + v.x1 > 0) free.x0 = -Infinity
  else free.x1 = Infinity
  return x < free.x0 || x > free.x1 || y < free.y0 || y > free.y1
}

const byText = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0)

const CELL = 6

/** Places along a line, at most CHECK apart: x, y, z after each other, and the
 * cell each is in. */
interface Trace {
  at: Float64Array
  cells: Cell[]
}

/** A small cube of the space: what of the plugs and the cables can be met from
 * it (places in `pieces`), and the places of parts that lie in it: x, y, z, the
 * radius and the number of the part, after each other. */
class Cell {
  laid: [number[], number[]] = [[], []]
  spots: number[] = []
}

/** Space in cells. */
class Grid {
  private names = new Map<number, Cell>()

  /** One cell. Far beyond a rack two may share one: that only
   * means looking at more than it must. */
  cell(x: number, y: number, z: number): Cell {
    const name = ((x & 511) << 20) | ((y & 511) << 11) | (z & 2047)
    let c = this.names.get(name)
    if (!c) this.names.set(name, (c = new Cell()))
    return c
  }

  all() {
    return this.names.values()
  }

  trace(pts: readonly P3[]): Trace {
    let n = 1
    const steps = new Int32Array(pts.length)
    for (let i = 1; i < pts.length; i++) {
      const [a, b] = [pts[i - 1], pts[i]]
      const l = size(sub(b, a))
      n += steps[i] = Math.max(1, Math.ceil(l / CHECK))
    }
    const at = new Float64Array(3 * n)
    const cells = new Array<Cell>(n)
    let k = 0
    for (let i = 0; i < pts.length; i++) {
      const b = pts[i]
      const a = pts[i && i - 1]
      const of = steps[i] || 1
      for (let q = 1; q <= of; q++, k++) {
        const t = q / of
        const x = (at[3 * k] = a[0] + (b[0] - a[0]) * t)
        const y = (at[3 * k + 1] = a[1] + (b[1] - a[1]) * t)
        const z = (at[3 * k + 2] = a[2] + (b[2] - a[2]) * t)
        cells[k] = this.cell(
          Math.floor(x / CELL),
          Math.floor(y / CELL),
          Math.floor(z / CELL)
        )
      }
    }
    return { at, cells }
  }
}

/** The cables laid so far, to keep the next one off them. Each piece is kept
 * in every cell it can be met from, so asking looks in one. */
class Laid {
  /** Places and pieces looked at so far. */
  work = 0
  /** What is laid, piece by piece: where from, how far, its radius, whose it is
   * and the number of its line. */
  private pieces: number[] = []
  private reach: number

  constructor(
    private grid: Grid,
    /** Which of a cell's lists is its own. */
    private own: 0 | 1,
    widest: number
  ) {
    this.reach = 2 * widest + GAP
  }

  /** Lines taken away again, by number, and each owner's own line. */
  private gone: boolean[] = []
  private owners: number[] = []
  private lineOf = new Map<number, number>()

  /** Takes a cable away again; its plugs stay. */
  remove(owner: number) {
    const n = this.lineOf.get(owner)
    if (n != null) this.gone[n] = true
  }

  /** Forgets the lines taken away, once they don't come back. */
  tidy() {
    this.known.clear()
    for (const part of this.watched)
      part.met = part.met.filter((n) => !this.gone[n])
    for (const cell of this.grid.all()) {
      const c = cell.laid[this.own]
      if (c.length)
        cell.laid[this.own] = c.filter((q) => !this.gone[this.pieces[q + 8]])
    }
  }

  /** The lines laid once, by what they are made of. */
  private known = new Map<string, number>()

  /** Lays a line of pieces. One that lay there before only comes back, and
   * who has looked at it need not do so again. */
  put(pts: readonly P3[], r: number, owner: number, name: string) {
    const line = this.known.get(name)
    if (line == null) {
      this.known.set(name, this.gone.length)
      this.add(pts, r, owner)
      return
    }
    this.gone[line] = false
    this.lineOf.set(owner, line)
  }

  add(pts: readonly P3[], r: number, owner: number) {
    const line = this.gone.push(false) - 1
    this.lineOf.set(owner, line)
    this.owners.push(owner)
    const far = this.reach
    const low = [0, 0, 0]
    const high = [0, 0, 0]
    for (let i = 1; i < pts.length; i++) {
      const [a, b] = [pts[i - 1], pts[i]]
      const d = sub(b, a)
      const piece = this.pieces.length
      this.pieces.push(a[0], a[1], a[2], d[0], d[1], d[2], r, owner, line)
      // One box holds it all when it is square to the cells.
      const [, across] = d.map(Math.abs).sort((p, q) => q - p)
      const steps = Math.max(1, Math.ceil(across / (CELL / 2)))
      for (let n = 0; n < steps; n++) {
        for (let k = 0; k < 3; k++) {
          const p = a[k] + (d[k] * n) / steps
          const q = a[k] + (d[k] * (n + 1)) / steps
          low[k] = Math.floor((Math.min(p, q) - far) / CELL)
          high[k] = Math.floor((Math.max(p, q) + far) / CELL)
        }
        for (let x = low[0]; x <= high[0]; x++)
          for (let y = low[1]; y <= high[1]; y++)
            for (let z = low[2]; z <= high[2]; z++) {
              this.work += 2
              const at = this.grid.cell(x, y, z)
              const c = at.laid[this.own]
              // Once in each cell, however far it runs through it.
              if (c[c.length - 1] === piece) continue
              c.push(piece)
              this.tell(at, piece)
            }
      }
    }
  }

  /** Whether a line meets a cable that is laid, or a plug. */
  hits({ at, cells }: Trace, r: number, owner: number): boolean {
    this.work += cells.length
    const all = this.pieces
    for (let k = 0; k < cells.length; k++) {
      const c = cells[k].laid[this.own]
      if (!c.length) continue
      this.work += c.length / 5
      for (const q of c) {
        const o = all[q + 7]
        if (o === owner || o === ~owner || this.gone[all[q + 8]]) continue
        const n = r + all[q + 6] + GAP - 0.01
        if (toPiece(at, 3 * k, all, q) < n * n) return true
      }
    }
    return false
  }

  /** The parts that are told of what is laid. */
  private watched: Part[] = []

  /** Looks a piece up among all lines, and from now on tells it of new ones:
   * so what it meets is known when it is asked. */
  watch(part: Part) {
    const number = this.watched.push(part) - 1
    const all = this.pieces
    const { at, cells } = part.trace
    this.work += 4 * cells.length
    for (let k = 0; k < cells.length; k++) {
      const [x, y, z] = [at[3 * k], at[3 * k + 1], at[3 * k + 2]]
      cells[k].spots.push(x, y, z, part.r, number)
      const c = cells[k].laid[this.own]
      if (!c.length) continue
      this.work += c.length / 5
      for (const q of c) {
        const line = all[q + 8]
        if (all[q + 7] < 0 || part.met.includes(line)) continue
        const d = part.r + all[q + 6] + GAP - 0.01
        if (toPiece(at, 3 * k, all, q) < d * d) part.met.push(line)
      }
    }
  }

  /** Tells the parts through a cell of a piece laid in it. */
  private tell({ spots }: Cell, q: number) {
    const all = this.pieces
    const line = all[q + 8]
    const r = all[q + 6] + GAP - 0.01
    this.work += spots.length / 20
    for (let k = 0; k < spots.length; k += 5) {
      const d = spots[k + 3] + r
      if (toPiece(spots, k, all, q) >= d * d) continue
      // The newest it met is the last in its list.
      const { met } = this.watched[spots[k + 4]]
      if (met[met.length - 1] !== line) met.push(line)
    }
  }

  /** The cables a piece that is watched meets. */
  meets(part: Part, owner: number, met: Set<number>) {
    this.work += 1 + part.met.length
    for (const n of part.met)
      if (!this.gone[n] && this.owners[n] !== owner) met.add(this.owners[n])
  }
}

/** From place `k` of a trace to piece `q` of a cell, squared. */
function toPiece(
  at: ArrayLike<number>,
  k: number,
  c: readonly number[],
  q: number
): number {
  const dx = at[k] - c[q]
  const dy = at[k + 1] - c[q + 1]
  const dz = at[k + 2] - c[q + 2]
  const ex = c[q + 3]
  const ey = c[q + 4]
  const ez = c[q + 5]
  const l = ex * ex + ey * ey + ez * ez
  const t = l ? Math.max(0, Math.min(1, (dx * ex + dy * ey + dz * ez) / l)) : 0
  return (dx - ex * t) ** 2 + (dy - ey * t) ** 2 + (dz - ez * t) ** 2
}

/** A cable's way from its port into a channel, to where it turns. */
interface Lead {
  /** Port, corners, and the turn into the channel. */
  line: P3[]
}

/** The same without the turn: straight down its column from `clear` on. */
interface Down {
  line: P3[]
  clear: number
}

/** From where to where a line reaches to the sides, by height. */
type Seen = Map<number, Span>
const SEEN = 3
function seenFromFront(pts: readonly P3[]): Seen {
  const seen: Seen = new Map()
  for (const [x, , z] of along(pts, 1.5)) {
    const k = Math.round(z / SEEN)
    const at = seen.get(k)
    if (!at) seen.set(k, [x, x])
    else {
      at[0] = Math.min(at[0], x)
      at[1] = Math.max(at[1], x)
    }
  }
  return seen
}

/** Whether two cables with their ports in the same order at both ends change
 * places on the way, seen from the front. */
function swaps(c: LayCable, seen: Seen, d: LayCable, other: Seen): boolean {
  if (!c.b || !d.b || c.via.a !== d.via.a) return false
  const from = d.a.p[0] - c.a.p[0]
  const to = d.b.p[0] - c.b.p[0]
  if (Math.min(Math.abs(from), Math.abs(to)) < 6 || from * to < 0) return false
  const [left, right] = from > 0 ? [seen, other] : [other, seen]
  for (const [k, a] of left) {
    const b = right.get(k)
    if (b && (a[0] > b[0] + 2 || a[1] > b[1] + 2)) return true
  }
  return false
}

/** Ports this many bends apart or less: no run between them. */
const NEAR = 2.6
/** How far a patch cable goes back into a channel without slots. */
const DEEP = 24

/** Rows used of a finger duct, from its lid back: of its thickest cables. */
const ROWS_IN = 6
/** What a sloped run falls from end to end (mm): no more height than that is
 * left between the turns. */
const FALLS = [0, 8, 16]
/** Whole lines gathered for one cable. */
const WHOLE = 120
/** Pairs of openings tried for ports near each other. */
const PAIRS = 24
/** How many openings lead a cable to one place in a duct. */
const PER_PLACE = 4
/** Lanes tried beside the one its height in the duct asks for. */
const LANES_NEAR = 5
/** How many cables may move without one fewer being left over. */
const MOVES = 50
/** Tried one after another, each from the start, until one holds them all: how
 * long those that had to move go first, then last, how much dearer each move
 * makes them, and how much chance there is in it. */
const TRIES_OVER: readonly [number, number, number][] = [
  [10, 1, 0.2],
  [25, 1, 0.5],
  [10, 0.3, 0.5],
  [5, 1, 1],
  [25, 0.3, 1],
  [10, 1, 0.5],
  [15, 0.5, 1],
  [10, 1, 2],
]
/** Ways from port to port looked at for one cable at a time, and how many more
 * each time it had to move: they come the shortest first. */
const WAYS = 40
const WAYS_MORE = 10
/** How many more once one is free, the last time round. */
const LAST = 2

/** The work one call may do, in places looked at: then those that are left take
 * the plain way in front. Counted, not timed, so the same cables always lie the
 * same. */
export const MOST_WORK = 48_000_000
export const WORK_EACH = 2_500_000

/** How often a cable in front may have to look for another place there. */
const AGAIN = 3

/** How many ways from a port onto its lane in a bundle are tried. */
const JOINS = 90

/** A piece of a cable's way. */
interface Part {
  id: number
  pts: P3[]
  trace: Trace
  length: number
  r: number
  /** What it costs on top, for one that hangs less well. */
  stiff?: number
  /** The lines it meets, also those taken away. */
  met: number[]
}
/** Pieces that start and end alike: any one of them will do. Each is only made
 * when it is asked for. */
class Group {
  private made: Part[] = []
  constructor(private more: Iterator<Part>) {}
  at(k: number): Part | null {
    while (this.made.length <= k) {
      const next = this.more.next()
      if (next.done) return null
      this.made.push(next.value)
    }
    return this.made[k]
  }
}
/** One way for one side of a cable: a piece of each group after the other,
 * from its port on, and about how long that is. */
interface Chain {
  groups: readonly Group[]
  about: number
}
/** A way a cable can take, as its two sides that join; a whole way from port to
 * port has one. */
interface Way {
  a: readonly Chain[]
  b: readonly Chain[] | null
  about: number
}

/** A slot's pitch: no end goes further back than this. */
const ONE_SLOT = 28

/** How far to the sides a cable may go. */
type Span = [number, number]

/** Straight out of a port before a cable may drift to its slot. */
const DRIFT = 8

/** How many ways from a port to one place are tried, and slots beside it. */
const LEADS = 3
const SLOTS_NEAR = 15
/** Where in an opening a cable may go, from one finger (-1) to the other. */
const ASIDE = [-1, -0.7, -0.4, 0, 0.4, 0.7, 1]
const ASIDE_FEW = [-1, 0, 1]
/** How many places in a manager one end looks at. */
const INSIDE = 14
/** How many depths of a vertical way are tried. */
const DEPTHS = 13
/** Whole lines tried for one cable before it goes in front. */
const TRIES = 60
/** Rows in front of the managers, for what finds no place in them. */
const ROWS_OUT = 24

/** A cable and its number. */
interface Laying {
  c: LayCable
  i: number
}

interface LayInput {
  managers: readonly LayManager[]
  verticals: readonly LayVertical[]
  cables: readonly LayCable[]
  /** Nothing goes further out than this (a closed door). */
  front?: number | null
}

/** A finger manager: openings between fingers, and a lid over their tips. */
const fingered = (m: LayManager) => m.slots.some((o) => o.wall > 0)

/** The cables in groups that share a manager. Sharing only a vertical way
 * doesn't count: there is room in one, and the managers of a whole rack would
 * be one search that runs out of work with nothing in its place. */
function together<T extends { c: LayCable }>(list: readonly T[]): T[][] {
  const groups: { keys: Set<string>; list: T[] }[] = []
  for (const o of list) {
    const { a, b, up, through } = o.c.via
    const at = [a, b, through].filter((k) => k != null)
    const keys = at.length ? at : up ? [up] : []
    const own = { keys: new Set(keys), list: [] as T[] }
    for (const g of groups.filter((h) => keys.some((k) => h.keys.has(k)))) {
      for (const k of g.keys) own.keys.add(k)
      own.list.push(...g.list)
      groups.splice(groups.indexOf(g), 1)
    }
    own.list.push(o)
    groups.push(own)
  }
  return groups.map((g) => g.list)
}

/** How long a line is. */
const lengthOf = (pts: readonly P3[]) =>
  pts.reduce((l, p, k) => l + (k ? size(sub(p, pts[k - 1])) : 0), 0)

/** Lays every cable. */
export function layManagers(
  input: LayInput,
  /** Told how much work it was. */
  spent?: { work: number }
): Map<string, LaidCable> {
  const managers = new Map(input.managers.map((m) => [m.key, m]))
  const verticals = new Map(input.verticals.map((v) => [v.key, v]))
  const front = input.front ?? -Infinity
  const out = new Map<string, LaidCable>()
  const { cables } = input
  const grid = new Grid()
  const laid = new Laid(grid, 0, Math.max(0, ...cables.map((c) => c.r)))
  /** The plugs on their own: they never move. */
  const plugs = new Laid(grid, 1, Math.max(0, ...cables.map((c) => c.r)))
  let looked = 0
  const work = () => looked + laid.work + plugs.work
  const inFingers = (c: LayCable) =>
    [c.via.a, c.via.b].some((key) => {
      const m = key ? managers.get(key) : null
      return m != null && fingered(m)
    })
  // The plugs stand in the way too, and the room each cable needs to turn
  // in front of its own. Those of a finger manager look for theirs together.
  cables.forEach((c, i) => {
    const ahead = inFingers(c) ? DRIFT : c.bend
    for (const e of [c.a, c.b])
      if (e)
        for (const all of [laid, plugs])
          all.add([plus(e.p, e.dir, ahead), plus(e.p, e.dir, -25)], c.r, ~i)
  })

  // The heights to look at closely: a finger's wall and where its folded tip
  // ends.
  const levels = [
    ...new Set(
      input.managers.flatMap((m) =>
        m.slots.flatMap((s) => (s.wall > 0 ? [s.z, s.z - s.side * TIP] : []))
      )
    ),
  ]
  const posts = [
    ...new Set(input.managers.flatMap((m) => m.rings.map((g) => g.x))),
  ]
  /** Where the lids of a cable's own finger managers are. */
  const lidsOf = (c: LayCable) => {
    const key = `${c.r}|${c.via.a}|${c.via.b}`
    let known = lids.get(key)
    if (known) return known
    known = []
    for (const k of new Set([c.via.a, c.via.b])) {
      const m = k ? managers.get(k) : null
      if (!m || !fingered(m)) continue
      const zs = m.slots.map((o) => o.z)
      known.push({
        x0: m.x0 - CHECK,
        x1: m.x1 + CHECK,
        // A place apart, as it may come in between two of them.
        z0: Math.min(...zs) - CHECK,
        z1: Math.max(...zs) + CHECK,
        tip: Math.min(...m.slots.map((o) => o.y0)) + c.r - 0.01,
      })
    }
    lids.set(key, known)
    return known
  }
  const lids = new Map<
    string,
    { x0: number; x1: number; z0: number; z1: number; tip: number }[]
  >()

  /** Whether a line runs through metal, looked at closely by a wall. With
   * `lidded` also whether it would keep the lid of its own finger managers
   * open: in their height no part of it may be ahead of the finger tips. */
  const touches = (
    pts: readonly P3[],
    r: number,
    lidded?: LayCable
  ): boolean => {
    let [low, high] = [Infinity, -Infinity]
    for (const [, y, z] of pts) {
      if (y - r < front) return true
      if (z < low) low = z
      if (z > high) high = z
    }
    const reach = r + 40
    const near = input.managers.filter(
      (m) => m.z1 > low - reach && m.z0 < high + reach
    )
    const beyond = input.verticals.filter(
      (v) => v.z1 > low - reach && v.z0 < high + reach
    )
    const over = lidded ? lidsOf(lidded) : []
    if (!near.length && !beyond.length) return false
    const close = levels.filter((z) => z > low - r - 5 && z < high + r + 5)
    const beside = near.some((m) => m.rings.length) ? posts : []
    // Ahead of the managers and between the vertical ways there is no metal.
    const ahead = Math.min(...near.map((m) => wallsOf(m).front)) - r - 3
    const [left, right] = [
      Math.max(-Infinity, ...beyond.map((v) => (v.x1 < 0 ? v.x1 : -Infinity))),
      Math.min(Infinity, ...beyond.map((v) => (v.x1 < 0 ? Infinity : v.x0))),
    ]
    const p: P3 = [0, 0, 0]
    const hit = (far: number) => {
      looked += 4
      for (const m of near) if (inManager(m, p, far)) return true
      for (const v of beyond) if (inVertical(v, p, far)) return true
      return false
    }
    for (let i = 0; i < pts.length; i++) {
      const b = pts[i]
      const a = pts[i && i - 1]
      const [dx, dy, dz] = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
      const to = (t: number) => {
        p[0] = a[0] + dx * t
        p[1] = a[1] + dy * t
        p[2] = a[2] + dz * t
      }
      const l = Math.sqrt(dx * dx + dy * dy + dz * dz)
      const n = Math.max(1, Math.ceil(l / CHECK))
      for (let k = 1; k <= n; k++) {
        to(k / n)
        if (
          !over.length &&
          p[1] < ahead &&
          p[0] > left + r + 3 &&
          p[0] < right - r - 3
        ) {
          looked++
          continue
        }
        if (hit(r)) return true
        for (const o of over)
          if (
            p[1] < o.tip &&
            p[2] > o.z0 &&
            p[2] < o.z1 &&
            p[0] > o.x0 &&
            p[0] < o.x1
          )
            return true
        let wall = false
        for (const z of close) if (Math.abs(p[2] - z) < r + 5) wall = true
        for (const x of beside) if (Math.abs(p[0] - x) < r + 9) wall = true
        if (!i || !wall) continue
        // Nothing near its middle: nothing near any of it.
        to((k - 0.5) / n)
        if (!hit(r + l / n / 2)) continue
        const m = Math.ceil(l / n / 0.5)
        for (let q = 1; q < m; q++) {
          to((k - 1 + q / m) / n)
          if (hit(r)) return true
        }
      }
    }
    return false
  }

  /** Whether the straight piece between two corners, less what their bends
   * take, goes through a finger or past the lid: asked before the whole line
   * is made. */
  const barred = (
    c: LayCable,
    from: P3,
    to: P3,
    less: number,
    lessTo: number
  ): boolean => {
    const d = sub(to, from)
    const l = size(d)
    if (!d[2] || l < 1) return false
    for (const z of levels) {
      const t = (z - from[2]) / d[2]
      if (t * l < less || (1 - t) * l < lessTo) continue
      const p = plus(from, d, t)
      looked++
      if (input.managers.some((m) => inManager(m, p, c.r + 0.1))) return true
      if (
        lidsOf(c).some(
          (o) =>
            p[1] < o.tip && z > o.z0 && z < o.z1 && p[0] > o.x0 && p[0] < o.x1
        )
      )
        return true
    }
    return false
  }

  /** Set when all is full: then they lie in front, as well as it goes. */
  let crowded = false
  /** Whether it may then lie over the plugs too. */
  let pastPlugs = true
  const hits = (pts: readonly P3[], r: number, owner: number) =>
    crowded
      ? !pastPlugs && plugs.hits(grid.trace(pts), r, owner)
      : laid.hits(grid.trace(pts), r, owner)

  const sideOf = (e: LayPort, m: LayManager): 1 | -1 =>
    e.p[2] > (m.z0 + m.z1) / 2 ? 1 : -1

  const widest = Math.max(0, ...cables.map((c) => c.r))
  const stiffest = Math.max(0, ...cables.map((c) => c.bend))
  /** Where the columns start: behind the fingers' tips. */
  const channels = input.managers.filter((m) => !m.brush)
  const first = Math.max(-Infinity, ...channels.map((m) => m.y0))
  const tips = Math.min(
    0,
    ...channels.flatMap((m) => [
      m.y0,
      ...m.slots.map((s) => s.y0),
      ...m.rings.map((g) => g.y0 - 6),
    ])
  )

  /** The columns a manager has for a cable, the front one first. */
  const columns = (m: LayManager, c: LayCable): number[] => {
    const n = c.r + METAL_GAP + 0.15
    const pitch = 2 * c.r + GAP
    const rear = Math.min(m.y1, ...m.slots.map((s) => s.y1)) - n
    const at: number[] = []
    if (fingered(m)) {
      // From just behind the lid: between the tips there is room too.
      const tip = Math.min(...m.slots.map((o) => o.y0)) + c.r + 0.05
      const last = Math.min(rear, tip + ROWS_IN * (2 * widest + GAP) - 1)
      for (let y = tip; y <= last; y += pitch) {
        // The one that ends just among the tips goes behind them: there it
        // has the channel's whole height.
        if (y < m.y0 + n && y + pitch / 2 > m.y0 + n) y = m.y0 + n
        at.push(y)
      }
      return at
    }
    // The managers share their columns, so a cable keeps its own.
    let y = first + n
    while (y - pitch >= m.y0 + n - 1e-6) y -= pitch
    for (; y <= rear + 1e-6; y += pitch) at.push(y)
    return at
  }

  /** The slot somebody chose for the cable at this port. */
  const chosen = (c: LayCable, e: LayPort): LaySlot | undefined => {
    const a = e === c.a
    const name = a ? c.slots?.a : c.slots?.b
    const key = a ? c.via.a : (c.via.b ?? c.via.a)
    if (!name || !key) return undefined
    return managers.get(key)?.slots.find((s) => s.name === name)
  }

  /** Where a cable from `e` may go through a manager's side: the slot
   * nearest its port first. */
  const slotsAt = (
    m: LayManager,
    side: 1 | -1,
    c: LayCable,
    e: LayPort,
    aside: readonly number[] = ASIDE,
    most = SLOTS_NEAR
  ) => {
    const n = c.r + METAL_GAP
    const xs: number[] = []
    const only = chosen(c, e)
    for (const s of only ? [only] : m.slots) {
      if (s.side !== side || s.x1 - s.x0 < 2 * n) continue
      if (s.wall > 0) {
        const mid = (s.x0 + s.x1) / 2
        const free = Math.max(0, mid - s.x0 - n - 0.1)
        for (const k of aside) xs.push(mid + k * free)
        continue
      }
      // A wide gap between two rings: a row of places, one at the port.
      const pitch = 2 * c.r + GAP
      const at = Math.max(s.x0 + n, Math.min(s.x1 - n, e.p[0]))
      for (let k = -4; k <= 4; k++) {
        const x = at + k * pitch
        if (x >= s.x0 + n && x <= s.x1 - n) xs.push(x)
      }
    }
    return xs
      .sort((p, q) => Math.abs(p - e.p[0]) - Math.abs(q - e.p[0]))
      .slice(0, most)
  }

  /** The ways from a port into a column at (x, y), the shortest first. Each
   * is good for every layer past where it has turned down. */
  const downs = (
    c: LayCable,
    e: LayPort,
    x: number,
    y: number,
    side: 1 | -1
  ) => {
    const key = `${c.r}|${c.bend}|${e.p.join()}|${x}|${y}|${side}`
    let known = tried.get(key)
    if (!known) tried.set(key, (known = findDowns(c, e, x, y, side)))
    return known
  }
  const tried = new Map<string, Down[]>()
  const findDowns = (
    c: LayCable,
    e: LayPort,
    x: number,
    y: number,
    side: 1 | -1
  ): Down[] => {
    const found: Down[] = []
    // Looked at a hair wider, so the whole line passes too.
    const keep = (line: P3[], ts: number) => {
      // No better than one it has: no need to look.
      const clear = line[line.length - 1][2] - side * ts
      if (found.some((o) => (clear - o.clear) * side < 1.5)) return true
      const [, , z] = line[line.length - 1]
      const pts = bent([...line, [x, y, z - side * (ts + 1)]], c.bend)
      if (!pts) return false
      if (touches(pts, c.r + 0.1, c)) return false
      found.push({ line, clear: z - side * ts })
      return true
    }
    const across = x - e.p[0]
    for (const far of [1.02, 1.12, 1.25, 0.8, 0.6, 1.45, 1.7])
      // Over to the opening on the way out, on the way down, or both.
      for (const over of Math.abs(across) < 0.3 ? [0] : [0, 1, 0.5])
        for (const low of [0, 8]) {
          const o = plus(e.p, e.dir, far * c.bend)
          const q: P3 = [o[0] + over * across, o[1], o[2] - side * low]
          const from = plus(e.p, e.dir, DRIFT)
          const start = over || low ? [e.p, from, q] : [e.p, q]
          for (let g = 5; g < 64; g += 6) {
            const d: P3 = [x - q[0], y - q[1], -side * g]
            const l = size(d)
            const ts = c.bend * halfTan(g / l)
            if (ts > l) continue
            const end: P3 = [x, y, q[2] - side * g]
            if (barred(c, q, end, c.bend * halfTan(g / l) + c.bend, ts))
              continue
            if (keep([...start, end], ts)) break
          }
        }
    // The ones that are down in their column first leave the most height.
    return found
      .sort((p, q) => (q.clear - p.clear) * side)
      .filter((p, k, all) => !k || Math.abs(p.clear - all[k - 1].clear) > 1.5)
      .slice(0, 2 * LEADS)
  }

  /** Where no slot holds a cable to one place, the way from a port down (up)
   * and along at once, toward `s`, onto the line at (y, z): it needs less
   * height than two turns. The shortest first. */
  const slants = (c: LayCable, e: LayPort, y: number, z: number, s: number) => {
    const key = `${c.r}|${c.bend}|${e.p.join()}|${y}|${z}|${s}`
    const known = slanted.get(key)
    if (known) return known
    const found: Lead[] = []
    slanted.set(key, found)
    for (const dx of [1.2, 1.6, 2.1, 2.8, 3.6, 4.6]) {
      if (found.length >= 2 * LEADS) break
      const at: P3 = [e.p[0] + s * dx * c.bend, y, z]
      let last = -Infinity
      for (let a = c.bend * 0.8; a < c.bend * 2.4; a += 2) {
        if (a - last < 4 * c.r) continue
        const q = plus(e.p, e.dir, a)
        const d = sub(at, q)
        const l = size(d)
        const tq = c.bend * halfTan(dot(d, e.dir) / l)
        if (tq > a || tq + c.bend * halfTan((s * d[0]) / l) > l) continue
        const pts = bent([e.p, q, at, [at[0] + s * c.bend, y, z]], c.bend)
        if (!pts || touches(pts, c.r + 0.1)) continue
        found.push({ line: [e.p, q, at] })
        // Once more, further out: past the port below it.
        if (last > 0) break
        last = a
      }
    }
    return found
  }
  const slanted = new Map<string, Lead[]>()

  /** The ways from a port to the turn at `at`, the shortest first; `to`: on
   * to there. Down its column and round, or - with less height - still on
   * its way back into the column as it turns. */
  const leads = (c: LayCable, e: LayPort, at: P3, to: P3): Lead[] => {
    const side = e.p[2] > at[2] ? 1 : -1
    const d = sub(to, at)
    const l = size(d)
    const on: P3 = [d[0] / l, d[1] / l, d[2] / l]
    const tail = c.bend * halfTan(-side * on[2])
    const found = downs(c, e, at[0], at[1], side)
      .filter((o) => (o.clear - at[2]) * side >= tail)
      .map((o) => ({ line: [...o.line, at] }))
    if (found.length || Math.abs(on[0]) < 0.9) return found
    const key = `${c.r}|${c.bend}|${e.p.join()}|${at.join()}|${on[0]}`
    let known = merged.get(key)
    if (!known) merged.set(key, (known = findMerged(c, e, at, on)))
    return known
  }
  const merged = new Map<string, Lead[]>()
  /** With this much height there was no such way, so with less neither. */
  const short = new Map<string, number>()
  const findMerged = (c: LayCable, e: LayPort, at: P3, on: P3): Lead[] => {
    const key = `${c.r}|${c.bend}|${e.p.join()}|${at[0]}|${at[1]}|${on[0] > 0}`
    const height = Math.abs(at[2] - e.p[2])
    if (height <= (short.get(key) ?? 0)) return []
    for (let a = c.bend * 0.6; a <= c.bend * 2 + 40; a += 3) {
      const o = plus(e.p, e.dir, a)
      const aside = Math.abs(at[0] - o[0])
      if (aside > a * 0.7) continue
      const start: P3[] =
        aside > 0.3
          ? [e.p, plus(e.p, e.dir, DRIFT), [at[0], o[1], o[2]]]
          : [e.p, o]
      const q = start[start.length - 1]
      const d = sub(at, q)
      const l = size(d)
      const f = sub(q, start[start.length - 2])
      const tq = c.bend * halfTan(dot(d, f) / l / size(f))
      if (tq > a || tq + c.bend * halfTan(dot(d, on) / l) > l) continue
      if (barred(c, q, at, tq, c.bend * halfTan(dot(d, on) / l))) continue
      const pts = bent([...start, at, plus(at, on, c.bend + 1)], c.bend)
      if (pts && !touches(pts, c.r + 0.1, c)) return [{ line: [...start, at] }]
    }
    short.set(key, height)
    return []
  }

  /** A cable's layers in a manager, in the order it tries them. */
  const layers = (m: LayManager, c: LayCable, from: number, up: boolean) => {
    const n = c.r + METAL_GAP
    const pitch = 2 * c.r + GAP
    const count = Math.max(
      0,
      Math.floor((m.z1 - m.z0 - 2 * n + 1e-6) / pitch) + 1
    )
    const at = Array.from({ length: count }, (_, i) =>
      up ? m.z0 + n + i * pitch : m.z1 - n - i * pitch
    )
    const start = Math.min(Math.max(0, from), Math.max(0, count - 1))
    return [...at.slice(start), ...at.slice(0, start).reverse()]
  }

  const place = (
    c: LayCable,
    i: number,
    line: P3[],
    outside: boolean,
    rule?: { span: Span; tidy: boolean }
  ) => {
    const pts = bent(line, c.bend)
    if (!pts) return false
    if (rule && pts.some((p) => p[0] < rule.span[0] || p[0] > rule.span[1]))
      return false
    if (touches(pts, c.r, outside ? undefined : c) || hits(pts, c.r, i))
      return false
    if (gather) {
      return gather({
        id: ++made,
        pts,
        trace: grid.trace(pts),
        length: lengthOf(pts),
        r: c.r,
        met: [],
      })
    }
    if (rule) {
      const seen = seenFromFront(pts)
      if (rule.tidy && patched.some((o) => swaps(c, seen, o.c, o.seen)))
        return false
      patched.push({ c, i, seen })
    }
    laid.add(pts, c.r, i)
    out.set(c.id, { points: pts, outside, crowded })
    return true
  }
  let made = 0
  /** Set while lines are only collected, not laid: whether that is enough. */
  let gather: ((part: Part) => boolean) | null = null
  /** The patch cables laid so far, as seen from the front. */
  const patched: { c: LayCable; i: number; seen: Seen }[] = []
  /** How far out a cable turns down toward depth `y`, `h` lower: past there
   * when it comes back, as its turn is then more than square. */
  const turnOut = (c: LayCable, e: LayPort, y: number, h: number) => {
    let at = Math.min(y, e.p[1] - c.bend - 0.5)
    for (let k = 0; k < 4 && at < y - 0.01; k++) {
      const back = Math.atan2(y - at, h)
      at = e.p[1] - c.bend * Math.tan(Math.PI / 4 + back / 2) - 0.5
    }
    return at
  }

  /** A port's drop onto the line at (y, z) that runs on toward `s`: straight
   * down and round, else down and along at once, which needs less height. */
  const drops = (c: LayCable, e: LayPort, y: number, z: number, s: number) => {
    const key = `${c.r}|${c.bend}|${e.p.join()}|${y}|${z}|${s}`
    let known = dropped.get(key)
    if (known) return known
    known = []
    dropped.set(key, known)
    const ahead = turnOut(c, e, y, Math.abs(z - e.p[2]))
    for (const over of [0, 1, 1.3, 1.7, 2.2]) {
      const at: P3 = [e.p[0] + s * over * c.bend, y, z]
      const line: P3[] = [e.p, [e.p[0], ahead, e.p[2]], at]
      const pts = bent([...line, [at[0] + s * 1.01 * c.bend, y, z]], c.bend)
      if (!pts || touches(pts, c.r + 0.05)) continue
      known.push(line)
      if (known.length > 1) break
    }
    return known
  }
  const dropped = new Map<string, P3[][]>()

  /** From port to port, nearly straight, at depth `y`. */
  const straight = (
    c: LayCable,
    i: number,
    y: number,
    outside: boolean,
    rule: { span: Span; tidy: boolean }
  ): boolean => {
    const [a, b] = [c.a, c.b!]
    const dx = b.p[0] - a.p[0]
    const dz = b.p[2] - a.p[2]
    const back = Math.abs(dz) / 2
    const [ya, yb] = [turnOut(c, a, y, back), turnOut(c, b, y, back)]
    if (Math.abs(dx) > Math.min(NEAR * c.bend, 0.8 * Math.abs(dz))) return false
    // The whole height to get there, else the upper or the lower part.
    for (const [f, g] of [
      [0, 1],
      [0, 0.6],
      [0.4, 1],
      [0.2, 0.8],
      [0, 0.45],
      [0.55, 1],
    ]) {
      const line: P3[] = [a.p, [a.p[0], ya, a.p[2]]]
      if (y > Math.max(ya, yb) + 1 && f === 0 && g === 1)
        line.push([a.p[0] + dx / 2, y, a.p[2] + dz / 2])
      if (f > 0) line.push([a.p[0], y, a.p[2] + f * dz])
      if (g < 1) line.push([b.p[0], y, a.p[2] + g * dz])
      line.push([b.p[0], yb, b.p[2]], b.p)
      if (place(c, i, line, outside, rule)) return true
    }
    return false
  }

  /** From port to port with one drop, one run at depth `y` and height `z`,
   * and one drop. */
  const level = (
    c: LayCable,
    i: number,
    y: number,
    z: number,
    outside: boolean,
    rule: { span: Span; tidy: boolean }
  ): boolean => {
    const s = Math.sign(c.b!.p[0] - c.a.p[0]) || 1
    for (const p of drops(c, c.a, y, z, s))
      for (const q of drops(c, c.b!, y, z, -s))
        if (place(c, i, [...p, ...[...q].reverse()], outside, rule)) return true
    return false
  }

  /** From port to port through one manager without openings. */
  const patch = (
    c: LayCable,
    i: number,
    m: LayManager,
    tidy: boolean
  ): boolean => {
    const b = c.b!
    // Past its ports: a little, and more on a long run.
    const far = 0.1 * Math.abs(b.p[0] - c.a.p[0])
    const beyond = Math.max(0.3 * c.bend, Math.min(0.6 * c.bend, far))
    const rule = { span: spanOf(c, tidy ? beyond : 0.6 * c.bend), tidy }
    // The depth its bends come out at, or the nearest to it.
    const own = Math.min(c.a.p[1], b.p[1]) - c.bend - 0.5
    const cols = columns(m, c).sort(
      (p, q) => Math.abs(p - own) - Math.abs(q - own)
    )
    if (cols.some((y) => straight(c, i, y, false, rule))) return true
    // The first at a height lies deepest: the next ones come down in front.
    const back = cols.filter((y) => y < own + DEEP).sort((p, q) => q - p)
    return layers(m, c, 0, sideOf(c.a, m) > 0).some((z) =>
      back.some((y) => level(c, i, y, z, false, rule))
    )
  }

  /** The whole ways from port to port through a finger manager, for ports too
   * near each other to join halfway: each opening with each, in every column
   * and height. */
  const wholes = (c: LayCable, i: number, m: LayManager, tidy: boolean) => {
    const b = c.b!
    const [sa, sb] = [sideOf(c.a, m), sideOf(b, m)]
    const go = Math.abs(b.p[0] - c.a.p[0])
    const beyond = Math.max(0.3 * c.bend, Math.min(0.6 * c.bend, 0.1 * go))
    const [from, to] = spanOf(c, tidy ? beyond : 0.6 * c.bend)
    const off = (x: number, e: LayPort, toward: number) => {
      const d = (x - e.p[0]) * (Math.sign(toward - e.p[0]) || 1)
      return d < 0 ? -4 * d : d
    }
    // Not along the ports to a slot further off.
    const within = (x: number, e: LayPort) =>
      !!chosen(c, e) ||
      (x >= from && x <= to && (!tidy || Math.abs(x - e.p[0]) < 0.7 * ONE_SLOT))
    const ys = slotsAt(m, sb, c, b).filter((x) => within(x, b))
    // One slot for both ends before two.
    const pairs = slotsAt(m, sa, c, c.a)
      .filter((x) => within(x, c.a))
      .flatMap((x) =>
        ys.map((y) => ({
          x,
          y,
          cost:
            off(x, c.a, b.p[0]) +
            off(y, b, c.a.p[0]) +
            (sa !== sb && Math.abs(x - y) < 6 ? 0 : 14),
        }))
      )
      .sort((p, q) => p.cost - q.cost)
      .slice(0, PAIRS)
    const mid = (m.z0 + m.z1) / 2
    const zs = layers(m, c, 0, sa > 0)
    const joined = function* (ta: P3, tb: P3): Generator<Part> {
      const lb = leads(c, b, tb, ta).slice(0, 2)
      if (!lb.length) return
      for (const p of leads(c, c.a, ta, tb).slice(0, 2))
        for (const q of lb) {
          const line = [...p.line, ...[...q.line].reverse()]
          const part = partOf(c, i, line)
          if (part && part.pts.every((o) => o[0] >= from && o[0] <= to))
            yield part
        }
    }
    const found: Way[] = []
    for (const { x, y, cost } of pairs) {
      const tries: [number, number][] =
        Math.abs(x - y) >= 2 * c.bend
          ? zs.map((z) => [z, z])
          : sa === sb
            ? []
            : [30, 24, 18, 12, 6, 0].map((h) => [mid + sa * h, mid + sb * h])
      for (const col of columns(m, c))
        tries.forEach(([za, zb], k) => {
          const about = cost + depthOf(c, col) + k
          const group = new Group(joined([x, col, za], [y, col, zb]))
          found.push({ a: [{ groups: [group], about }], b: null, about })
        })
    }
    return found.sort((p, q) => p.about - q.about)
  }

  /** How far a column lies from where a cable comes round out of its port. */
  const depthOf = (c: LayCable, y: number) =>
    2 * Math.abs(y - (c.a.p[1] - c.bend))

  /** How far to the sides a cable between two ports may go. */
  const spanOf = (c: LayCable, beyond: number): Span => [
    Math.min(c.a.p[0], c.b!.p[0]) - beyond,
    Math.max(c.a.p[0], c.b!.p[0]) + beyond,
  ]

  /** The same shapes in front of everything. */
  const passBy = (c: LayCable, i: number, tidy: boolean): boolean => {
    if (!c.b) return false
    const rule = { span: spanOf(c, 1), tidy }
    const pitch = 2 * c.r + GAP
    const [low, high] = [c.a.p[2], c.b.p[2]].sort((p, q) => p - q)
    const zs: number[] = []
    for (let z = low + 0.7 * c.bend; z <= high - 0.7 * c.bend; z += pitch)
      zs.push(z)
    // The first one lies furthest from the port it starts at.
    if (c.a.p[2] < c.b.p[2]) zs.reverse()
    for (let k = 0; k < ROWS_OUT; k++) {
      const y = tips - c.r - 2 - k * (2 * widest + GAP)
      if (y - c.r < front) return false
      if (straight(c, i, y, true, rule)) return true
      if (zs.some((z) => level(c, i, y, z, true, rule))) return true
    }
    return false
  }

  /** The corners from a channel's end (or in front of it) into a vertical
   * way's lane at `lx`, `ly`, on to `toward`. */
  const intoLane = (
    c: LayCable,
    v: LayVertical,
    from: { y: number; z: number; k: number; rear: number },
    lx: number,
    ly: number,
    toward: number
  ): P3[] => {
    const s = lx > 0 ? 1 : -1
    const pitch = 2 * c.r + GAP
    const inner = s > 0 ? v.x0 : -v.x1
    const need = c.r + METAL_GAP
    // Past the front edge of its side, or straight in where that is open.
    const over = v.open === "front" ? v.y0 - need : Infinity
    // Every column moves out by the same, each a little later than the one
    // in front of it, so they stay as far apart as they were.
    const shift =
      v.open === "front" ? Math.max(0, from.rear - over + 0.3) : from.y - ly
    const line: P3[] = []
    let y = from.y
    if (Math.abs(shift) > 0.01) {
      y = from.y - shift
      // As gently as so small a step needs, at most half square.
      const t = lean(shift, c.bend)
      const go = Math.abs(shift) / Math.tan(t)
      const lag = from.k * pitch * Math.tan(t / 2)
      const x0 = inner - 4 - c.bend * Math.tan(t / 2) - go - 4 * pitch * 0.42
      line.push([s * (x0 + lag), from.y, from.z])
      line.push([s * (x0 + lag + go), y, from.z])
    }
    line.push([lx, y, from.z])
    if (Math.abs(ly - y) > 0.01) {
      const off = Math.abs(ly - y)
      // Gently, or as steep as it must with little height.
      const room = Math.abs(toward - from.z) / 2 - c.bend * 0.7
      const least = off / Math.tan(lean(off, c.bend))
      const h = Math.max(
        least,
        Math.min(Math.max(c.bend * 1.6, off * 1.3), room)
      )
      line.push([lx, ly, from.z + Math.sign(toward - from.z) * h])
    }
    return line
  }

  interface Turn {
    line: P3[]
    y: number
    z: number
    /** Its column, and the depth of the last one. */
    k: number
    rear: number
    inside: boolean
  }

  /** Where a cable's end may turn toward the vertical way: in its manager,
   * or in front of everything (no manager there, or no place in it). Those
   * of finger managers are `fronts`. */
  const turns = (
    c: LayCable,
    i: number,
    e: LayPort,
    m: LayManager | null,
    s: number,
    rank: number,
    past = false
  ): { inside: Turn[]; free: Turn[] } => {
    const inside: Turn[] = []
    const free: Turn[] = []
    /** The first of these leads with a free run on to the end. */
    const clear = (list: readonly Lead[], y: number, z: number, end: number) =>
      list.find((l) => {
        const pts = bent([...l.line, [end, y, z]], c.bend)
        if (!pts) return false
        return !hits(pts, c.r, i)
      })
    if (m && !past) {
      const side = sideOf(e, m)
      const cols = columns(m, c)
      const end = s > 0 ? m.x1 : m.x0
      const rear = cols[cols.length - 1]
      // The longest runs lie furthest from the side they come in by.
      const heights = layers(m, c, rank, side > 0)
      for (let k = cols.length - 1; k >= 0 && inside.length < INSIDE; k--) {
        const y = cols[k]
        let n = 0
        for (const z of heights) {
          const got = clear(slants(c, e, y, z, s), y, z, end)
          if (!got) continue
          inside.push({ line: got.line, y, z, k, rear, inside: true })
          if (++n >= 2) break
        }
      }
    }
    // In front of the rings, in the same layers.
    const pitch = 2 * c.r + GAP
    const side = m ? sideOf(e, m) : 1
    const heights = m
      ? layers(m, c, 0, side > 0)
      : Array.from({ length: 10 }, (_, k) => e.p[2] - c.bend - k * pitch)
    const end = s * 235
    for (let k = 0; k < ROWS_OUT && free.length < INSIDE; k++) {
      const y = (m ? tips - c.r - 2 : e.p[1] - c.bend) - k * (2 * widest + GAP)
      if (y - c.r < front) break
      for (const z of heights) {
        const got = clear(slants(c, e, y, z, s), y, z, end)
        if (!got) continue
        free.push({ line: got.line, y, z, k: 0, rear: y, inside: false })
        break
      }
    }
    // Without the room to drop first, a port near the side has its cable go
    // straight there.
    for (let k = 0, n = 0; k < ROWS_OUT && n < 4; k++) {
      const y = Math.min(tips - c.r - 2, e.p[1] - c.bend - 0.5) - k * pitch
      if (y - c.r < front) break
      const line: P3[] = [e.p, [e.p[0], y, e.p[2]]]
      const got = clear([{ line }], y, e.p[2], end)
      if (!got) continue
      free.push({ line, y, z: e.p[2], k: 0, rear: y, inside: false })
      n++
    }
    return { inside, free }
  }

  /** From a port through its manager to the vertical way, and on. */
  const goUp = (
    c: LayCable,
    i: number,
    rank: number,
    rankB: number,
    past = false
  ) => {
    const v = verticals.get(c.via.up!)
    if (!v) return false
    const s = v.x0 + v.x1 > 0 ? 1 : -1
    const ma = (c.via.a && managers.get(c.via.a)) || null
    const mb = (c.via.b && managers.get(c.via.b)) || null
    const pitch = 2 * c.r + GAP
    const need = v.wall + c.r + METAL_GAP
    const [near, wide] = [s > 0 ? v.x0 : -v.x1, v.x1 - v.x0]
    const ta = turns(c, i, c.a, ma, s, rank, past)
    const tb = c.b ? turns(c, i, c.b, mb, s, rankB, past) : null
    const lanes: number[] = []
    for (let x = near + need; x <= near + wide - need + 1e-6; x += pitch)
      lanes.push(s * x)
    const depths: number[] = []
    for (let y = v.y0 + need; y <= v.y1 - need + 1e-6; y += pitch)
      depths.push(y)
    /** Whether a turn's own part, into a lane, is free: asked once. */
    const free = new Map<Turn, Map<string, boolean>>()
    const enters = (t: Turn, lx: number, ly: number, toward: number) => {
      let known = free.get(t)
      if (!known) free.set(t, (known = new Map()))
      const key = `${lx}|${ly}`
      let ok = known.get(key)
      if (ok == null) {
        const on = intoLane(c, v, t, lx, ly, toward)
        const z = on[on.length - 1][2] + Math.sign(toward - t.z) * c.bend
        const pts = bent([...t.line, ...on, [lx, ly, z]], c.bend)
        ok =
          pts != null &&
          !hits(pts, c.r, i) &&
          !touches(pts, c.r + 0.05, t.inside ? c : undefined)
        known.set(key, ok)
      }
      return ok
    }
    /** How high it stays in its lane before its last points: further, when
     * it comes in as high as that itself. */
    const stays = (o: LayCable, from: number) => {
      const end = o.tail![0][2]
      const way = Math.sign(end - from) || 1
      const least = from + way * 2.4 * o.bend
      const z = o.level ?? end
      return (z - least) * way >= 0 ? z : least
    }
    let left = TRIES
    const go = (a: Turn, b: Turn | null): boolean => {
      const endZ = b ? b.z : stays(c, a.z)
      const down = endZ < a.z
      // Of two going down the lower one lies nearer the rack's middle, and
      // the rear columns nearer than the front ones: those pass before them.
      const over = ma ? (down ? a.z - ma.z0 : ma.z1 - a.z) : 0
      const layer = Math.max(0, Math.floor(over / pitch))
      const cols = ma ? columns(ma, c).length : 1
      const block = Math.floor(lanes.length / cols)
      const wish = Math.min(
        lanes.length - 1,
        block > 2 ? (cols - 1 - a.k) * block + Math.min(layer, block) : layer
      )
      const xs = [...lanes.slice(wish), ...lanes.slice(0, wish).reverse()]
      const dk = Math.min(a.k, depths.length - 1)
      const ys =
        v.open === "inner" && a.y >= v.y0 + need && a.y <= v.y1 - need
          ? [a.y]
          : [...depths.slice(dk), ...depths.slice(0, dk)].slice(
              0,
              past ? 5 : DEPTHS
            )
      for (const ly of ys)
        for (const lx of xs) {
          if (left <= 0) return false
          if (!enters(a, lx, ly, endZ) || (b && !enters(b, lx, ly, a.z)))
            continue
          const line = [...a.line, ...intoLane(c, v, a, lx, ly, endZ)]
          if (b)
            line.push(
              ...intoLane(c, v, b, lx, ly, a.z).reverse(),
              ...[...b.line].reverse()
            )
          else {
            // Over to its last points as soon or as late as it is free.
            const end = c.tail![0][2]
            const way = Math.sign(end - endZ) || 1
            const lane = [...line]
            for (let z = endZ; (end - z) * way > 1.5 * c.bend; z += way * 30)
              if (
                place(
                  c,
                  i,
                  [...lane, [lx, ly, z], ...c.tail!],
                  ma != null && !a.inside
                )
              )
                return true
            line.push([lx, ly, endZ], ...c.tail!)
          }
          left--
          if (
            place(
              c,
              i,
              line,
              (ma != null && !a.inside) || (mb != null && !b?.inside)
            )
          )
            return true
        }
      return false
    }
    /** Each turn with each at the other end, the first ones first and the
     * same column at both before another. */
    const pairs = (as: Turn[], bs: Turn[] | null): [Turn, Turn | null][] =>
      bs
        ? as
            .flatMap((a, n) =>
              bs.map((b, k) => ({ a, b, cost: n + k + (a.k === b.k ? 0 : 6) }))
            )
            .sort((p, q) => p.cost - q.cost)
            .map(({ a, b }): [Turn, Turn] => [a, b])
        : as.map((a) => [a, null])
    const inB = tb ? (mb && !past ? tb.inside : tb.free) : null
    const best = pairs(ma && !past ? ta.inside : ta.free, inB)
    for (const [a, b] of best) if (go(a, b)) return true
    if (past) return false
    left = TRIES
    const all = pairs(
      [...ta.inside.slice(0, 3), ...ta.free],
      tb ? [...tb.inside.slice(0, 3), ...tb.free] : null
    )
    for (const [a, b] of all) if (go(a, b)) return true
    return false
  }

  const free = (line: P3[], c: LayCable, i: number) => {
    const pts = bent(line, c.bend)
    if (!pts) return false
    return !hits(pts, c.r, i) && !touches(pts, c.r + 0.05)
  }

  /** From a port on this face through a brush to one on the other face, in
   * three parts: a small loop straight down (up) from its port and back
   * through the brush, sideways only behind the plate, and a loop into the
   * rear port. */
  const pierce = (c: LayCable, i: number, m: LayManager): boolean => {
    const { a, b } = c
    if (!b || !m.brush) return false
    const { x0, x1, z0, z1, deep } = m.brush
    const pitch = 2 * c.r + GAP
    const n = c.r + METAL_GAP + 0.1
    const round = 2 * c.bend + 0.1
    const mid = (z0 + z1) / 2
    const near = (list: number[], to: number) =>
      list.sort((p, q) => Math.abs(p - to) - Math.abs(q - to) || p - q)

    // In front: its own place, else the nearest free one.
    const down = a.p[2] > mid ? -1 : 1
    const own = Math.max(x0 + n, Math.min(x1 - n, a.p[0]))
    const xs = near(
      [-3, -2, -1, 0, 1, 2, 3]
        .map((k) => own + k * pitch)
        .filter((x) => x >= x0 + n && x <= x1 - n),
      own
    )
    // As far from the port as its two bends need, and still in the brush.
    const least = a.p[2] + down * round
    const zs = near(
      [least, mid, mid - pitch, mid + pitch].filter(
        (z) => z >= z0 + n && z <= z1 - n && (z - least) * down >= -1e-6
      ),
      mid
    )
    const plate = deep + c.r + 2
    let loop: P3[] | null = null
    for (let k = 0; k < 6 && !loop; k++) {
      const y = a.p[1] - c.bend - 1 - k * pitch
      for (const x of xs) {
        for (const z of zs) {
          const line: P3[] = [a.p, [a.p[0], y, a.p[2]], [x, y, z]]
          if (!free([...line, [x, plate, z]], c, i)) continue
          loop = [...line, [x, plate, z]]
          break
        }
        if (loop) break
        if (zs.length) continue
        // Nearer to its port than two bends: round, and back at a slope.
        for (const deg of [8, 14, 20, 26, 32]) {
          const t = (deg * Math.PI) / 180
          const leg = c.bend * (1 + Math.tan(Math.PI / 4 + t / 2)) + 0.1
          const at = a.p[2] + down * leg
          const y1 = plate + 12
          const line: P3[] = [
            a.p,
            [a.p[0], y, a.p[2]],
            [x, y, at],
            [x, y1, at - down * (y1 - y) * Math.tan(t)],
          ]
          if (!free(line, c, i)) continue
          loop = line
          break
        }
        if (loop) break
      }
    }
    if (!loop) return false
    const [x, from, z] = loop[loop.length - 1]

    // Behind it the ways on lie at three heights: those going one way, those
    // going the other, and all of them once they are in line with their
    // rear port. So any two cross clear of each other.
    const s = b.p[2] > z ? 1 : -1
    const step = 2.7 * pitch
    const rest = -s * Math.max(-s * z - step, -s * b.p[2] + round)
    const lane = -s * Math.max(-s * z, -s * rest + step)
    const side = b.p[0] > x ? 1 : -1
    const run = side > 0 ? lane - s * pitch : lane

    /** The end from its lane at `u` into the rear port. */
    const ends: { u: number; y: number }[] = []
    for (let k = 0; k < 6 && ends.length < 3; k++)
      for (const u of near(
        [0, -1, 1, -2, 2].map((q) => b.p[0] + q * pitch),
        b.p[0]
      )) {
        const y = b.p[1] + c.bend + 1 + k * pitch
        const line: P3[] = [
          [u, b.p[1] - 20, rest],
          [u, y, rest],
          [b.p[0], y, b.p[2]],
          b.p,
        ]
        if (free(line, c, i)) ends.push({ u, y })
        if (ends.length >= 3) break
      }
    const start = from + 6
    for (const { u, y: end } of ends) {
      const tail: P3[] = [[u, end, rest], [b.p[0], end, b.p[2]], b.p]
      const till = b.p[1] - 40
      const dx = Math.abs(u - x)
      // Crossing no other: one long line to its lane, side by side.
      if (!crosses(c)) {
        const line = [...loop, [x, start + 14, z], [u, till, rest], ...tail]
        if (place(c, i, line as P3[], false)) return true
      }
      const drop = Math.abs(rest - run) / Math.tan(Math.PI / 6)
      for (const skew of dx > 2.2 * c.bend ? [0] : [0.6, 1.2, 2.5, 5])
        for (let y = start + 50; y + skew * dx + drop < till; y += pitch / 2) {
          const line: P3[] = [...loop]
          if (run !== z) line.push([x, start + 8, z], [x, start + 44, run])
          line.push([x, y, run], [u, y + skew * dx, run])
          line.push([u, y + skew * dx + drop, rest], ...tail)
          if (place(c, i, line, false)) return true
        }
    }
    return false
  }
  /** Whether a cable through a brush has to cross another one behind it. */
  const crosses = (c: LayCable) =>
    cables.some(
      (o) =>
        o !== c &&
        o.via.through === c.via.through &&
        (o.a.p[0] - c.a.p[0]) * (o.b!.p[0] - c.b!.p[0]) < 0
    )

  /** Port to port in front of everything. */
  const pass = (c: LayCable, i: number): boolean => {
    if (!c.b) return false
    for (let k = 0; k < ROWS_OUT * 2; k++) {
      const y = tips - c.r - 2 - k * (2 * widest + GAP)
      if (y - c.r < front) return false
      const q = [c.a, c.b].map((e) =>
        plus(e.p, e.dir, (y - e.p[1]) / Math.min(-0.2, e.dir[1]))
      )
      if (place(c, i, [c.a.p, q[0], q[1], c.b.p], true)) return true
    }
    return false
  }

  // The runs in the order they come in, so the first in lies deepest and is
  // first out. The straight ones last: only they may stand between the tips.
  const order = cables
    .map((c, i) => {
      const up = c.via.up != null
      const m = managers.get(c.via.through ?? c.via.a ?? c.via.b ?? "")
      const v = up ? verticals.get(c.via.up!) : undefined
      const s = up
        ? v && v.x0 + v.x1 > 0
          ? 1
          : -1
        : Math.sign((c.b?.p[0] ?? 0) - c.a.p[0]) || 1
      const go = up ? Infinity : Math.abs((c.b?.p[0] ?? 0) - c.a.p[0])
      const lead = c.via.a || c.via.through ? c.a : (c.b ?? c.a)
      const group =
        c.bend < 0.8 * stiffest
          ? 0
          : up
            ? 1
            : go < 2 * c.bend && !c.via.through
              ? 3
              : 2
      return {
        c,
        i,
        m,
        s,
        group,
        // Behind a brush the one ahead turns off first.
        x: lead.p[0] * (c.via.through ? -s : s),
        side: m ? sideOf(lead, m) : 0,
      }
    })
    .sort(
      (p, q) =>
        p.group - q.group ||
        byText(p.m?.key ?? "", q.m?.key ?? "") ||
        p.side - q.side ||
        p.s - q.s ||
        p.x - q.x ||
        (p.c.numid ?? Infinity) - (q.c.numid ?? Infinity) ||
        byText(p.c.id, q.c.id)
    )
  /** The layer the first of a manager's runs from one side starts at: the
   * deepest, or the middle while cables come in from the other side too. */
  const startOf = (key: string | null, e: LayPort | null, c: LayCable) => {
    const m = key ? managers.get(key) : null
    if (!m || !e) return 0
    const side = sideOf(e, m)
    let other = false
    for (const o of cables) {
      if (!o.via.up) continue
      for (const [k, p] of [
        [o.via.a, o.a],
        [o.via.b, o.b],
      ] as const)
        if (k === key && p && sideOf(p, m) !== side) other = true
    }
    return other ? Math.floor((m.z1 - m.z0) / (2 * c.r + GAP) / 2) : 0
  }

  /** A line from a port to where it joins the other part, if it is clear. */
  const partOf = (
    c: LayCable,
    i: number,
    line: P3[],
    /** Only this piece of it can be in the way: the rest is known. */
    look: (p: P3) => boolean = () => true
  ): Part | null => {
    const pts = bent(line, c.bend)
    if (!pts) return null
    if (touches(pts.filter(look), c.r + 0.05, c)) return null
    const trace = grid.trace(pts)
    if (plugs.hits(trace, c.r, i)) return null
    // Between two ports a way that goes back on itself counts as a long one.
    let back = 0
    if (!c.via.up) {
      for (let k = 1; k < pts.length; k++)
        back += Math.abs(pts[k][0] - pts[k - 1][0])
      back -= Math.abs(pts[pts.length - 1][0] - pts[0][0])
    }
    const part: Part = {
      id: ++made,
      pts,
      trace,
      length: lengthOf(pts) + 4 * back,
      r: c.r,
      met: [],
    }
    laid.watch(part)
    return part
  }

  /** From port to port through a finger manager, the shortest first. */
  const patchWays = (c: LayCable, i: number, m: LayManager): Way[] => {
    const b = c.b!
    const go = Math.abs(b.p[0] - c.a.p[0])
    let ways: Way[] = []
    if (go < 3.2 * c.bend) {
      ways = wholes(c, i, m, true)
      if (!ways.some((w) => w.a[0].groups[0].at(0)))
        ways = wholes(c, i, m, false)
    }
    if (go < 2.2 * c.bend) return ways
    // Two parts that join halfway along the run.
    const s = Math.sign(b.p[0] - c.a.p[0])
    const mid = (c.a.p[0] + b.p[0]) / 2
    const pitch = 2 * c.r + GAP
    const heights = layers(m, c, 0, true).flatMap((z) =>
      pitch > 5 ? [z, z + pitch / 2] : z
    )
    const sides = [c.a, b].map((e, k) => ({
      e,
      side: sideOf(e, m),
      xs: slotsAt(m, sideOf(e, m), c, e).filter(
        (x) =>
          (!!chosen(c, e) || Math.abs(x - e.p[0]) < ONE_SLOT) &&
          (mid - x) * (k ? -s : s) > 1.05 * c.bend
      ),
    }))
    const falls = sides[0].side === sides[1].side ? [0] : FALLS
    for (const y of columns(m, c))
      for (const z of heights)
        for (const fall of falls) {
          const at: P3 = [mid, y, z]
          const fallTo = sides.map(({ side }) => (x: number) => {
            return z + (side * fall * Math.abs(mid - x)) / go
          })
          const [p, q] = sides.map(({ e, xs }, k): Chain[] => [
            { groups: [new Group(into(c, i, e, xs, fallTo[k], at))], about: 0 },
          ])
          const about =
            depthOf(c, y) +
            Math.abs(z - c.a.p[2]) +
            Math.abs(z - b.p[2]) +
            fall / 4
          ways.push({ a: p, b: q, about })
        }
    return ways.sort((p, q) => p.about - q.about)
  }

  /** Whether a duct is free of metal all along at a place's depth and height:
   * asked once. */
  const runs = (c: LayCable, [, y, z]: P3) => {
    const key = `${c.r}|${y}|${z}`
    let open = openRuns.get(key)
    if (open == null) {
      const m = channels.find((o) => z > o.z0 && z < o.z1)
      const ends = m && ([m.x0, m.x1].map((x) => [x, y, z]) as P3[])
      open = !ends || !touches(ends, c.r + 0.05)
      openRuns.set(key, open)
    }
    return open
  }
  const openRuns = new Map<string, boolean>()

  /** From a port through each opening to one place in a duct. */
  function* into(
    c: LayCable,
    i: number,
    e: LayPort,
    xs: readonly number[],
    turn: (x: number) => number,
    at: P3
  ): Generator<Part> {
    let n = 0
    for (const x of xs) {
      const lead = leads(c, e, [x, at[1], turn(x)], at).at(0)
      if (!lead || !runs(c, at)) continue
      // The way down has been looked at, and so has the duct: not the turn.
      const part = partOf(
        c,
        i,
        [...lead.line, at],
        (p) =>
          Math.abs(p[0] - x) < 1.5 * c.bend &&
          Math.abs(p[2] - at[2]) < 1.5 * c.bend
      )
      if (!part) continue
      yield part
      if (++n >= PER_PLACE) return
    }
  }

  /** The lines from a turn into the lane of a cable's last points: back there
   * at once with the height for it, hanging, in a soft sweep, or on a slant; or
   * up a lane
   * beside it first, and over. */
  const tailed = (
    c: LayCable,
    v: LayVertical,
    t: Turn
  ): { line: P3[]; stiff: number }[] => {
    const [x, y, z] = c.tail![0]
    const way = Math.sign(z - t.z) || 1
    const pitch = 2 * c.r + GAP
    const found: P3[][] = []
    // Any curve goes before a straight line, though that is shorter.
    const soft: { line: P3[]; stiff: number }[] = []
    const inner = x > 0 ? v.x0 : v.x1
    const lanes = [0, 1, -1, 3].map((k) => x + k * pitch)
    for (const k of [1, 4]) lanes.push(inner + Math.sign(x) * k * pitch)
    for (const lx of lanes) {
      const over = lx !== x
      if (lx - v.x0 < v.wall + c.r || v.x1 - lx < v.wall + c.r) continue
      const toLane = intoLane(c, v, t, lx, y, z)
      const on = toLane.slice(0, -1)
      if (!on.length) continue
      const from = on[on.length - 1]
      for (const [k, [out, up]] of DRAPES.entries()) {
        const hung = drape(from, [x, y, z - way], c.bend, out, up)
        if (hung)
          soft.push({
            line: [...t.line, ...on, ...hung, ...c.tail!],
            stiff: 0.04 * k,
          })
      }
      if (!over && (z - toLane[toLane.length - 1][2]) * way > c.bend)
        found.push([...t.line, ...toLane, ...c.tail!])
      const up: P3 = [from[0], from[1], from[2] + way * 1.1 * c.bend]
      const last: P3 = [x, y, z - way]
      const bow = sweep(up, last, c.bend)
      if (bow)
        soft.push({
          line: [...t.line, ...on, up, ...bow, last, ...c.tail!],
          stiff: 0.2,
        })
      for (const part of over ? [0, 0.1, 0.5, 0.8] : [0, 0.05, 0.1, 0.17]) {
        const rest = part * Math.abs(z - t.z)
        const rise = Math.abs(z - t.z) - rest
        const turn = Math.atan2(Math.hypot(y - from[1], x - from[0]), rise)
        const end = z - way * (rest + 1 + c.bend * Math.tan(turn / 2))
        found.push([...t.line, ...on, [x, y, end], ...c.tail!])
      }
    }
    return [...soft, ...found.map((line) => ({ line, stiff: 0.3 }))]
  }

  /** The ways from a port into a finger manager and along it, to just past
   * its end, by where they lie in it. */
  const fronts = (
    c: LayCable,
    i: number,
    e: LayPort,
    m: LayManager,
    s: number,
    half: boolean
  ): { turn: Turn; lead: Group[]; about: number }[] => {
    const side = sideOf(e, m)
    const cols = columns(m, c)
    const end = s * (m.x1 + 6)
    const xs = slotsAt(m, side, c, e, ASIDE_FEW, 6).filter(
      (x) => !!chosen(c, e) || (x - e.p[0]) * s > -ONE_SLOT
    )
    const zs = layers(m, c, 0, true)
    if (half) zs.push(...zs.map((z) => z + c.r + GAP / 2))
    return cols.flatMap((y, k) =>
      zs.map((z) => ({
        turn: {
          line: [[end, y, z]],
          y,
          z,
          k,
          rear: cols[cols.length - 1],
          inside: true,
        },
        lead: [new Group(into(c, i, e, xs, () => z, [end, y, z]))],
        about: depthOf(c, y) + Math.abs(z - e.p[2]),
      }))
    )
  }

  /** The way from the end of a duct into a lane, up to where the sides join.
   * The same for every cable of its size, so made once. */
  const rear = (
    c: LayCable,
    v: LayVertical,
    t: Turn,
    lx: number,
    ly: number,
    half: number,
    shared: boolean
  ): Group => {
    const key = [c.r, c.bend, v.key, t.y, t.z, t.k, t.rear, lx, ly, half].join()
    const had = shared ? rears.get(key) : undefined
    if (had !== undefined) return had
    const one = function* (): Generator<Part> {
      const on = intoLane(c, v, t, lx, ly, 2 * half - t.z)
      if ((half - on[on.length - 1][2]) * Math.sign(half - t.z) < 1) return
      const line = [...t.line, ...on, [lx, ly, half] as P3]
      const part = partOf(c, cables.indexOf(c), line)
      if (part) yield part
    }
    const group = new Group(one())
    if (shared) rears.set(key, group)
    return group
  }
  const rears = new Map<string, Group>()

  /** From port to port by way of a vertical one, past a finger manager. */
  const climbWays = (c: LayCable, i: number): Way[] => {
    const v = verticals.get(c.via.up!)
    if (!v) return []
    const s = v.x0 + v.x1 > 0 ? 1 : -1
    const pitch = 2 * c.r + GAP
    const need = v.wall + c.r + METAL_GAP
    const near = s > 0 ? v.x0 : -v.x1
    const count = Math.floor((v.x1 - v.x0 - 2 * need) / pitch + 1e-6) + 1
    /** An end's turns toward the vertical way, with what leads there. */
    const turnsOf = (e: LayPort, key: string | null) => {
      const m = (key && managers.get(key)) || null
      if (m && fingered(m)) return fronts(c, i, e, m, s, !c.b)
      const got = turns(c, i, e, m, s, 0)
      return [...got.inside, ...got.free]
        .slice(0, 6)
        .map((turn, k) => ({ turn, lead: [], about: 10 * k }))
    }
    const ways: Way[] = []
    if (!c.b) {
      // All ways out of one place are one group, the softest first: as ways of
      // their own they were thousands, and the search ran out of work.
      const outs = function* (turn: Turn): Generator<Part> {
        const all = tailed(c, v, turn).sort((p, q) => p.stiff - q.stiff)
        for (const { line, stiff } of all) {
          const part = partOf(c, i, line)
          if (!part) continue
          part.stiff = stiff
          yield part
        }
      }
      for (const { turn, lead, about } of turnsOf(c.a, c.via.a)) {
        const way = { groups: [...lead, new Group(outs(turn))], about }
        ways.push({ a: [way], b: null, about })
      }
      return ways.sort((p, q) => p.about - q.about)
    }
    const ends = [
      { e: c.a, key: c.via.a },
      { e: c.b, key: c.via.b },
    ].map(({ e, key }) => {
      const m = (key && managers.get(key)) || null
      return { m, list: turnsOf(e, key), z: m ? (m.z0 + m.z1) / 2 : e.p[2] }
    })
    // They join in the lane, halfway up.
    const half = (ends[0].z + ends[1].z) / 2
    const sides = ends.map(({ m, list, z }) => {
      const found = new Map<string, Chain[]>()
      const up = half > z
      for (const { turn: t, lead, about } of list) {
        // The ones further out turn later, past those that turn before them.
        const wish = m ? Math.floor((up ? m.z1 - t.z : t.z - m.z0) / pitch) : 0
        for (let k = 0; k < count; k++) {
          if (m && Math.abs(k - wish) > LANES_NEAR) continue
          for (const d of [0, 1, 2]) {
            const lx = s * (near + need + k * pitch)
            const ly = v.y0 + need + d * pitch
            if (ly > v.y1 - need) continue
            const group = rear(c, v, t, lx, ly, half, lead.length > 0)
            const chain: Chain = {
              groups: [...lead, group],
              about: about + 4 * Math.abs(k - wish),
            }
            const lane = `${k}|${d}`
            const at = found.get(lane)
            if (at) at.push(chain)
            else found.set(lane, [chain])
          }
        }
      }
      return found
    })
    for (const [key, a] of sides[0]) {
      const b = sides[1].get(key)
      if (!b) continue
      for (const side of [a, b]) side.sort((p, q) => p.about - q.about)
      const [k, d] = key.split("|").map(Number)
      const about = a[0].about + b[0].about + 2 * pitch * k + pitch * d
      ways.push({ a, b, about })
    }
    return ways.sort((p, q) => p.about - q.about)
  }

  /** Finds a place for each cable of a finger manager among all its ways.
   * One that finds none free takes that of as few others as it can, and
   * those look again: who had to move before is the dearer to move. */
  const settle = (list: readonly Laying[]) => {
    const end = work() + Math.min(MOST_WORK, WORK_EACH * list.length)
    const all = new Map<number, Way[]>()
    for (const { c, i } of list)
      all.set(
        i,
        c.via.up
          ? climbWays(c, i)
          : c.b
            ? patchWays(c, i, managers.get(c.via.a ?? c.via.b!)!)
            : []
      )
    const moved = new Map<number, number>()
    let weight = 1
    // Some chance in what it picks keeps it from going round in circles. The
    // same each time it is asked.
    let noise = 0
    let seed = 1
    const chance = () => {
      seed = (seed * 1103515245 + 12345) % 2147483648
      return seed / 2147483648
    }
    type Place = { pts: P3[]; name: string; seen: Seen | null }
    const now = new Map<number, Place>()
    const price = (met: ReadonlySet<number>) => {
      let sum = 0
      // Only these move.
      for (const o of met)
        sum += all.has(o) ? 1 + weight * (moved.get(o) ?? 0) : Infinity
      return sum
    }
    const cheapest = (i: number, after = 0) => {
      const c = cables[i]
      type Found = {
        cost: number
        wear: number
        met: Set<number>
        pts: P3[]
        name: string
      }
      // What was too dear once is so to the end: the best only gets better.
      const known = new Map<Group, Found | null>()
      const ofGroup = (group: Group, most: number): Found | null => {
        const had = known.get(group)
        if (had !== undefined) return had && had.cost < most ? had : null
        let best: Found | null = null
        let met = new Set<number>()
        let limit = most
        for (let k = 0, part = group.at(0); part; part = group.at(++k)) {
          const { pts, length, stiff = 0 } = part
          const own = Math.min(0.45, length / 2000) + stiff + noise * chance()
          if (own >= limit) continue
          laid.meets(part, i, met)
          const cost = price(met) + own
          if (cost >= limit) {
            met.clear()
            continue
          }
          limit = cost
          best = { cost: limit, wear: own, met, pts, name: `${part.id}` }
          if (!met.size) break
          met = new Set()
        }
        known.set(group, best)
        return best
      }
      const ofSide = (side: readonly Chain[], most: number): Found | null => {
        let best: Found | null = null
        for (const chain of side) {
          looked += 2
          const limit = best?.cost ?? most
          const sum: Found = {
            cost: 0,
            wear: 0,
            met: new Set(),
            pts: [],
            name: `${i}`,
          }
          for (const group of chain.groups) {
            const one = ofGroup(group, most)
            sum.cost += one?.cost ?? Infinity
            if (!one || sum.cost >= limit) break
            sum.wear += one.wear
            sum.name += `,${one.name}`
            for (const o of one.met) sum.met.add(o)
            sum.pts.push(...(sum.pts.length ? one.pts.slice(1) : one.pts))
          }
          if (sum.cost < limit) best = sum
        }
        return best
      }
      let best: {
        cost: number
        met: Set<number>
        pts: P3[]
        name: string
        seen: Seen | null
      } = { cost: Infinity, met: new Set(), pts: [], name: "", seen: null }
      let more = c.via.up ? Infinity : WAYS + WAYS_MORE * (moved.get(i) ?? 0)
      for (const { a, b } of all.get(i)!) {
        if (more <= 0) break
        const p = ofSide(a, best.cost)
        if (!p) continue
        const q = b && ofSide(b, best.cost)
        if ((b && !q) || p.cost + (q?.cost ?? 0) >= best.cost) continue
        more--
        const pts = q ? [...p.pts, ...[...q.pts].reverse().slice(1)] : p.pts
        const met = new Set([...p.met, ...(q?.met ?? [])])
        const seen = c.via.up ? null : seenFromFront(pts)
        if (seen)
          for (const [o, { seen: other }] of now)
            if (other && !met.has(o) && swaps(c, seen, cables[o], other))
              met.add(o)
        const cost = price(met) + p.wear + (q?.wear ?? 0)
        if (cost < best.cost)
          best = { cost, met, pts, name: `${p.name}|${q?.name}`, seen }
        // The next ones are longer, more or less.
        if (!met.size && !c.via.up) more = Math.min(more, after)
      }
      return best.pts.length ? best : null
    }
    const put = (i: number, l: Place) => {
      laid.put(l.pts, cables[i].r, i, l.name)
      now.set(i, l)
    }
    const lift = (i: number) => {
      laid.remove(i)
      now.delete(i)
    }

    let unplaced = Infinity
    let best = new Map(now)
    for (const [turn, dearer, luck] of TRIES_OVER) {
      weight = dearer
      noise = luck
      for (const i of [...now.keys()]) lift(i)
      laid.tidy()
      moved.clear()
      const queue = list.map((o) => o.i).filter((i) => all.get(i)!.length)
      let least = Infinity
      for (let left = MOVES; left > 0 && work() < end; left--) {
        if (queue.length < least) {
          least = queue.length
          left = MOVES
        }
        if (queue.length < unplaced) {
          unplaced = queue.length
          best = new Map(now)
        }
        if (!queue.length) break
        const i = queue.shift()!
        const got = cheapest(i)
        if (!got) continue
        for (const o of got.met) {
          lift(o)
          moved.set(o, (moved.get(o) ?? 0) + 1)
          // At once, or after the others: by turns, as either can go round in
          // circles.
          if (Math.floor((MOVES - left) / turn) % 2) queue.push(o)
          else queue.unshift(o)
        }
        put(i, got)
      }
      // With a third of them left over the duct is too full: no other order
      // changes that.
      if (!unplaced || unplaced * 3 > list.length || work() >= end) break
    }
    for (const i of [...now.keys()]) lift(i)
    for (const [i, l] of best) put(i, l)
    noise = 0
    // Once more round, each to the shortest way that is free now.
    for (const { i } of list) {
      const was = now.get(i)
      if (!was) continue
      lift(i)
      const got = work() < end + 5_000_000 && cheapest(i, LAST)
      put(i, got && !got.met.size ? got : was)
    }
    laid.tidy()
    return list.filter(({ c, i }) => {
      const l = now.get(i)
      if (l) out.set(c.id, { points: l.pts, outside: false, crowded: false })
      return !l
    })
  }

  /** The plain way in front of the fingers, for those without a place in the
   * duct. Where one that has a place bars a port's way out, that one comes in
   * front as well, and looks again, a few times at most. */
  const inFront = (left: Laying[], all: readonly Laying[]) => {
    const outer = ({ c, i }: Laying) =>
      c.via.up
        ? goUp(c, i, 0, 0, true)
        : passBy(c, i, true) || passBy(c, i, false) || pass(c, i)
    const moved = new Map<number, number>()
    const queue = [...left]
    const tooFull = left.length * 2 > all.length
    for (let o = queue.shift(); o; o = queue.shift()) {
      if (outer(o)) continue
      if (tooFull) {
        last.push(o)
        continue
      }
      const { c, i } = o
      const ways: Part[] = []
      crowded = true
      pastPlugs = false
      gather = (part) => ways.push(part) >= WHOLE
      outer(o)
      gather = null
      crowded = false
      pastPlugs = true
      const best = fewest(ways, i)
      const bars = all.filter((q) => best?.met.has(q.i))
      if (!best || bars.some((q) => (moved.get(q.i) ?? 0) >= AGAIN)) {
        last.push(o)
        continue
      }
      for (const q of bars) {
        laid.remove(q.i)
        out.delete(q.c.id)
        moved.set(q.i, (moved.get(q.i) ?? 0) + 1)
        queue.push(q)
      }
      laid.add(best.pts, c.r, i)
      out.set(c.id, { points: best.pts, outside: true, crowded: false })
    }
  }
  /** Of these ways the one that runs into the fewest others. */
  const fewest = (ways: readonly Part[], i: number) => {
    let best: { met: Set<number>; pts: P3[] } | null = null
    for (const part of ways) {
      const met = new Set<number>()
      laid.watch(part)
      laid.meets(part, i, met)
      if (!best || met.size < best.met.size) best = { met, pts: part.pts }
    }
    return best
  }

  const done = new Set<number>()
  const bundles = comb(
    order.filter(({ c }) => !inFingers(c)),
    managers,
    verticals,
    front,
    { cable: GAP, metal: METAL_GAP }
  )
  /** From a port onto its lane, the shortest first: out, then down and along
   * at once, at a slant that leaves both bends their room. */
  const joins = (c: LayCable, e: LayPort, corner: P3, next: P3): P3[][] => {
    const s = Math.sign(corner[0] - e.p[0]) || 1
    const found: { line: P3[]; cost: number }[] = []
    const most = Math.abs(corner[0] - e.p[0]) - c.bend
    const slot = chosen(c, e)
    // Where it crosses the chosen gap, as a part of the way aside.
    const cross = slot ? (slot.z - e.p[2]) / (corner[2] - e.p[2]) : 0
    for (let k = 0; k <= (slot ? most : Math.min(most, 6 * c.bend)); k += 4) {
      const x = e.p[0] + s * k * cross
      if (slot && (x < slot.x0 + c.r || x > slot.x1 - c.r)) continue
      for (let a = 0.6 * c.bend; a <= 2.6 * c.bend; a += 3) {
        const y = e.p[1] - a
        if (y - c.r < front) break
        const at: P3 = [e.p[0] + s * k, corner[1], corner[2]]
        const line: P3[] = [e.p, [e.p[0], y, e.p[2]], at]
        // Less than the corner has room for: no cable can lie like that.
        if (!corners([...line, corner, next], c.bend)) continue
        // Further out than its lane only as much as it must.
        const over = Math.max(0, Math.min(corner[1], e.p[1] - c.bend) - y)
        found.push({ line, cost: k + 0.7 * over })
      }
    }
    return found.sort((p, q) => p.cost - q.cost).map((o) => o.line)
  }
  /** Halfway the first (last) piece of a side: both ends need their room. */
  const half = (side: readonly P3[], end: 0 | 1): P3 => {
    const [p, q] = end
      ? [side[side.length - 1], side[side.length - 2]]
      : [side[0], side[1]]
    return side.length > 2 ? q : plus(p, sub(q, p), 0.5)
  }
  for (const list of bundles) {
    if (work() > MOST_WORK) break
    // How the one before it joined: the next goes the same way if it can.
    const like: [number, number][] = [
      [0, 0],
      [0, 0],
    ]
    for (const l of list) {
      const c = cables[l.i]
      /** The ends' ways onto the lanes of this side, the best first. */
      const ends = (side: readonly P3[]) => {
        const pick = (e: LayPort, n: 0 | 1): P3[] | null => {
          const corner = side[n ? side.length - 1 : 0]
          const next = half(side, n)
          const off = (q: P3[]) =>
            Math.abs(Math.abs(q[2][0] - e.p[0]) - like[n][0]) +
            Math.abs(q[1][1] - like[n][1])
          const clear: P3[][] = []
          const free: P3[][] = []
          for (const q of joins(c, e, corner, next).slice(0, JOINS)) {
            const pts = bent([...q, corner, next], c.bend)
            if (!pts || touches(pts, c.r)) continue
            clear.push(q)
            if (!hits(pts, c.r, l.i)) free.push(q)
            if (free.length >= 8) break
          }
          const from = free.length ? free : clear.slice(0, 8)
          return from.sort((p, q) => off(p) - off(q))[0] ?? null
        }
        return [pick(c.a, 0), pick(c.b!, 1)]
      }
      const ways: Part[] = []
      const look = (line: P3[]) => {
        gather = (part) => ways.push(part) > 0
        crowded = true
        place(c, l.i, line, false)
        crowded = false
        gather = null
        const part = ways.at(-1)
        return part != null && !laid.hits(part.trace, c.r, l.i)
      }
      const own = ends(l.side)
      let ok = false
      if (own[0] && own[1]) {
        for (const [n, q] of own.entries())
          like[n] = [Math.abs(q![2][0] - (n ? c.b! : c.a).p[0]), q![1][1]]
        ok = look([...own[0], ...l.side, ...[...own[1]].reverse()])
      }
      // A port right at the side has no room to go down to its lane first: its
      // cable goes straight across, in front of the others or outside them.
      for (const side of ok || (own[0] && own[1]) ? [] : l.others) {
        const level = (e: LayPort, n: 0 | 1): P3[][] => {
          const at = side[n ? side.length - 1 : 0]
          return [[e.p, [e.p[0], at[1], e.p[2]], [at[0], at[1], e.p[2]]]]
        }
        const lanes = ends(side)
        // Only the end that needs it goes across.
        if ((own[0] && !lanes[0]) || (own[1] && !lanes[1])) continue
        const a = lanes[0] ? [[...lanes[0], side[0]]] : level(c.a, 0)
        const b = lanes[1]
          ? [[...lanes[1], side[side.length - 1]]]
          : level(c.b!, 1)
        for (const p of a)
          for (const q of b)
            ok ||= look([...p, ...side.slice(1, -1), ...[...q].reverse()])
        if (ok) break
      }
      const best = ok ? ways.at(-1) : fewest(ways, l.i)
      if (!best) continue
      laid.add(best.pts, c.r, l.i)
      out.set(c.id, { points: best.pts, outside: false, crowded: !ok })
      done.add(l.i)
    }
  }

  const last: Laying[] = []
  // Cables that share a manager look for their places together.
  for (const list of together(order.filter(({ i }) => !done.has(i)))) {
    const fingers = list.filter(({ c }) => inFingers(c) && !c.via.through)
    if (fingers.length) inFront(settle(fingers), fingers)
    for (const o of list) {
      const { c, i } = o
      if (fingers.includes(o)) continue
      if (c.via.through) {
        // In front is no way to the other face.
        if (!pierce(c, i, managers.get(c.via.through)!)) last.push(o)
        continue
      }
      let ok = false
      if (c.via.up)
        ok = goUp(c, i, startOf(c.via.a, c.a, c), startOf(c.via.b, c.b, c))
      else if (c.b && c.via.a) {
        const m = managers.get(c.via.a)!
        // A calm line in front beats a winding one inside.
        ok =
          patch(c, i, m, true) ||
          passBy(c, i, true) ||
          patch(c, i, m, false) ||
          passBy(c, i, false)
      }
      // One for the vertical way stays in it, beside the others as it goes.
      if (!ok && (c.via.up || !pass(c, i))) last.push(o)
    }
  }
  // No place left at all: where it runs into the fewest others.
  crowded = true
  for (const { c, i } of last) {
    const ways: Part[] = []
    gather = (part) => ways.push(part) >= WHOLE
    if (c.via.up) goUp(c, i, 0, 0, inFingers(c))
    gather = null
    const best = fewest(ways, i)
    if (best) {
      laid.add(best.pts, c.r, i)
      out.set(c.id, {
        points: best.pts,
        outside: inFingers(c),
        crowded: best.met.size > 0,
      })
    } else if (c.via.through) pierce(c, i, managers.get(c.via.through)!)
    else pass(c, i)
  }
  if (spent) spent.work = work()
  return out
}
