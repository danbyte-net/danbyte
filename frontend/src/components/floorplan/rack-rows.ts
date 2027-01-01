// Racks at their real size: which of them overlap, the row a rack stands in,
// and a row lined up side by side.
//
// Pure geometry. `api/rack_rows.py` is its twin, for the API;
// `rack-rows.cases.json` holds the cases both test suites run. Change both
// together.
//
// Coordinates are cells of the plan, y down. A tile's x, y, w, h is its
// stored rectangle, at its nearest quarter turn (tile-pose.ts); its front
// faces up the plan at 0°, clockwise. That rectangle is the rack's frame;
// cable managers that stand past it are its `reach`, which counts for the
// floor it takes and never moves the tile.

import type { FloorPlanWallOpening } from "@/lib/api"

import type { Pt } from "./shapes"

/** Racks that share less than this (mm) only touch. */
const TOUCH_MM = 5
/** Fronts this near one line (mm) are in line. */
const FRONT_MM = 150
/** Turns within this (degrees) face the same way. */
const TURN_DEG = 2
/** Neighbours with a gap under this (cells) stand in one row. */
const GAP_CELLS = 0.5
/** A wall without a thickness of its own. */
const WALL_MM = 100
/** The widest gap a row takes between two racks. */
export const GAP_MAX_MM = 2000

/** Which end of the row stays where it is. */
export type RowKeep = "start" | "middle" | "end"

/** A tile as the row sees it. `size` is its real width and depth in mm, or
 * null: it then takes what its tile covers. `reach` is how far it goes past
 * its width on its left and its right, in mm, seen from its front. */
export interface RowItem {
  id: string
  x: number
  y: number
  w: number
  h: number
  deg: number
  size: readonly [number, number] | null
  reach?: readonly [number, number] | null
}

export interface RowWall {
  id: string
  points: readonly Pt[]
  thickness_mm?: number | null
  openings: readonly FloorPlanWallOpening[]
}

export interface InTheWay {
  kind: "tile" | "wall" | "door" | "edge"
  id: string | null
  /** The tile of the row that meets it. */
  tile: string
}

type Box = [number, number, number, number]

const r3 = (v: number) => Math.floor(v * 1000 + 0.5) / 1000

const mod = (a: number, n: number) => ((a % n) + n) % n

/** The quarter turn a tile is stored at: 0, 90, 180 or 270. */
const quarter = (deg: number) => mod(Math.floor(deg / 90 + 0.5) * 90, 360)

const turn = (a: number, b: number) => Math.abs(mod(a - b + 180, 360) - 180)

/** Whether two tiles face the same way. */
export const facesSameWay = (a: number, b: number) => turn(a, b) <= TURN_DEG

/** Along the row (read left to right, else top to bottom) and the way the
 * front faces. */
export function rowAxes(deg: number): { along: Pt; face: Pt } {
  const a = (mod(deg, 360) * Math.PI) / 180
  let ux = Math.cos(a)
  let uy = Math.sin(a)
  const face: Pt = [uy, -ux]
  if ((quarter(deg) % 180 === 0 ? ux : uy) < 0) {
    ux = -ux
    uy = -uy
  }
  return { along: [ux, uy], face }
}

const dot = (a: Pt, b: Pt) => a[0] * b[0] + a[1] * b[1]
const centreOf = (t: RowItem): Pt => [t.x + t.w / 2, t.y + t.h / 2]

/** Width along the front and depth of the tile as drawn, in cells. */
export const tileSides = (t: RowItem): Pt =>
  quarter(t.deg) % 180 ? [t.h, t.w] : [t.w, t.h]

/** The same of the object itself; the tile's where it is not known. */
const realSides = (t: RowItem, cell: number): Pt =>
  t.size ? [t.size[0] / cell, t.size[1] / cell] : tileSides(t)

/** The reach before and after the frame along its row, in cells. Who looks
 * at a front that faces up the plan has the rack's left on the plan's
 * right. */
export function reachAlong(
  t: Pick<RowItem, "deg" | "reach">,
  cell: number
): Pt {
  if (!t.reach) return [0, 0]
  const [left, right] = [t.reach[0] / cell, t.reach[1] / cell]
  const a = (mod(t.deg, 360) * Math.PI) / 180
  const flipped = (quarter(t.deg) % 180 ? Math.sin(a) : Math.cos(a)) < 0
  return flipped ? [left, right] : [right, left]
}

