import type { Pt } from "@/components/floorplan/cable-route"

/**
 * The way of a bundle between a cable tray and what stands under (over) it:
 * over the tray's side in one row, gathered into a round bundle, over to
 * right above the opening, and straight down into it. No drawing code.
 *
 * Every cable follows one middle line at an offset of its own, which turns
 * with the line, so two cables of a bundle are never nearer to each other
 * than their offsets are, in a bend either.
 */

export type V3 = [number, number, number]

/** A cable's offset in its bundle (m): along the tray, and away from it. */
export type Offset = [number, number]

/** The most cables in one bundle: more go down in another. */
export const BUNDLE_CABLES = 61

/** Columns for a round bundle of `stacks` stacks, each `rows` cables high:
 * how many stacks each holds. */
export function roundColumns(stacks: number, rows: number): number[] {
  for (let r = 0.5; ; r += 0.25) {
    const cols: number[] = []
    const half = Math.floor(r)
    for (let k = -half; k <= half; k++)
      cols.push(Math.max(1, Math.round((2 * Math.sqrt(r * r - k * k)) / rows)))
    let over = cols.reduce((a, b) => a + b, 0) - stacks
    if (over < 0) continue
    // Too many places: the outer columns give theirs up, both sides alike.
    for (let i = 0; over > 0; i++, over--) {
      const k = i % 2 ? cols.length - 1 : 0
      cols[k]--
      if (!cols[k]) cols.splice(k, 1)
    }
    return cols
  }
}

/** Columns all `high` stacks high but the last: a flat bundle. */
export function flatColumns(stacks: number, high: number): number[] {
  const n = Math.max(1, high)
  return Array.from({ length: Math.ceil(stacks / n) }, (_, i) =>
    Math.min(n, stacks - i * n)
  )
}

/** Where each cable lies in its bundle, in the order they lie over the
 * tray's side (`rows` deep): column by column along the tray, the first of
 * a column nearest the tray. The first number counts from the bundle's
 * middle, the second from its near side. */
export function bundleOffsets(
  count: number,
  rows: number,
  pitch: number,
  columns: readonly number[]
): Offset[] {
  const xs: number[] = []
  columns.forEach((h, k) => {
    // Two columns whose cables lie in each other's gaps stand closer.
    const gaps = k > 0 && ((h - columns[k - 1]) * rows) % 2 !== 0
    xs.push(k ? xs[k - 1] + (gaps ? Math.sqrt(0.75) : 1) : 0)
  })
  const mid = (xs.at(-1) ?? 0) / 2
  const most = Math.max(...columns)
  const out: Offset[] = []
  columns.forEach((h, k) => {
    for (let i = 0; i < h * rows && out.length < count; i++)
      out.push([(xs[k] - mid) * pitch, (((most - h) * rows) / 2 + i) * pitch])
  })
  return out
}

// ── the middle line ──────────────────────────────────────────────────────

interface Station {
  p: V3
  /** Level: the way it goes aside. */
  e: Pt
  /** Where an offset that way points now: along `e`, and up. */
  out: [number, number]
  /** How far from the start (m). */
  t: number
}

export interface Drop {
  /** Where the line starts: over the tray's side and going out, or in the
   * tray and going up. */
  from: V3
  /** Level: away from the tray over the side it leaves by. */
  over: Pt
  /** The radius of the bend over the side; null goes straight up. */
  rim: number | null
  /** Below (going up: above) this height it is clear of the tray. */
  clear: number
  /** Where the line ends, going straight down (up). */
  to: V3
  /** The top of what it may lie on, where there is something. */
  roof?: number
  /** The smallest radius a cable may bend in. */
  bend: number
  pitch: number
}

/** The furthest aside for each metre of height that is still a soft bend on
 * the way down. Further, and it goes along the roof. */
export const ASIDE = 0.35

const ARC_STEP = Math.PI / 20
const STEP_M = 0.02

