import type { FloorObjectSize, FloorPlan, FloorPlanTile } from "@/lib/api"

import { tileName, tileTakesFloor } from "./canvas-geometry"
import {
  facesSameWay,
  inTheWay,
  lineUp,
  moved,
  overlapsOf,
  reachAlong,
  rowAxes,
  rowOf,
  sameWay,
  tileSides,
} from "./rack-rows"
import type { InTheWay, RowItem, RowKeep, RowWall } from "./rack-rows"
import { tileQuarter } from "./shapes"

// Racks and cabinets at their real size on the plan: the footprint a tile
// gets, whether it has it, what overlaps, and a row lined up. The size is the
// object's own, else its type's, as the server sends it (api/real_size.py).
// Nothing here is applied by itself: a stored tile stays as it was stored.

type Cells = Pick<FloorPlan, "cell_mm">
type Sheet = Pick<
  FloorPlan,
  "layout_mode" | "cell_mm" | "grid_width" | "grid_height"
>
type Rect = { x: number; y: number; width: number; height: number }

const r3 = (v: number) => Math.round(v * 1000) / 1000

/** The smallest and largest side a true-size footprint takes, in cells. */
const TRUE_MIN = 0.05
const TRUE_MAX = 512

/** An object's top view: its width × depth in the plan's cells. Null unless
 * both are known. */
export function trueFootprint(
  size: FloorObjectSize | null | undefined,
  plan: Cells
): { width: number; height: number } | null {
  if (!size?.width_mm || !size.depth_mm) return null
  const cell = plan.cell_mm || 600
  const side = (mm: number) =>
    r3(Math.min(TRUE_MAX, Math.max(TRUE_MIN, mm / cell)))
  return { width: side(size.width_mm), height: side(size.depth_mm) }
}

/** A rack's or cabinet's tile. It stands at its real size on a grid plan
 * too, so it need not keep to the cells. */
export const isRackTile = (t: Pick<FloorPlanTile, "linked">): boolean =>
  t.linked?.kind === "rack" || t.linked?.kind === "cabinet"

/** What has a real size on this plan: racks and cabinets, and on a free plan
 * a device that stands on the floor or hangs. */
const sizable = (
  t: Pick<FloorPlanTile, "linked">,
  plan: Pick<FloorPlan, "layout_mode">
) =>
  isRackTile(t) || (plan.layout_mode === "free" && t.linked?.kind === "device")

/** The real footprint of a tile as it lies: turned with its quarter turn. */
function realFootprint(
  t: Pick<FloorPlanTile, "linked" | "orientation">,
  plan: Pick<FloorPlan, "layout_mode" | "cell_mm">
): { width: number; height: number } | null {
  if (!t.linked || t.linked.hidden || !sizable(t, plan)) return null
  const fp = trueFootprint(t.linked.size_mm, plan)
  return fp && tileQuarter(t.orientation) % 180
    ? { width: fp.height, height: fp.width }
    : fp
}

const sameSize = (
  a: { width: number; height: number },
  b: { width: number; height: number }
) =>
  Math.abs(a.width - b.width) <= 0.0015 &&
  Math.abs(a.height - b.height) <= 0.0015

/** Whether the tile is drawn at its object's real size. */
export function atRealSize(
  t: Pick<FloorPlanTile, "linked" | "orientation" | "width" | "height">,
  plan: Pick<FloorPlan, "layout_mode" | "cell_mm">
): boolean {
  const fp = realFootprint(t, plan)
  return !!fp && sameSize(fp, t)
}

/** "Fit to size": the rect a tile takes at its object's real size, about its
 * own middle and inside the plan. Null when the size is not known or the
 * tile has it already. */
export function fitToSizeRect(
  tile: Pick<
    FloorPlanTile,
    "x" | "y" | "width" | "height" | "orientation" | "linked"
  >,
  plan: Sheet
): Rect | null {
  const fp = realFootprint(tile, plan)
  if (!fp || sameSize(fp, tile)) return null
  const place = (at: number, old: number, size: number, max: number) =>
    r3(Math.max(0, Math.min(Math.max(0, max - size), at + old / 2 - size / 2)))
  return {
    x: place(tile.x, tile.width, fp.width, plan.grid_width),
    y: place(tile.y, tile.height, fp.height, plan.grid_height),
    ...fp,
  }
}

/** The tile as the row geometry reads it; one that is hidden, or whose size
 * is not known, counts with its tile. */
export function rowItem(t: FloorPlanTile): RowItem {
  const l = t.linked?.hidden ? null : t.linked
  const s = l?.size_mm
  const sized = !!s?.width_mm && !!s.depth_mm
  return {
    id: t.id,
    x: t.x,
    y: t.y,
    w: t.width,
    h: t.height,
    deg: t.orientation,
    size: sized ? [s.width_mm!, s.depth_mm!] : null,
    reach:
      sized && l?.reach_mm ? [l.reach_mm.left_mm, l.reach_mm.right_mm] : null,
  }
}