function boxAt(c: Pt, sides: Pt, deg: number, reach: Pt = [0, 0]): Pt[] {
  const { along: u, face: f } = rowAxes(deg)
  const lo = -sides[0] / 2 - reach[0]
  const hi = sides[0] / 2 + reach[1]
  const hd = sides[1] / 2
  return [
    [lo, -hd],
    [hi, -hd],
    [hi, hd],
    [lo, hd],
  ].map(([a, b]): Pt => [
    c[0] + u[0] * a + f[0] * b,
    c[1] + u[1] * a + f[1] * b,
  ])
}

/** The floor the object takes, its reach included. */
const realBox = (t: RowItem, cell: number) =>
  boxAt(centreOf(t), realSides(t, cell), t.deg, reachAlong(t, cell))
/** The tile as drawn; with `cell` and the reach past it. */
const tileBox = (t: RowItem, cell?: number) =>
  boxAt(centreOf(t), tileSides(t), t.deg, cell ? reachAlong(t, cell) : [0, 0])

/** How far two convex shapes reach into each other: the shortest way out.
 * 0 when they don't. */
function depth(a: readonly Pt[], b: readonly Pt[]): number {
  let best = Infinity
  for (const shape of [a, b])
    for (let i = 0; i < shape.length; i++) {
      const [x1, y1] = shape[i]
      const [x2, y2] = shape[(i + 1) % shape.length]
      let nx = y1 - y2
      let ny = x2 - x1
      const size = Math.hypot(nx, ny)
      if (size < 1e-9) continue
      nx /= size
      ny /= size
      let [aLo, aHi, bLo, bHi] = [Infinity, -Infinity, Infinity, -Infinity]
      for (const p of a) {
        const v = p[0] * nx + p[1] * ny
        aLo = Math.min(aLo, v)
        aHi = Math.max(aHi, v)
      }
      for (const p of b) {
        const v = p[0] * nx + p[1] * ny
        bLo = Math.min(bLo, v)
        bHi = Math.max(bHi, v)
      }
      best = Math.min(best, aHi - bLo, bHi - aLo)
      if (best <= 0) return 0
    }
  return best === Infinity ? 0 : best
}

/** The slack of a comparison, in cells: places are kept to 0.001 cell. */
const touch = (cell: number) => Math.max(TOUCH_MM / cell, 0.002)

function boundsOf(shape: readonly Pt[]): Box {
  const out: Box = [Infinity, Infinity, -Infinity, -Infinity]
  for (const [x, y] of shape) {
    out[0] = Math.min(out[0], x)
    out[1] = Math.min(out[1], y)
    out[2] = Math.max(out[2], x)
    out[3] = Math.max(out[3], y)
  }
  return out
}

const apart = (a: Box, b: Box) =>
  a[2] <= b[0] || b[2] <= a[0] || a[3] <= b[1] || b[3] <= a[1]

/** `[id, id, mm]` for every two objects that reach into each other at their
 * real size. One whose size is not known is left out. */
export function overlapsOf(
  items: readonly RowItem[],
  cell: number
): [string, string, number][] {
  const slack = touch(cell)
  const rows = items
    .flatMap((t, i) => {
      if (!t.size) return []
      const box = realBox(t, cell)
      return [{ b: boundsOf(box), i, box }]
    })
    .sort((a, b) => a.b[0] - b.b[0] || a.i - b.i)
  const out: [number, number, number][] = []
  let near: typeof rows = []
  for (const row of rows) {
    near = near.filter((o) => o.b[2] > row.b[0])
    for (const o of near) {
      if (apart(o.b, row.b)) continue
      const d = depth(o.box, row.box)
      if (d > slack)
        out.push([
          Math.min(o.i, row.i),
          Math.max(o.i, row.i),
          Math.floor(d * cell + 0.5),
        ])
    }
    near.push(row)
  }
  return out
    .sort((a, b) => a[0] - b[0] || a[1] - b[1])
    .map(([a, b, mm]) => [items[a].id, items[b].id, mm])
}

/** The row `anchor` stands in, in order along it: the same direction, fronts
 * in line, a gap under half a cell. At the tile's size or at the real one,
 * because a plan drawn in cells has its fronts in line only there. */
