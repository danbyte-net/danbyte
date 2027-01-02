/** What the view of a building opens on, in 2D and in 3D: the building, and
 * not the grid, which is as large as the site when the plan was made on a
 * map. Cells throughout. */

import type { MutableRefObject } from "react"

import type { FloorPlanFloor } from "@/lib/api"

import { CELL } from "./canvas-geometry"
import { gridOf, levelToLevel } from "./levels"
import { pointInPolygon } from "./shapes"
import type { Transform } from "./use-pan-zoom"

type Pt = [number, number]

export interface CellBox {
  minX: number
  minY: number
  maxX: number
  maxY: number
}

/** Walls closer together than this belong to one building (mm). */
const GAP_MM = 3000

/** The share of a floor's objects that makes a building of it worth a place
 * in the view: a neighbour drawn on the map has none. */
const SHARE = 0.2

const near = (a: CellBox, b: CellBox, gap: number) =>
  a.minX <= b.maxX + gap &&
  b.minX <= a.maxX + gap &&
  a.minY <= b.maxY + gap &&
  b.minY <= a.maxY + gap

export function unionBox(boxes: readonly CellBox[]): CellBox | null {
  if (!boxes.length) return null
  const u = { ...boxes[0] }
  for (const b of boxes) {
    u.minX = Math.min(u.minX, b.minX)
    u.minY = Math.min(u.minY, b.minY)
    u.maxX = Math.max(u.maxX, b.maxX)
    u.maxY = Math.max(u.maxY, b.maxY)
  }
  return u
}

export function boxOf(points: readonly Pt[]): CellBox | null {
  return unionBox(
    points.map(([x, y]) => ({ minX: x, minY: y, maxX: x, maxY: y }))
  )
}

/** How far a point is from a stretch of wall. */
function pointToWall(p: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0]
  const dy = b[1] - a[1]
  const l2 = dx * dx + dy * dy
  const t = l2 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2 : 0
  const k = Math.min(1, Math.max(0, t))
  return Math.hypot(p[0] - a[0] - k * dx, p[1] - a[1] - k * dy)
}

/** A wall of a plan, as far as the frame needs it. */
export interface WallLine {
  points: readonly Pt[]
  exterior?: boolean
}

/** A wall as drawn, with its box. */
interface Wall {
  pts: readonly Pt[]
  box: CellBox
}

const inside = (p: Pt, w: Wall) => w.pts.length >= 4 && pointInPolygon(p, w.pts)

/** Whether two walls come within `gap` of each other, or one stands in the
 * room the other closes. Boxes would not do: two buildings turned on a map
 * lie apart with boxes that overlap. */
function together(a: Wall, b: Wall, gap: number): boolean {
  if (!near(a.box, b.box, gap)) return false
  if (inside(a.pts[0], b) || inside(b.pts[0], a)) return true
  const close = (from: Wall, to: Wall) =>
    from.pts.some((p) =>
      to.pts.some((q, i) => i > 0 && pointToWall(p, to.pts[i - 1], q) <= gap)
    )
  return close(a, b) || close(b, a)
}

/** The walls of one building, and the box around them. */
interface House {
  walls: Wall[]
  box: CellBox
}

const closed = (w: WallLine) => {
  const [a, b] = [w.points[0], w.points[w.points.length - 1]]
  return w.points.length >= 4 && Math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-3
}

const area = (h: House) => (h.box.maxX - h.box.minX) * (h.box.maxY - h.box.minY)

const joined = (to: readonly House[], wall: Wall): House => ({
  walls: [...to.flatMap((h) => h.walls), wall],
  box: unionBox([...to.map((h) => h.box), wall.box])!,
})

function houses(walls: readonly WallLine[], gap: number): House[] {
  // A closed exterior wall is a building of its own, also against or inside
  // the outline of another. What else is drawn goes with the one it is in.
  const own: House[] = []
  let rest: House[] = []
  const lines: Wall[] = []
  for (const w of walls) {
    const box = boxOf(w.points)
    if (!box) continue
    const wall = { pts: w.points, box }
    if (w.exterior && closed(w)) own.push({ walls: [wall], box })
    else lines.push(wall)
  }
  own.sort((a, b) => area(a) - area(b))
  for (const wall of lines) {
    const home = own.findIndex((h) => inside(wall.pts[0], h.walls[0]))
    const at =
      home >= 0 ? home : own.findIndex((h) => together(h.walls[0], wall, gap))
    if (at >= 0) {
      own[at] = joined([own[at]], wall)
      continue
    }
    const same = rest.filter(
      (h) =>
        near(h.box, wall.box, gap) &&
        h.walls.some((w) => together(w, wall, gap))
    )
    rest = [...rest.filter((h) => !same.includes(h)), joined(same, wall)]
  }
  return [...own, ...rest]
}

/** The building an object stands in: inside its walls, else the smallest
 * whose box holds it. */
function houseOf(o: CellBox, all: readonly House[]): House | undefined {
  const mid: Pt = [(o.minX + o.maxX) / 2, (o.minY + o.maxY) / 2]
  const held = all
    .filter((h) => near(h.box, o, 0))
    .sort((a, b) => area(a) - area(b))
  return held.find((h) => h.walls.some((w) => inside(mid, w))) ?? held[0]
}

/** A view of a plan (the pan and zoom of its canvas), and the plan. */
export interface PlanView {
  plan: string
  t: Transform
}

/** What the 2D canvas is told of the building its plan is a level of. */
export interface BuildingView {
  /** What to open on (cells); null on an empty floor, undefined while it
   * loads. */
  box: CellBox | null | undefined
  /** The last view of any of its levels. */
  view: MutableRefObject<PlanView | null>
  /** That view on this level, for a canvas of `size` px; null when it is
   * not of this building. */
  carry: (from: PlanView, size: Pt) => Transform | null
}

/** A view of level `from` on level `to`: the same place in the middle at the
 * same scale, whatever grid and offset the two have. A level turned against
 * the other keeps its own way up. */
export function carryView(
  t: Transform,
  size: Pt,
  from: FloorPlanFloor,
  to: FloorPlanFloor
): Transform {
  const [hw, hh] = [size[0] / 2, size[1] / 2]
  const mid = levelToLevel(
    [(hw - t.x) / t.k / CELL, (hh - t.y) / t.k / CELL],
    from,
    to
  )
  const k = (t.k * gridOf(to).cell_mm) / gridOf(from).cell_mm
  return { k, x: hw - mid[0] * CELL * k, y: hh - mid[1] * CELL * k }
}

/** The box of what stands on a floor: its walls and objects. Of several
 * buildings on one plan, those with the objects - a neighbour's outline or a
 * lone camera across the car park would make a dot of the building. Null on
 * an empty floor. */
export function buildingBox({
  walls,
  objects,
  cellMm,
}: {
  walls: readonly WallLine[]
  objects: readonly CellBox[]
  cellMm: number
}): CellBox | null {
  const gap = GAP_MM / (cellMm || 600)
  const built = houses(walls, gap)
  const held = new Map<House, CellBox[]>()
  const loose: CellBox[] = []
  for (const o of objects) {
    const house = houseOf(o, built)
    if (house) held.set(house, [...(held.get(house) ?? []), o])
    else loose.push(o)
  }
  if (!held.size)
    return unionBox(objects.length ? objects : built.map((h) => h.box))
  const many = objects.length * SHARE
  const kept: CellBox[] = []
  for (const [house, of] of held)
    if (of.length >= many) kept.push(house.box, ...of)
  if (loose.length >= many) kept.push(...loose)
  return unionBox(kept.length ? kept : [...held.keys()].map((h) => h.box))
}