class Line {
  out: Station[] = []
  t = 0
  /** Where it first bends aside. */
  aside: number | null = null
  constructor(
    public p: V3,
    public e: Pt,
    /** Heading: 0 level along `e`, up counted positive. */
    public a: number,
    /** -1 goes down, 1 up. */
    public way: 1 | -1
  ) {
    this.put()
  }
  put() {
    const [c, s] = [Math.cos(this.a), Math.sin(this.a)]
    this.out.push({
      p: this.p,
      e: this.e,
      out: this.way < 0 ? [-s, c] : [s, -c],
      t: this.t,
    })
  }
  /** Straight on; `aside` adds a little sideways or, without `to`, up. */
  go(d: number, aside: (f: number) => number = () => 0, to?: Pt) {
    if (d < 1e-5) return
    const n = Math.max(to || aside(0.5) ? 10 : 1, Math.ceil(d / STEP_M))
    const from = this.p
    const [c, s] = [Math.cos(this.a) * d, Math.sin(this.a) * d]
    for (let k = 1; k <= n; k++) {
      const f = k / n
      const w = aside(f)
      this.p = [
        from[0] + this.e[0] * c * f + (to ? to[0] * w : 0),
        from[1] + s * f + (to ? 0 : w),
        from[2] + this.e[1] * c * f + (to ? to[1] * w : 0),
      ]
      this.t += d / n
      this.put()
    }
  }
  /** On to heading `to` in an arc of radius `r`. */
  turn(to: number, r: number) {
    const turn = to - this.a
    if (Math.abs(turn) < 1e-6) return
    const n = Math.max(2, Math.ceil(Math.abs(turn) / ARC_STEP))
    const [p, a, sign] = [this.p, this.a, Math.sign(turn)]
    for (let k = 1; k <= n; k++) {
      this.a = a + (turn * k) / n
      const x = r * sign * (Math.sin(this.a) - Math.sin(a))
      const y = r * sign * (Math.cos(a) - Math.cos(this.a))
      this.p = [p[0] + this.e[0] * x, p[1] + y, p[2] + this.e[1] * x]
      this.t += (Math.abs(turn) * r) / n
      this.put()
    }
  }
  /** Straight down (up), bowing a little where it hangs free for long. */
  hang(high: number, to: Pt) {
    const w = high > 0.5 ? Math.min(0.02, high * 0.012) : 0
    this.go(high, (f) => w * Math.sin(Math.PI * f) ** 2, to)
  }
}

/** The bundle's middle line. `reach`: how far its cables lie from it, back
 * and on, along a way aside. */