export function rowOf(
  anchor: RowItem,
  items: readonly RowItem[],
  cell: number
): RowItem[] {
  const { along, face } = rowAxes(anchor.deg)
  const fronts = (t: RowItem) => {
    const at = dot(centreOf(t), face)
    return [at + tileSides(t)[1] / 2, at + realSides(t, cell)[1] / 2]
  }
  const mine = fronts(anchor)
  const line = items
    .flatMap((t, i) => {
      if (
        t.id !== anchor.id &&
        !(
          turn(t.deg, anchor.deg) <= TURN_DEG &&
          fronts(t).some((v, k) => Math.abs(v - mine[k]) * cell <= FRONT_MM)
        )
      )
        return []
      const at = dot(centreOf(t), along)
      const tile = tileSides(t)[0] / 2
      const real = realSides(t, cell)[0] / 2
      const [before, after] = reachAlong(t, cell)
      const lo = at - Math.max(tile, real + before)
      const hi = at + Math.max(tile, real + after)
      return [{ lo, hi, at, i, t }]
    })
    .sort((a, b) => a.at - b.at || a.i - b.i)
  const at = line.findIndex((r) => r.t.id === anchor.id)
  if (at < 0) return [anchor]
  let lo = at
  let hi = at
  let edge = line[at].hi
  while (hi + 1 < line.length && line[hi + 1].lo - edge < GAP_CELLS)
    edge = Math.max(edge, line[++hi].hi)
  edge = line[at].lo
  while (lo > 0 && edge - line[lo - 1].hi < GAP_CELLS)
    edge = Math.min(edge, line[--lo].lo)
  return line.slice(lo, hi + 1).map((r) => r.t)
}

/** Whether all of them face the same way: only then are they a row. */
export const sameWay = (items: readonly RowItem[]) =>
  items.every((t) => turn(t.deg, items[0].deg) <= TURN_DEG)

/** `items` side by side at their real size, in the order they stand, fronts
 * in line with the one that stays, and the floor each reaches over left free.
 * Returned in that order. */
export function lineUp(
  items: readonly RowItem[],
  cell: number,
  keep: RowKeep = "start",
  gapMm = 0
): RowItem[] {
  if (!items.length) return []
  const first0 = rowAxes(items[0].deg).along
  const at = (t: RowItem) => dot(centreOf(t), first0)
  const row = [...items].sort((a, b) => at(a) - at(b))
  const ref =
    keep === "start"
      ? row[0]
      : keep === "end"
        ? row[row.length - 1]
        : row[Math.floor((row.length - 1) / 2)]
  const { along, face } = rowAxes(ref.deg)
  const front = dot(centreOf(ref), face) + tileSides(ref)[1] / 2
  const sides = row.map((t) => realSides(t, cell))
  const reach = row.map((t) => reachAlong(t, cell))
  // What lies between a frame and the next one.
  const gaps = reach.map((r, i) =>
    i + 1 < reach.length ? r[1] + gapMm / cell + reach[i + 1][0] : 0
  )
  const total =
    sides.reduce((n, s) => n + s[0], 0) + gaps.reduce((n, g) => n + g, 0)
  const first = at(row[0]) - tileSides(row[0])[0] / 2
  const end = row[row.length - 1]
  const last = at(end) + tileSides(end)[0] / 2
  let pos =
    keep === "start"
      ? first
      : keep === "end"
        ? last - total
        : (first + last - total) / 2
  const flat = quarter(ref.deg) % 180 === 0
  return row.map((t, i) => {
    const [w, d] = sides[i]
    const s = pos + w / 2
    const f = front - d / 2
    const cx = along[0] * s + face[0] * f
    const cy = along[1] * s + face[1] * f
    const [bw, bh] = flat ? [w, d] : [d, w]
    pos += w + gaps[i]
    return {
      id: t.id,
      x: r3(cx - bw / 2),
      y: r3(cy - bh / 2),
      w: r3(bw),
      h: r3(bh),
      deg: ref.deg,
      size: t.size,
      reach: t.reach,
    }
  })
}

/** Whether a tile's place, size or turn changes, past rounding. */
export const moved = (a: RowItem, b: RowItem) =>
  a.deg !== b.deg ||
  (["x", "y", "w", "h"] as const).some((k) => Math.abs(a[k] - b[k]) > 0.0015)