/** The floor a rack takes past its tile for the cable managers at its sides:
 * a strip on each side that has one, drawn and turned as the tile is. */
export const reachStrips = (t: FloorPlanTile, plan: Cells): Rect[] =>
  itemStrips(rowItem(t), plan.cell_mm || 600)

/** The same of a tile as the row geometry has it. */
export function itemStrips(item: RowItem, cell: number): Rect[] {
  if (!item.size || !item.reach) return []
  const past = reachAlong(item, cell).map((v) =>
    // None where a tile drawn wider than its rack covers it.
    Math.max(0, v && item.size![0] / cell / 2 + v - tileSides(item)[0] / 2)
  )
  const { x, y, w: width, h: height } = item
  return (
    tileQuarter(item.deg) % 180
      ? [
          { x, y: y - past[0], width, height: past[0] },
          { x, y: y + height, width, height: past[1] },
        ]
      : [
          { x: x - past[0], y, width: past[0], height },
          { x: x + width, y, width: past[1], height },
        ]
  ).filter((r) => Math.min(r.width, r.height) > 0.002)
}

/** A quarter-turned tile grown by its reach: the floor it takes. */
export function withReach(t: FloorPlanTile, plan: Cells): FloorPlanTile {
  return reachStrips(t, plan).reduce<FloorPlanTile>((a, s) => {
    const x = Math.min(a.x, s.x)
    const y = Math.min(a.y, s.y)
    return {
      ...a,
      x,
      y,
      width: Math.max(a.x + a.width, s.x + s.width) - x,
      height: Math.max(a.y + a.height, s.y + s.height) - y,
    }
  }, t)
}

/** Two racks or cabinets that overlap at their real size. */
export interface RackOverlap {
  a: string
  b: string
  mm: number
}

/** Every two racks or cabinets of the plan that overlap at their real size. */
export function rackOverlaps(
  tiles: readonly FloorPlanTile[],
  plan: Cells
): RackOverlap[] {
  return overlapsOf(
    tiles.filter(isRackTile).map(rowItem),
    plan.cell_mm || 600
  ).map(([a, b, mm]) => ({ a, b, mm }))
}

/** "racks", "cabinets" or both, for the tiles named. */
export function rackNoun(tiles: readonly FloorPlanTile[]): string {
  const racks = tiles.some((t) => t.linked?.kind === "rack")
  const cabinets = tiles.some((t) => t.linked?.kind === "cabinet")
  return racks && cabinets
    ? "racks and cabinets"
    : cabinets
      ? "cabinets"
      : "racks"
}

/** What a tile overlaps, the deepest first: "Overlaps FX-ACCESS by 100 mm". */
export function overlapsOfTile(
  id: string,
  overlaps: readonly RackOverlap[],
  tiles: readonly FloorPlanTile[]
): { id: string; name: string; mm: number }[] {
  return overlaps
    .flatMap((o) => {
      const other = o.a === id ? o.b : o.b === id ? o.a : null
      const t = other && tiles.find((x) => x.id === other)
      return t
        ? [{ id: t.id, name: tileName(t) || "another rack", mm: o.mm }]
        : []
    })
    .sort((a, b) => b.mm - a.mm)
}

/** The tiles "Line up row…" works on for a selection: the racks selected
 * when there are several, else the row the one stands in. Empty when there
 * is no row of two. */
export function rowTiles(
  ids: readonly string[],
  tiles: readonly FloorPlanTile[],
  plan: Pick<FloorPlan, "layout_mode" | "cell_mm">
): string[] {
  const standing = (t: FloorPlanTile) => sizable(t, plan) && tileTakesFloor(t)
  const picked = tiles.filter((t) => ids.includes(t.id) && standing(t))
  if (picked.length > 1) return picked.map((t) => t.id)
  const one = picked.at(0)
  if (!one) return []
  const row = rowOf(
    rowItem(one),
    tiles
      .filter((t) => standing(t) && isRackTile(t) === isRackTile(one))
      .map(rowItem),
    plan.cell_mm || 600
  )
  return row.length > 1 ? row.map((t) => t.id) : []
}

/** A row lined up, not applied. */
export interface RowPlan {
  places: RowItem[]
  /** The tiles that move, turn or change size. */
  changed: RowItem[]
  way: InTheWay[]
  /** Why it can't be applied; null when it can. */
  blocked: "turned" | "edge" | "tile" | null
  /** The row runs up and down the plan. */
  upright: boolean
}