function middle(d: Drop, reach: (e: Pt) => [number, number]): Line {
  const way = d.to[1] < d.from[1] ? -1 : 1
  const vertical = (way * Math.PI) / 2
  const line = new Line(d.from, d.over, d.rim === null ? vertical : 0, way)
  if (d.rim !== null) line.turn(vertical, d.rim)
  const side: Pt = [d.to[0] - line.p[0], d.to[2] - line.p[2]]
  const far = Math.hypot(...side)
  const e: Pt = far > 1e-4 ? [side[0] / far, side[1] / far] : d.over
  // Back under the tray only below it; going up, over its sides first.
  if (way > 0 || e[0] * d.over[0] + e[1] * d.over[1] < -0.05)
    line.go(
      Math.min(
        Math.max(0, (d.clear - line.p[1]) * way),
        Math.max(0, (d.to[1] - line.p[1]) * way) / 2
      )
    )
  line.e = e
  const high = Math.max((d.to[1] - line.p[1]) * way, 0.01)
  const [back, on] = reach(e)
  // Wider than it must be where there is room: the cables still gather.
  const free = (Math.min(far, high) * 0.8 - on + back) / 2
  const base = Math.max(d.bend * 1.1, Math.min(d.bend * 2, free))
  const r1 = base + on
  const r2 = base - back
  if (far <= 1e-4) line.hang(high, d.over)
  else if (
    d.roof !== undefined &&
    way < 0 &&
    far > ASIDE * high &&
    Math.min(far, high) > r1 + r2
  ) {
    // Down to just over the roof, along it, and over the edge in.
    line.hang(high - r1 - r2, d.over)
    line.aside = line.t
    line.turn(0, r1)
    const flat = far - r1 - r2
    const air = line.p[1] + back - d.pitch / 2 - d.roof
    // No deeper than still is a soft bend over that length.
    const soft = Math.min(flat * 0.08, flat ** 2 / (40 * d.bend))
    const sag = Math.max(0, Math.min(air, soft))
    line.go(flat, (f) => -sag * Math.sin(Math.PI * f) ** 2)
    line.turn(vertical, r2)
  } else {
    // Over in two soft bends, then straight on.
    line.aside = line.t
    const r = Math.max(r1, r2)
    const tall = Math.min(
      high,
      Math.max(2.2 * far, Math.sqrt(Math.max(0, 4 * far * r - far * far)))
    )
    if (far > tall) {
      const c = Math.min(high / 2, r)
      line.turn(0, c)
      line.go(far - 2 * c)
      line.turn(vertical, c)
    } else {
      const radius = (tall * tall + far * far) / (4 * far)
      line.turn(vertical - way * 2 * Math.atan(far / tall), radius)
      line.turn(vertical, radius)
    }
  }
  line.hang((d.to[1] - line.p[1]) * way, d.over)
  return line
}

const ease = (x: number) => {
  const t = Math.max(0, Math.min(1, x))
  return t * t * t * (t * (6 * t - 15) + 10)
}

/**
 * Every cable's line through a drop: from its offset in `row`, over the
 * tray's side, to the one in `bundle`. `along`: the tray's own direction.
 *
 * As the bundle gathers, the second offset changes first, while the first
 * still keeps the cables apart, and then the first: so no two meet.
 */
export function dropLines(
  drop: Drop,
  along: Pt,
  row: readonly Offset[],
  bundle: readonly Offset[]
): V3[][] {
  const world = (a: number, b: number): Pt => [
    along[0] * a + drop.over[0] * b,
    along[1] * a + drop.over[1] * b,
  ]
  const { out: line, aside } = middle(drop, (e) => {
    const at = bundle.map((o) => {
      const w = world(...o)
      return w[0] * e[0] + w[1] * e[1]
    })
    return [Math.min(0, ...at), Math.max(0, ...at)]
  })
  const start = drop.rim === null ? 0 : (Math.PI / 4) * drop.rim
  const most = Math.max(
    ...row.map((o, i) =>
      Math.max(Math.abs(o[0] - bundle[i][0]), Math.abs(o[1] - bundle[i][1]))
    )
  )
  // On a short way, so that they are together where the bundle bends aside,
  // if that is soft enough.
  const room = Math.max(0.01, (line[line.length - 1].t - start) * 0.95)
  const soon = Math.max((aside ?? Infinity) - start, 2.2 * most)
  const span = Math.min(room, Math.max(0.12, 3.2 * most), soon)
  return row.map((from, i) => {
    const to = bundle[i]
    return line.map((s): V3 => {
      const x = (s.t - start) / span
      const w = world(
        from[0] + (to[0] - from[0]) * ease((x - 0.3) / 0.7),
        from[1] + (to[1] - from[1]) * ease(x / 0.45)
      )
      const on = w[0] * s.e[0] + w[1] * s.e[1]
      const beside = s.e[0] * w[1] - s.e[1] * w[0]
      return [
        s.p[0] + s.e[0] * on * s.out[0] - s.e[1] * beside,
        s.p[1] + on * s.out[1],
        s.p[2] + s.e[1] * on * s.out[0] + s.e[0] * beside,
      ]
    })
  })
}