/** A wall's solid stretches, its doorways, and the floor a door's leaf
 * sweeps. */
function wallParts(
  wall: RowWall,
  cell: number
): { kind: "wall" | "door"; shape: Pt[] }[] {
  const out: { kind: "wall" | "door"; shape: Pt[] }[] = []
  const half = (wall.thickness_mm || WALL_MM) / cell / 2
  for (let seg = 0; seg + 1 < wall.points.length; seg++) {
    const [ax, ay] = wall.points[seg]
    const [bx, by] = wall.points[seg + 1]
    const size = Math.hypot(bx - ax, by - ay)
    if (size < 1e-9) continue
    const ux = (bx - ax) / size
    const uy = (by - ay) / size
    const place = ([s, n]: Pt): Pt => [
      ax + ux * s - uy * n,
      ay + uy * s + ux * n,
    ]
    const strip = (a: number, b: number): Pt[] =>
      (
        [
          [a, -half],
          [b, -half],
          [b, half],
          [a, half],
        ] as Pt[]
      ).map(place)
    let at = 0
    const spans = wall.openings
      .filter((o) => o.seg === seg)
      .sort((a, b) => a.from - b.from)
    for (const o of spans) {
      if (o.from > at) out.push({ kind: "wall", shape: strip(at, o.from) })
      out.push({ kind: "door", shape: strip(o.from, o.to) })
      if (o.hinge && o.side) {
        const [hinge, jamb] =
          o.hinge === "start" ? [o.from, o.to] : [o.to, o.from]
        const w = o.to - o.from
        // Left of the wall's direction, on a plan with y down.
        const n = o.side === "left" ? -w : w
        // A quarter circle, as a shape with straight sides.
        const leaf: Pt[] = [
          [hinge, 0],
          [jamb, 0],
        ]
        for (const deg of [30, 60, 90]) {
          const r = (deg * Math.PI) / 180
          leaf.push([hinge + (jamb - hinge) * Math.cos(r), n * Math.sin(r)])
        }
        out.push({ kind: "door", shape: leaf.map(place) })
      }
      at = Math.max(at, o.to)
    }
    if (at < size) out.push({ kind: "wall", shape: strip(at, size) })
  }
  return out
}

/** What the new places `after` of `before` would run into: another tile, a
 * wall, a door or the plan's edge (no id). Each once, with the first of the
 * row that meets it. What a tile already stood in as far is left out. The edge
 * is where a tile can be stored, so only the frame counts for it. */
export function inTheWay(
  before: readonly RowItem[],
  after: readonly RowItem[],
  others: readonly RowItem[],
  walls: readonly RowWall[],
  cell: number,
  grid: readonly [number, number]
): InTheWay[] {
  const slack = touch(cell)
  const was = new Map(
    before.map((t) => [t.id, [tileBox(t, cell), realBox(t, cell)]] as const)
  )
  const solid: {
    kind: "tile" | "wall" | "door"
    id: string
    shape: Pt[]
    b: Box
  }[] = []
  for (const t of others) {
    const shape = realBox(t, cell)
    solid.push({ kind: "tile", id: t.id, shape, b: boundsOf(shape) })
  }
  for (const w of walls)
    for (const p of wallParts(w, cell))
      solid.push({ ...p, id: w.id, b: boundsOf(p.shape) })
  const out: InTheWay[] = []
  const has = (kind: InTheWay["kind"], id: string | null) =>
    out.some((o) => o.kind === kind && o.id === id)
  for (const t of after) {
    const frame = boundsOf(tileBox(t))
    const box = tileBox(t, cell)
    const b = boundsOf(box)
    if (
      (Math.min(frame[0], frame[1], t.x, t.y) < -slack ||
        Math.max(frame[2], t.x + t.w) > grid[0] + slack ||
        Math.max(frame[3], t.y + t.h) > grid[1] + slack) &&
      !has("edge", null)
    )
      out.push({ kind: "edge", id: null, tile: t.id })
    for (const s of solid) {
      if (apart(b, s.b) || has(s.kind, s.id)) continue
      const d = depth(box, s.shape)
      if (d <= slack) continue
      const old = was.get(t.id)
      if (old && d <= Math.max(...old.map((o) => depth(o, s.shape))) + slack)
        continue
      out.push({ kind: s.kind, id: s.id, tile: t.id })
    }
  }
  return out
}