export function planRow(
  ids: readonly string[],
  tiles: readonly FloorPlanTile[],
  walls: readonly RowWall[],
  plan: Sheet,
  keep: RowKeep,
  gapMm: number
): RowPlan | null {
  const cell = plan.cell_mm || 600
  const mine = new Set(ids)
  const row = tiles.filter((t) => mine.has(t.id)).map(rowItem)
  if (row.length < 2) return null
  const upright = tileQuarter(row[0].deg) % 180 !== 0
  if (!sameWay(row))
    return { places: row, changed: [], way: [], blocked: "turned", upright }
  const places = lineUp(row, cell, keep, gapMm)
  const before = new Map(row.map((t) => [t.id, t]))
  const way = inTheWay(
    row,
    places,
    tiles.filter((t) => !mine.has(t.id) && tileTakesFloor(t)).map(rowItem),
    walls,
    cell,
    [plan.grid_width, plan.grid_height]
  )
  return {
    places,
    changed: places.filter((t) => moved(before.get(t.id)!, t)),
    way,
    blocked: way.some((w) => w.kind === "edge")
      ? "edge"
      : // Tiles never stand on each other on a grid plan.
        plan.layout_mode !== "free" && way.some((w) => w.kind === "tile")
        ? "tile"
        : null,
    upright,
  }
}

/** Where a dragged rack clicks onto a neighbour: its side against the
 * neighbour's, or their cable managers' where they have them, fronts in line.
 * `near` is how near (cells) it must be along the row and across it; with
 * `push` it also leaves the floor the two managers need when it stands on it.
 * Null when none is that near. */
export function snapToRack(
  tile: FloorPlanTile,
  at: { x: number; y: number },
  others: readonly FloorPlanTile[],
  near: number,
  plan: Cells,
  push = false
): { x: number; y: number; line: number; upright: boolean } | null {
  const cell = plan.cell_mm || 600
  const past = reachAlong(rowItem(tile), cell)
  const { along, face } = rowAxes(tile.orientation)
  const sides = (t: FloorPlanTile) => tileSides(rowItem(t))
  const [w, d] = sides(tile)
  const cx = at.x + tile.width / 2
  const cy = at.y + tile.height / 2
  const s = cx * along[0] + cy * along[1]
  const f = cx * face[0] + cy * face[1]
  let best: { x: number; y: number; line: number; upright: boolean } | null =
    null
  let bestAt = Infinity
  for (const o of others) {
    if (
      o.id === tile.id ||
      !isRackTile(o) ||
      !facesSameWay(o.orientation, tile.orientation)
    )
      continue
    const [ow, od] = sides(o)
    const ox = o.x + o.width / 2
    const oy = o.y + o.height / 2
    const df = ox * face[0] + oy * face[1] + od / 2 - d / 2 - f
    if (Math.abs(df) > near) continue
    const os = ox * along[0] + oy * along[1]
    const theirs = reachAlong(rowItem(o), cell)
    for (const dir of [-1, 1]) {
      const [mine, other] =
        dir > 0 ? [past[0], theirs[1]] : [past[1], theirs[0]]
      const ds = os + dir * ((ow + w) / 2 + other + mine) - s
      const out = ds * dir
      if (out < -near || out > near + (push ? other + mine : 0)) continue
      const far = Math.hypot(ds, df)
      if (far >= bestAt) continue
      bestAt = far
      const upright = tileQuarter(tile.orientation) % 180 !== 0
      best = {
        x: r3(at.x + along[0] * ds + face[0] * df),
        y: r3(at.y + along[1] * ds + face[1] * df),
        // The side they share, for the guide.
        line: (upright ? oy : ox) + dir * (ow / 2 + other),
        upright,
      }
    }
  }
  return best
}

/** Where a dragged selection clicks onto a rack beside it, as a single rack
 * does: the offset from where the tiles stand, near `by`, that puts one of
 * its racks against a neighbour. Null when none is that near. */
export function snapSelection(
  ids: ReadonlySet<string>,
  tiles: readonly FloorPlanTile[],
  by: { dx: number; dy: number },
  near: number,
  plan: Cells,
  push = false
): { dx: number; dy: number } | null {
  const others = tiles.filter((t) => !ids.has(t.id) && tileTakesFloor(t))
  let best: { dx: number; dy: number } | null = null
  let bestAt = Infinity
  for (const t of tiles) {
    if (!ids.has(t.id) || !isRackTile(t)) continue
    const at = { x: t.x + by.dx, y: t.y + by.dy }
    const to = snapToRack(t, at, others, near, plan, push)
    const far = to ? Math.hypot(to.x - at.x, to.y - at.y) : Infinity
    if (!to || far >= bestAt) continue
    bestAt = far
    best = { dx: r3(to.x - t.x), dy: r3(to.y - t.y) }
  }
  return best
}
