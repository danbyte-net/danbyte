import type { LensPose } from "./camera-pose"
import type { Pt } from "./shapes"
import { add, cross, dot, scale, unit } from "./vec"
import type { Vec3 } from "./vec"

/**
 * What a lens sees: its field of view as a pyramid (a round cone from 150°
 * up), cut by the floor, the ceiling, the walls and the reach. Pure
 * geometry in metres, x east, y up, z south; `castWall` answers how far a
 * line over the floor gets.
 *
 * The seen floor lies between a near and a far distance on every line out
 * from the point under the lens, because the pyramid is convex; so it is
 * found line by line, exactly, with a line at every corner of it and of the
 * walls.
 */

/** A field of view this wide is drawn round. */
const ROUND_DEG = 150
/** Nothing sees behind itself here: the widest half angle (rad). */
const MAX_HALF = (89.5 * Math.PI) / 180
const RAD = Math.PI / 180
const TAU = Math.PI * 2
const EPS = 1e-5

export interface LensShape {
  /** Directions round the edge of the picture, in order. */
  rim: Vec3[]
  /** Indexes of the picture's corners in `rim`; none on a round one. */
  corners: number[]
  /** Normals pointing in: a direction is seen when every one is >= 0. */
  planes: Vec3[]
}

/** The lens's field of view as directions and planes. */
export function lensShape(lens: Pick<LensPose, "look" | "up" | "h" | "v">) {
  const f = unit(lens.look)
  const r = unit(cross(f, lens.up))
  const u = cross(r, f)
  const rim: Vec3[] = []
  const planes: Vec3[] = []
  const corners: number[] = []
  if (Math.max(lens.h, lens.v) >= ROUND_DEG) {
    const ax = Math.min(MAX_HALF, (lens.h / 2) * RAD)
    const ay = Math.min(MAX_HALF, (lens.v / 2) * RAD)
    const n = 48
    for (let i = 0; i < n; i++) {
      const t = (i / n) * TAU
      const [x, y] = [Math.cos(t) * Math.tan(ax), Math.sin(t) * Math.tan(ay)]
      rim.push(unit(add(add(f, r, x), u, y)))
    }
    for (let i = 0; i < n; i++)
      planes.push(unit(cross(rim[(i + 1) % n], rim[i])))
  } else {
    const x = Math.tan((lens.h / 2) * RAD)
    const y = Math.tan((lens.v / 2) * RAD)
    const at = (a: number, b: number) => unit(add(add(f, r, a * x), u, b * y))
    const box: [number, number][] = [
      [-1, 1],
      [1, 1],
      [1, -1],
      [-1, -1],
    ]
    const n = 12
    box.forEach((a, i) => {
      const b = box[(i + 1) % 4]
      corners.push(rim.length)
      for (let k = 0; k < n; k++)
        rim.push(
          at(a[0] + ((b[0] - a[0]) * k) / n, a[1] + ((b[1] - a[1]) * k) / n)
        )
    })
    for (let i = 0; i < 4; i++)
      planes.push(unit(cross(rim[corners[(i + 1) % 4]], rim[corners[i]])))
  }
  // Inwards, whichever way round the edge ran.
  for (let i = 0; i < planes.length; i++)
    if (dot(planes[i], f) < 0) planes[i] = scale(planes[i], -1)
  return { rim, corners, planes } satisfies LensShape
}

/** The near and far distance (m, over the floor) a lens `height` above it
 * sees along the line `th`, or null. */
export function floorSpan(
  planes: readonly Vec3[],
  height: number,
  th: number,
  reach: number
): [number, number] | null {
  let lo = 0
  let hi = reach
  const dx = Math.cos(th)
  const dz = Math.sin(th)
  for (const n of planes) {
    // n · (r dx, -height, r dz) >= 0
    const a = n[0] * dx + n[2] * dz
    const b = -n[1] * height
    if (Math.abs(a) < 1e-12) {
      if (b < 0) return null
    } else if (a > 0) lo = Math.max(lo, -b / a)
    else hi = Math.min(hi, -b / a)
    if (lo >= hi) return null
  }
  return [lo, hi]
}

/** The directions (rad) where the edge of the seen floor turns: its
 * corners, and where the picture's edge meets the horizon. Null: all round,
 * the lens sees the floor right under it. */
