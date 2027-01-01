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

export type P3 = [number, number, number]

/** An opening in a manager's top (`side` 1) or bottom (-1). */
export interface LaySlot {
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
    if (!last || Math.hypot(...sub(p, last)) > 1e-3) pts.push(p)
  }
  const out: Corner[] = []
  let used = 0
  for (let i = 1; i < pts.length; i++) {
    const d = sub(pts[i], pts[i - 1])
    const l = Math.hypot(...d)
    const u: P3 = [d[0] / l, d[1] / l, d[2] / l]
    let t = 0
    if (i < pts.length - 1) {
      const e = sub(pts[i + 1], pts[i])
      const m = Math.hypot(...e)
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

/** Places along a line, at most `step` apart. */
export function along(pts: readonly P3[], step: number): P3[] {
  const out: P3[] = pts.length ? [pts[0]] : []
  for (let i = 1; i < pts.length; i++) {
    const d = sub(pts[i], pts[i - 1])
    const n = Math.max(1, Math.ceil(Math.hypot(...d) / step))
    for (let k = 1; k <= n; k++) out.push(plus(pts[i - 1], d, k / n))
  }
  return out
}

/** What a manager reaches in height, and its walled slots by side. */
interface Walls {
  z0: number
  z1: number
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
  const { z0: low, z1: high, rows } = wallsOf(m)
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

/** The cables laid so far, to keep the next one off them. Each piece is kept
 * in every cell it can be met from, so asking looks in one. */
class Laid {
  private cells: number[][] = []
  private names = new Map<number, number>()
  private reach: number

  constructor(widest: number) {
    this.reach = 2 * widest + GAP
  }

  /** The number of a cell, its place in `cells`. */
  private cell(x: number, y: number, z: number): number {
    const name = (x + 1024) * 4194304 + (y + 1024) * 2048 + (z + 1024)
    let n = this.names.get(name)
    if (n == null) {
      n = this.cells.push([]) - 1
      this.names.set(name, n)
    }
    return n
  }

  /** The cells of a line's places, for who asks about it often. */
  cellsOf(pts: readonly P3[]): Int32Array {
    return Int32Array.from(pts, (p) =>
      this.cell(
        Math.floor(p[0] / CELL),
        Math.floor(p[1] / CELL),
        Math.floor(p[2] / CELL)
      )
    )
  }

  /** Lines taken away again, by number, and each owner's own line. */
  private gone: boolean[] = []
  private own = new Map<number, number>()
  private dead = 0

  /** Takes a cable away again; its plugs stay. */
  remove(owner: number) {
    const n = this.own.get(owner)
    if (n == null) return
    this.gone[n] = true
    if (++this.dead < 40) return
    // Cleared out now and then, so looking stays quick.
    this.dead = 0
    for (let k = 0; k < this.cells.length; k++) {
      const c = this.cells[k]
      const left: number[] = []
      for (let q = 0; q < c.length; q += 9)
        if (!this.gone[c[q + 8]])
          for (let j = q; j < q + 9; j++) left.push(c[j])
      this.cells[k] = left
    }
  }

  add(pts: readonly P3[], r: number, owner: number) {
    const line = this.gone.push(false) - 1
    this.own.set(owner, line)
    const cell = (v: number) => Math.floor(v / CELL)
    const far = this.reach
    for (let i = 1; i < pts.length; i++) {
      const [a, b] = [pts[i - 1], pts[i]]
      const d = sub(b, a)
      const steps = Math.max(1, Math.ceil(Math.hypot(...d) / CELL))
      for (let n = 0; n < steps; n++) {
        const p = plus(a, d, n / steps)
        const q = plus(a, d, (n + 1) / steps)
        const from = [0, 1, 2].map((k) => cell(Math.min(p[k], q[k]) - far))
        const to = [0, 1, 2].map((k) => cell(Math.max(p[k], q[k]) + far))
        for (let x = from[0]; x <= to[0]; x++)
          for (let y = from[1]; y <= to[1]; y++)
            for (let z = from[2]; z <= to[2]; z++) {
              const c = this.cells[this.cell(x, y, z)]
              // Once in each cell, however far it runs through it.
              const e = c.length - 9
              if (
                e >= 0 &&
                c[e + 8] === line &&
                c[e] === a[0] &&
                c[e + 1] === a[1] &&
                c[e + 2] === a[2]
              )
                continue
              c.push(a[0], a[1], a[2], d[0], d[1], d[2], r, owner, line)
            }
      }
    }
  }

  /** Whether a line meets a cable that is laid, or a plug (owners below 0).
   * With `met` it may meet cables, and those go in there until it is
   * `full`. */
  hits(
    pts: readonly P3[],
    r: number,
    owner: number,
    met?: Set<number>,
    full?: (met: ReadonlySet<number>) => boolean,
    cells: Int32Array = this.cellsOf(pts)
  ): boolean {
    for (let k = 0; k < pts.length; k++) {
      const c = this.cells[cells[k]]
      const p = pts[k]
      for (let q = 0; q < c.length; q += 9) {
        const o = c[q + 7]
        if (o === owner || o === ~owner || this.gone[c[q + 8]]) continue
        if (met?.has(o)) continue
        const n = r + c[q + 6] + GAP - 0.01
        const dx = p[0] - c[q]
        const dy = p[1] - c[q + 1]
        const dz = p[2] - c[q + 2]
        const ex = c[q + 3]
        const ey = c[q + 4]
        const ez = c[q + 5]
        const l = ex * ex + ey * ey + ez * ez
        const t = l
          ? Math.max(0, Math.min(1, (dx * ex + dy * ey + dz * ez) / l))
          : 0
        if (
          (dx - ex * t) ** 2 + (dy - ey * t) ** 2 + (dz - ez * t) ** 2 <
          n * n
        ) {
          if (!met || o < 0) return true
          met.add(o)
          if (full?.(met)) return true
        }
      }
    }
    return false
  }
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
    if (b && (a[0] > b[0] + 4 || a[1] > b[1] + 4)) return true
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
const FALLS = [0, 8]
/** Whole lines gathered for one cable. */
const WHOLE = 120
/** Pairs of openings tried for ports near each other, and ways at each depth
 * in the duct. */
const PAIRS = 20
const PER_DEPTH = 6
/** How many openings lead a cable to one place in a duct. */
const PER_PLACE = 8
/** Lanes tried beside the one its height in the duct asks for. */
const LANES_NEAR = 5
/** How many cables may move without one fewer being left over. */
const MOVES = 200
/** How long the ones that had to move go first, then last; each tried from
 * the start until one holds them all. */
const TURNS = [10, 25, 5]

/** A piece of a cable's way. */
interface Part {
  pts: P3[]
  at: P3[]
  cells: Int32Array
  length: number
}
/** Pieces that start and end alike: any one of them will do. */
type Group = readonly Part[]
/** One way for one side of a cable: a piece of each group after the other,
 * from its port on. */
type Chain = readonly Group[]
/** The ways a cable can take, by where its two sides join. A whole way from
 * port to port has one side. */
type Ways = Map<string, { a: readonly Chain[]; b: readonly Chain[] | null }>

/** A slot's pitch: no end goes further back than this. */
const ONE_SLOT = 28

/** How far to the sides a cable may go. */
type Span = [number, number]

/** Straight out of a port before a cable may drift to its slot. */
const DRIFT = 8

/** How many ways from a port to one place are tried, and slots beside it. */
const LEADS = 3
const SLOTS_NEAR = 11
/** How many places in a manager one end looks at. */
const INSIDE = 14
/** How many depths of a vertical way are tried. */
const DEPTHS = 13
/** Whole lines tried for one cable before it goes in front. */
const TRIES = 60
/** Rows in front of the managers, for what finds no place in them. */
const ROWS_OUT = 24

interface LayInput {
  managers: readonly LayManager[]
  verticals: readonly LayVertical[]
  cables: readonly LayCable[]
  /** Nothing goes further out than this (a closed door). */
  front?: number | null
}

/** A finger manager: openings between fingers, and a lid over their tips. */
const fingered = (m: LayManager) => m.slots.some((o) => o.wall > 0)

/** The cables in groups that share a manager or a vertical way. */
function together<T extends { c: LayCable }>(list: readonly T[]): T[][] {
  const groups: { keys: Set<string>; list: T[] }[] = []
  for (const o of list) {
    const { a, b, up, through } = o.c.via
    const keys = [a, b, up, through].filter((k) => k != null)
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
  pts.reduce((l, p, k) => l + (k ? Math.hypot(...sub(p, pts[k - 1])) : 0), 0)

/** Lays every cable. */
export function layManagers(input: LayInput): Map<string, LaidCable> {
  const managers = new Map(input.managers.map((m) => [m.key, m]))
  const verticals = new Map(input.verticals.map((v) => [v.key, v]))
  const front = input.front ?? -Infinity
  const out = new Map<string, LaidCable>()
  const { cables } = input
  const laid = new Laid(Math.max(0, ...cables.map((c) => c.r)))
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
      if (e) laid.add([plus(e.p, e.dir, ahead), plus(e.p, e.dir, -25)], c.r, ~i)
  })

  const levels = [
    ...new Set(
      input.managers.flatMap((m) =>
        m.slots.filter((s) => s.wall > 0).map((s) => s.z)
      )
    ),
  ]
  const posts = [
    ...new Set(input.managers.flatMap((m) => m.rings.map((g) => g.x))),
  ]
  /** Whether a line runs through metal, looked at closely by a wall. */
  const touches = (pts: readonly P3[], r: number): boolean => {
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
    const hit = (p: P3) =>
      near.some((m) => inManager(m, p, r)) ||
      input.verticals.some((v) => inVertical(v, p, r))
    const close = levels.filter((z) => z > low - r - 5 && z < high + r + 5)
    const beside = near.some((m) => m.rings.length) ? posts : []
    for (let i = 0; i < pts.length; i++) {
      if (hit(pts[i])) return true
      if (
        !i ||
        !(
          close.some((z) => Math.abs(pts[i][2] - z) < r + 5) ||
          beside.some((x) => Math.abs(pts[i][0] - x) < r + 9)
        )
      )
        continue
      const d = sub(pts[i], pts[i - 1])
      const n = Math.ceil(Math.hypot(...d) / 0.5)
      for (let k = 1; k < n; k++)
        if (hit(plus(pts[i - 1], d, k / n))) return true
    }
    return false
  }

  /** Set when all is full: then they lie in front, as well as it goes. */
  let crowded = false
  const hits = (pts: readonly P3[], r: number, owner: number) =>
    !crowded && laid.hits(pts, r, owner)

  /** Whether a cable would keep the lid of its own finger managers open: in
   * their height no part of it is ahead of the finger tips. */
  const pastLid = (c: LayCable, pts: readonly P3[]) =>
    [c.via.a, c.via.b].some((key) => {
      const m = key ? managers.get(key) : null
      if (!m || !fingered(m)) return false
      const zs = m.slots.map((o) => o.z)
      const [low, high] = [Math.min(...zs), Math.max(...zs)]
      const tip = Math.min(...m.slots.map((o) => o.y0)) + c.r - 0.01
      // A place apart, as it may come in between two of them.
      return pts.some(
        (p) =>
          p[1] < tip &&
          p[2] > low - CHECK &&
          p[2] < high + CHECK &&
          p[0] > m.x0 - CHECK &&
          p[0] < m.x1 + CHECK
      )
    })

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

  /** Where a cable from `e` may go through a manager's side: the slot
   * nearest its port first. */
  const slotsAt = (
    m: LayManager,
    side: 1 | -1,
    c: LayCable,
    e: LayPort,
    most = SLOTS_NEAR
  ) => {
    const n = c.r + METAL_GAP
    const xs: number[] = []
    for (const s of m.slots) {
      if (s.side !== side || s.x1 - s.x0 < 2 * n) continue
      if (s.wall > 0) {
        const mid = (s.x0 + s.x1) / 2
        const aside = Math.max(0, mid - s.x0 - n - 0.1)
        for (const k of [-1, -0.5, 0, 0.5, 1]) xs.push(mid + k * aside)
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
      const [, , z] = line[line.length - 1]
      const pts = bent([...line, [x, y, z - side * (ts + 1)]], c.bend)
      if (!pts) return false
      const at = along(pts, CHECK)
      if (touches(at, c.r + 0.1) || pastLid(c, at)) return false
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
            const l = Math.hypot(...d)
            const ts = c.bend * halfTan(g / l)
            if (ts > l) continue
            if (keep([...start, [x, y, q[2] - side * g]], ts)) break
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
        const l = Math.hypot(...d)
        const tq = c.bend * halfTan(dot(d, e.dir) / l)
        if (tq > a || tq + c.bend * halfTan((s * d[0]) / l) > l) continue
        const pts = bent([e.p, q, at, [at[0] + s * c.bend, y, z]], c.bend)
        if (!pts || touches(along(pts, CHECK), c.r + 0.1)) continue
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
    const l = Math.hypot(...d)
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
  const findMerged = (c: LayCable, e: LayPort, at: P3, on: P3): Lead[] => {
    for (let a = c.bend * 0.6; a <= c.bend * 2 + 40; a += 2) {
      const o = plus(e.p, e.dir, a)
      const aside = Math.abs(at[0] - o[0])
      if (aside > a * 0.7) continue
      const start: P3[] =
        aside > 0.3
          ? [e.p, plus(e.p, e.dir, DRIFT), [at[0], o[1], o[2]]]
          : [e.p, o]
      const q = start[start.length - 1]
      const d = sub(at, q)
      const l = Math.hypot(...d)
      const f = sub(q, start[start.length - 2])
      const tq = c.bend * halfTan(dot(d, f) / l / Math.hypot(...f))
      if (tq > a || tq + c.bend * halfTan(dot(d, on) / l) > l) continue
      const pts = bent([...start, at, plus(at, on, c.bend + 1)], c.bend)
      const run = pts && along(pts, CHECK)
      if (run && !touches(run, c.r + 0.1) && !pastLid(c, run))
        return [{ line: [...start, at] }]
    }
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
    const at = along(pts, CHECK)
    if (touches(at, c.r) || hits(at, c.r, i)) return false
    if (!outside && pastLid(c, at)) return false
    if (gather) {
      const cells = laid.cellsOf(at)
      return gather({ pts, at, cells, length: lengthOf(pts) })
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
      if (!pts || touches(along(pts, CHECK), c.r + 0.05)) continue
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
   * near each other to join halfway. */
  const wholes = (
    c: LayCable,
    i: number,
    m: LayManager,
    tidy: boolean
  ): Part[] => {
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
      x >= from && x <= to && (!tidy || Math.abs(x - e.p[0]) < 0.7 * ONE_SLOT)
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
    const cols = columns(m, c)
    const found: Part[] = []
    for (const { x, y } of pairs) {
      const tries: [number, number][] =
        Math.abs(x - y) >= 2 * c.bend
          ? zs.map((z) => [z, z])
          : sa === sb
            ? []
            : [30, 24, 18, 12, 6, 0].map((h) => [mid + sa * h, mid + sb * h])
      for (const col of cols) {
        // Some at each depth.
        let n = 0
        for (const [za, zb] of tries) {
          if (n >= PER_DEPTH) break
          const ta: P3 = [x, col, za]
          const tb: P3 = [y, col, zb]
          const lb = leads(c, b, tb, ta)
          for (const p of leads(c, c.a, ta, tb).slice(0, 2))
            for (const q of lb.slice(0, 2)) {
              const line = [...p.line, ...[...q.line].reverse()]
              const part = partOf(c, i, line)
              if (!part || part.pts.some((o) => o[0] < from || o[0] > to))
                continue
              found.push(part)
              n++
            }
        }
      }
    }
    return found
  }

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
    rank: number
  ): { inside: Turn[]; free: Turn[] } => {
    const inside: Turn[] = []
    const free: Turn[] = []
    /** The first of these leads with a free run on to the end. */
    const clear = (list: readonly Lead[], y: number, z: number, end: number) =>
      list.find((l) => {
        const pts = bent([...l.line, [end, y, z]], c.bend)
        if (!pts) return false
        return !hits(along(pts, CHECK), c.r, i)
      })
    if (m) {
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
  const goUp = (c: LayCable, i: number, rank: number, rankB: number) => {
    const v = verticals.get(c.via.up!)
    if (!v) return false
    const s = v.x0 + v.x1 > 0 ? 1 : -1
    const ma = (c.via.a && managers.get(c.via.a)) || null
    const mb = (c.via.b && managers.get(c.via.b)) || null
    const pitch = 2 * c.r + GAP
    const need = v.wall + c.r + METAL_GAP
    const [near, wide] = [s > 0 ? v.x0 : -v.x1, v.x1 - v.x0]
    const ta = turns(c, i, c.a, ma, s, rank)
    const tb = c.b ? turns(c, i, c.b, mb, s, rankB) : null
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
        const at = pts && along(pts, CHECK)
        ok =
          at != null &&
          !hits(at, c.r, i) &&
          !pastLid(c, at) &&
          !touches(at, c.r + 0.05)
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
          : [...depths.slice(dk), ...depths.slice(0, dk)].slice(0, DEPTHS)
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
    const inB = tb ? (mb ? tb.inside : tb.free) : null
    const best = pairs(ma ? ta.inside : ta.free, inB)
    for (const [a, b] of best) if (go(a, b)) return true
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
    const at = along(pts, CHECK)
    return !hits(at, c.r, i) && !touches(at, c.r + 0.05)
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
  const partOf = (c: LayCable, i: number, line: P3[]): Part | null => {
    const pts = bent(line, c.bend)
    if (!pts) return null
    const at = along(pts, CHECK)
    if (touches(at, c.r + 0.05) || pastLid(c, at) || hits(at, c.r, i))
      return null
    return { pts, at, cells: laid.cellsOf(at), length: lengthOf(pts) }
  }

  /** From port to port through a finger manager. */
  const patchWays = (c: LayCable, i: number, m: LayManager, ways: Ways) => {
    const b = c.b!
    const go = Math.abs(b.p[0] - c.a.p[0])
    if (go < 3.2 * c.bend)
      for (const tidy of [true, false]) {
        const a = wholes(c, i, m, tidy)
        a.forEach((part, k) =>
          ways.set(`${tidy}|${k}`, { a: [[[part]]], b: null })
        )
        if (a.length) break
      }
    if (go < 2.2 * c.bend) return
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
          Math.abs(x - e.p[0]) < ONE_SLOT &&
          (mid - x) * (k ? -s : s) > 1.05 * c.bend
      ),
    }))
    const falls = sides[0].side === sides[1].side ? [0] : FALLS
    for (const y of columns(m, c))
      for (const z of heights)
        for (const fall of falls) {
          const at: P3 = [mid, y, z]
          const parts = sides.map(({ e, side, xs }) => {
            const group: Part[] = []
            for (const x of xs) {
              const turn = z + (side * fall * Math.abs(mid - x)) / go
              const lead = leads(c, e, [x, y, turn], at).at(0)
              const part = lead && partOf(c, i, [...lead.line, at])
              if (part && group.push(part) >= PER_PLACE) break
            }
            return group
          })
          if (parts[0].length && parts[1].length)
            ways.set(`${y}|${z}|${fall}`, { a: [[parts[0]]], b: [[parts[1]]] })
        }
  }

  /** The lines from a turn into the lane of a cable's last points: back there
   * at once with the height for it, or on a slant all the way; or up a lane
   * beside it first, and over. */
  const tailed = (c: LayCable, v: LayVertical, t: Turn): P3[][] => {
    const [x, y, z] = c.tail![0]
    const way = Math.sign(z - t.z) || 1
    const pitch = 2 * c.r + GAP
    const found: P3[][] = []
    const inner = x > 0 ? v.x0 : v.x1
    const lanes = [0, 1, -1, 3].map((k) => x + k * pitch)
    for (const k of [1, 4]) lanes.push(inner + Math.sign(x) * k * pitch)
    for (const lx of lanes) {
      const over = lx !== x
      if (lx - v.x0 < v.wall + c.r || v.x1 - lx < v.wall + c.r) continue
      const into = intoLane(c, v, t, lx, y, z)
      const on = into.slice(0, -1)
      if (!on.length) continue
      if (!over && (z - into[into.length - 1][2]) * way > c.bend)
        found.push([...t.line, ...into, ...c.tail!])
      const from = on[on.length - 1]
      for (const part of over ? [0, 0.1, 0.5, 0.8] : [0, 0.05, 0.1, 0.17]) {
        const short = part * Math.abs(z - t.z)
        const rise = Math.abs(z - t.z) - short
        const turn = Math.atan2(Math.hypot(y - from[1], x - from[0]), rise)
        const end = z - way * (short + 1 + c.bend * Math.tan(turn / 2))
        found.push([...t.line, ...on, [x, y, end], ...c.tail!])
      }
    }
    return found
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
  ): { turn: Turn; group: Group }[] => {
    const side = sideOf(e, m)
    const cols = columns(m, c)
    const end = s * (m.x1 + 6)
    const xs = slotsAt(m, side, c, e, 12).filter(
      (x) => (x - e.p[0]) * s > -ONE_SLOT
    )
    const zs = layers(m, c, 0, true)
    if (half) zs.push(...zs.map((z) => z + c.r + GAP / 2))
    return cols.flatMap((y, k) =>
      zs.flatMap((z) => {
        const group: Part[] = []
        for (const x of xs) {
          const lead = leads(c, e, [x, y, z], [end, y, z]).at(0)
          const part = lead && partOf(c, i, [...lead.line, [end, y, z]])
          if (part && group.push(part) >= PER_PLACE) break
        }
        const turn: Turn = {
          line: [[end, y, z]],
          y,
          z,
          k,
          rear: cols[cols.length - 1],
          inside: true,
        }
        return group.length ? { turn, group } : []
      })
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
  ): Part | null => {
    const key = [c.r, c.bend, v.key, t.y, t.z, t.k, t.rear, lx, ly, half].join()
    const had = shared ? rears.get(key) : undefined
    if (had !== undefined) return had
    const on = intoLane(c, v, t, lx, ly, 2 * half - t.z)
    const short = (half - on[on.length - 1][2]) * Math.sign(half - t.z) < 1
    const part = short
      ? null
      : partOf(c, cables.indexOf(c), [...t.line, ...on, [lx, ly, half]])
    if (shared) rears.set(key, part)
    return part
  }
  const rears = new Map<string, Part | null>()

  /** From port to port by way of a vertical one, past a finger manager. */
  const climbWays = (c: LayCable, i: number, ways: Ways) => {
    const v = verticals.get(c.via.up!)
    if (!v) return
    const s = v.x0 + v.x1 > 0 ? 1 : -1
    const pitch = 2 * c.r + GAP
    const need = v.wall + c.r + METAL_GAP
    const near = s > 0 ? v.x0 : -v.x1
    const count = Math.floor((v.x1 - v.x0 - 2 * need) / pitch + 1e-6) + 1
    /** An end's turns toward the vertical way, with what leads there. */
    const turnsOf = (e: LayPort, key: string | null) => {
      const m = (key && managers.get(key)) || null
      if (m && fingered(m))
        return fronts(c, i, e, m, s, !c.b).map(({ turn, group }) => ({
          turn,
          lead: [group],
        }))
      const got = turns(c, i, e, m, s, 0)
      return [...got.inside, ...got.free]
        .slice(0, 6)
        .map((turn) => ({ turn, lead: [] }))
    }
    if (!c.b) {
      let n = 0
      for (const { turn, lead } of turnsOf(c.a, c.via.a))
        for (const line of tailed(c, v, turn)) {
          const part = partOf(c, i, line)
          if (part) ways.set(`${n++}`, { a: [[...lead, [part]]], b: null })
        }
      return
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
      for (const { turn: t, lead } of list) {
        // The ones further out turn later, past those that turn before them.
        const wish = m ? Math.floor((up ? m.z1 - t.z : t.z - m.z0) / pitch) : 0
        for (let k = 0; k < count; k++) {
          if (m && Math.abs(k - wish) > LANES_NEAR) continue
          for (const d of [0, 1, 2]) {
            const lx = s * (near + need + k * pitch)
            const ly = v.y0 + need + d * pitch
            if (ly > v.y1 - need) continue
            const part = rear(c, v, t, lx, ly, half, lead.length > 0)
            if (!part) continue
            const lane = `${k}|${d}`
            const at = found.get(lane)
            if (at) at.push([...lead, [part]])
            else found.set(lane, [[...lead, [part]]])
          }
        }
      }
      return found
    })
    for (const [key, a] of sides[0]) {
      const b = sides[1].get(key)
      if (b) ways.set(key, { a, b })
    }
  }

  /** Finds a place for each cable of a finger manager among all its ways.
   * One that finds none free takes that of as few others as it can, and
   * those look again: who had to move before is the dearer to move. */
  const settle = (list: readonly { c: LayCable; i: number }[]) => {
    const all = new Map<number, Ways>()
    for (const { c, i } of list) {
      const ways: Ways = new Map()
      if (c.via.up) climbWays(c, i, ways)
      else if (c.b) patchWays(c, i, managers.get(c.via.a ?? c.via.b!)!, ways)
      all.set(i, ways)
    }
    const moved = new Map<number, number>()
    const now = new Map<number, { pts: P3[]; seen: Seen | null }>()
    const price = (met: ReadonlySet<number>) => {
      let sum = 0
      for (const o of met) sum += 1 + (moved.get(o) ?? 0)
      return sum
    }
    const cheapest = (i: number) => {
      const c = cables[i]
      type Found = { cost: number; met: Set<number>; pts: P3[] }
      // What was too dear once is so to the end: the best only gets better.
      const known = new Map<Group, Found | null>()
      const ofGroup = (group: Group, most: number): Found | null => {
        const had = known.get(group)
        if (had !== undefined) return had && had.cost < most ? had : null
        let best: Found | null = null
        for (const { at, pts, cells, length } of group) {
          const own = length / 1000
          const limit = best?.cost ?? most
          if (own >= limit) continue
          const met = new Set<number>()
          const full = (so: ReadonlySet<number>) => price(so) + own >= limit
          if (laid.hits(at, c.r, i, met, full, cells)) continue
          best = { cost: price(met) + own, met, pts }
        }
        known.set(group, best)
        return best
      }
      const ofSide = (side: readonly Chain[], most: number): Found | null => {
        let best: Found | null = null
        for (const chain of side) {
          const limit = best?.cost ?? most
          const sum: Found = { cost: 0, met: new Set(), pts: [] }
          for (const group of chain) {
            const one = ofGroup(group, most)
            sum.cost += one?.cost ?? Infinity
            if (!one || sum.cost >= limit) break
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
        seen: Seen | null
      } = { cost: Infinity, met: new Set(), pts: [], seen: null }
      for (const { a, b } of all.get(i)!.values()) {
        const p = ofSide(a, best.cost)
        if (!p) continue
        const q = b && ofSide(b, best.cost)
        if ((b && !q) || p.cost + (q?.cost ?? 0) >= best.cost) continue
        const pts = q ? [...p.pts, ...[...q.pts].reverse().slice(1)] : p.pts
        const met = new Set([...p.met, ...(q?.met ?? [])])
        const seen = c.via.up ? null : seenFromFront(pts)
        if (seen)
          for (const [o, { seen: other }] of now)
            if (other && !met.has(o) && swaps(c, seen, cables[o], other))
              met.add(o)
        const cost = price(met) + lengthOf(pts) / 1000
        if (cost < best.cost) best = { cost, met, pts, seen }
      }
      return best.pts.length ? best : null
    }
    const put = (i: number, l: { pts: P3[]; seen: Seen | null }) => {
      laid.add(l.pts, cables[i].r, i)
      now.set(i, l)
    }
    const lift = (i: number) => {
      laid.remove(i)
      now.delete(i)
    }

    let fewest = Infinity
    let best = new Map(now)
    for (const turn of TURNS) {
      for (const i of [...now.keys()]) lift(i)
      moved.clear()
      const queue = list.map((o) => o.i).filter((i) => all.get(i)!.size)
      let least = Infinity
      for (let left = MOVES; left > 0; left--) {
        if (queue.length < least) {
          least = queue.length
          left = MOVES
        }
        if (queue.length < fewest) {
          fewest = queue.length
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
      if (!fewest) break
    }
    for (const i of [...now.keys()]) lift(i)
    for (const [i, l] of best) put(i, l)
    // Once more round, each to the shortest way that is free now.
    for (const { i } of list) {
      const was = now.get(i)
      if (!was) continue
      lift(i)
      const got = cheapest(i)
      put(i, got && !got.met.size ? got : was)
    }
    for (const { c, i } of list) {
      let l = now.get(i)
      const full = !l
      // No place left at all: where it runs into the fewest others. The
      // fingers still keep their lid.
      if (!l) {
        moved.clear()
        l = cheapest(i) ?? undefined
        if (!l) {
          // Its plug ends too far out to get behind the lid at all.
          pass(c, i)
          continue
        }
        put(i, l)
      }
      out.set(c.id, { points: l.pts, outside: false, crowded: full })
    }
  }

  const last: { c: LayCable; i: number }[] = []
  // Cables that share a manager look for their places together.
  for (const list of together(order)) {
    const fingers = list.filter(({ c }) => inFingers(c) && !c.via.through)
    if (fingers.length) settle(fingers)
    for (const o of list) {
      const { c, i } = o
      if (fingers.includes(o)) continue
      if (c.via.through) {
        // In front is no way to the other face.
        if (!pierce(c, i, managers.get(c.via.through)!)) last.push(o)
        continue
      }
      let done = false
      if (c.via.up)
        done = goUp(c, i, startOf(c.via.a, c.a, c), startOf(c.via.b, c.b, c))
      else if (c.b && c.via.a) {
        const m = managers.get(c.via.a)!
        // A calm line in front beats a winding one inside.
        done =
          patch(c, i, m, true) ||
          passBy(c, i, true) ||
          patch(c, i, m, false) ||
          passBy(c, i, false)
      }
      // One for the vertical way stays in it, beside the others as it goes.
      if (!done && (c.via.up || !pass(c, i))) last.push(o)
    }
  }
  // No place left at all: where it runs into the fewest others.
  crowded = true
  for (const { c, i } of last) {
    const ways: Part[] = []
    gather = (part) => ways.push(part) >= WHOLE
    if (c.via.up) goUp(c, i, 0, 0)
    gather = null
    let best = { met: Infinity, pts: [] as P3[] }
    for (const { pts, at, cells } of ways) {
      const met = new Set<number>()
      laid.hits(at, c.r, i, met, (list) => list.size >= best.met, cells)
      if (met.size < best.met) best = { met: met.size, pts }
    }
    if (best.pts.length) {
      laid.add(best.pts, c.r, i)
      out.set(c.id, { points: best.pts, outside: false, crowded })
    } else if (c.via.through) pierce(c, i, managers.get(c.via.through)!)
    else pass(c, i)
  }
  return out
}