export function floorTurns(shape: LensShape): number[] | null {
  if (shape.planes.every((n) => n[1] < 0)) return null
  const out: number[] = []
  const { rim } = shape
  for (let i = 0; i < rim.length; i++) {
    const a = rim[i]
    const b = rim[(i + 1) % rim.length]
    if (a[1] < 0) out.push(Math.atan2(a[2], a[0]))
    if (a[1] < 0 !== b[1] < 0) {
      const t = a[1] / (a[1] - b[1])
      out.push(Math.atan2(a[2] + (b[2] - a[2]) * t, a[0] + (b[0] - a[0]) * t))
    }
  }
  return out
}

/** The way over the floor a lens looks (rad): its own, or up in its
 * picture when it looks straight down. */
export function lensBearing(lens: Pick<LensPose, "look" | "up">): number {
  const flat = Math.hypot(lens.look[0], lens.look[2]) > 1e-3
  const d = flat ? lens.look : lens.up
  return Math.atan2(d[2], d[0])
}

/** The seen floor's outlines (m) - one, or several where a wall stands
 * across it. `extra` are the directions of the walls' corners. */
export function seenFloor(
  eye: Vec3,
  shape: LensShape,
  bearing: number,
  reach: number,
  castWall: (th: number, limit: number) => number,
  extra: (start: number, span: number) => number[]
): { outlines: Pt[][]; ring: boolean } {
  const at = (th: number, r: number): Pt => [
    eye[0] + Math.cos(th) * r,
    eye[2] + Math.sin(th) * r,
  ]
  const turns = floorTurns(shape)
  if (!turns) {
    const outer: Pt[] = []
    for (const rel of sorted(
      [
        ...shape.rim.map((d) => Math.atan2(d[2], d[0]) - bearing),
        ...extra(bearing, TAU),
      ].map((v) => ((v % TAU) + TAU) % TAU)
    )) {
      const th = bearing + rel
      const s = floorSpan(shape.planes, eye[1], th, reach)
      if (s) outer.push(at(th, castWall(th, s[1])))
    }
    return { outlines: outer.length > 2 ? [outer] : [], ring: true }
  }
  if (!turns.length) return { outlines: [], ring: false }
  // Less than half a turn across: the offsets from its middle never wrap.
  const mid = Math.atan2(
    turns.reduce((s, t) => s + Math.sin(t), 0),
    turns.reduce((s, t) => s + Math.cos(t), 0)
  )
  const off = turns.map((t) => {
    const d = (((t - mid) % TAU) + TAU) % TAU
    return d > Math.PI ? d - TAU : d
  })
  const lo = Math.min(...off)
  const hi = Math.max(...off)
  const rels = sorted([
    ...off,
    ...extra(mid + lo, hi - lo).map((v) => v + lo),
    lo + EPS,
    hi - EPS,
  ])
  const outlines: Pt[][] = []
  let near: Pt[] = []
  let far: Pt[] = []
  const close = () => {
    if (far.length > 1) outlines.push([...near, ...far.reverse()])
    near = []
    far = []
  }
  for (const rel of rels) {
    const th = mid + rel
    const s = floorSpan(shape.planes, eye[1], th, reach)
    const to = s ? castWall(th, s[1]) : 0
    if (!s || to <= s[0]) {
      close()
      continue
    }
    near.push(at(th, s[0]))
    far.push(at(th, to))
  }
  close()
  return { outlines, ring: false }
}

function sorted(v: number[]): number[] {
  const out: number[] = []
  for (const x of v.sort((a, b) => a - b))
    if (!out.length || x - out[out.length - 1] > 1e-9) out.push(x)
  return out
}

/** Where each line round the picture's edge ends: on the floor, the
 * ceiling, a wall or the reach. */
export function coneRim(
  eye: Vec3,
  shape: LensShape,
  ceiling: number,
  reach: number,
  castWall: (th: number, limit: number) => number
): Vec3[] {
  return shape.rim.map((d) => {
    const flat = Math.hypot(d[0], d[2])
    let t = flat > 1e-9 ? reach / flat : Infinity
    if (d[1] < 0) t = Math.min(t, eye[1] / -d[1])
    else if (d[1] > 0 && ceiling > eye[1])
      t = Math.min(t, (ceiling - eye[1]) / d[1])
    if (flat > 1e-9)
      t = Math.min(t, castWall(Math.atan2(d[2], d[0]), t * flat) / flat)
    if (!Number.isFinite(t)) t = reach
    return add(eye, d, t)
  })
}
