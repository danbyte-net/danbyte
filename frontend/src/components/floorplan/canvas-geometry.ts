import type {
  DefaultMount,
  FloorPlanCablePath,
  FloorPlanTile,
  FloorPlanTray,
} from "@/lib/api"

import { routeCable, trayElevationMm } from "./cable-route"
import type { PlenumRect, Pt } from "./cable-route"
import { isMounted } from "./mounting"

/** Pixel size of one grid cell in world coordinates. */
export const CELL = 40
/** Pixels a tile's drawn rect sits inside its cell footprint, so adjacent
 * tiles show a seam instead of touching strokes. */
export const GUTTER = 2

/** Cells between the 2D grid's lines at `pxPerCell` screen pixels a cell:
 * 1 while a cell is at least 6 px, then 10, then 100 - so the grid of a
 * site-sized plan seen whole stays a light guide. */
export function gridLineStep(pxPerCell: number): number {
  for (const step of [1, 10, 100]) if (step * pxPerCell >= 6) return step
  return 1000
}

/** A normalized palette entry - a FloorTileType or a DeviceRole. */
export interface PaletteEntry {
  key: string // "tt:<id>" | "role:<id>" | "place:<id>"
  /** "object": a device in hand (use-place-in-hand.ts), not of the palette. */
  kind: "tile_type" | "role" | "object"
  id: string
  name: string
  color: string
  icon: string
  defaultWidth: number
  defaultHeight: number
  isZone: boolean
  hasFov: boolean
  /** How a new tile of it is mounted; "" on the floor. */
  defaultMount?: DefaultMount | "tray"
}

export function tileName(t: FloorPlanTile): string {
  return t.label || t.linked?.name || ""
}

/** Zone tiles paint the background - they render under normal tiles and are
 * exempt from the no-overlap rule. */
export function tileIsZone(t: FloorPlanTile): boolean {
  return t.tile_type?.is_zone ?? false
}

/** A tile that takes floor space: not a zone, and it does not hang. */
export const tileTakesFloor = (t: FloorPlanTile): boolean =>
  !tileIsZone(t) && !isMounted(t)

/** Tiles in drawing order: the hanging ones over what stands. The same
 * array when nothing hangs. */
export function mountedLast(tiles: FloorPlanTile[]): FloorPlanTile[] {
  return tiles.some(isMounted)
    ? [...tiles.filter((t) => !isMounted(t)), ...tiles.filter(isMounted)]
    : tiles
}

/** A camera: its type or role, or its device's role, has a field of view,
 * or its device has a lens. */
export function tileHasFov(t: FloorPlanTile): boolean {
  return !!(
    t.tile_type?.has_fov ||
    t.role_type?.has_fov ||
    t.linked?.role?.has_fov ||
    t.linked?.camera?.lenses.length
  )
}

/** Do two grid rects overlap? Zones never count. */
export function tilesCollide(
  a: { x: number; y: number; width: number; height: number },
  b: FloorPlanTile
): boolean {
  return (
    a.x < b.x + b.width &&
    b.x < a.x + a.width &&
    a.y < b.y + b.height &&
    b.y < a.y + a.height
  )
}

/** The first tile on the floor the candidate rect would stack on, or null:
 * zones and hanging devices are never in the way. */
export function findCollision(
  tiles: FloorPlanTile[],
  rect: { x: number; y: number; width: number; height: number },
  ignoreId?: string
): FloorPlanTile | null {
  for (const t of tiles) {
    if (t.id === ignoreId || !tileTakesFloor(t)) continue
    if (tilesCollide(rect, t)) return t
  }
  return null
}

/** The routed A↔B points (cell units) of a cable, through its trays. Empty
 * when either endpoint tile is missing. Shared by the render + camera focus.
 * With `levels`, trays crossing at different heights do not join (as the
 * server routes). */
export function cableRoutePoints(
  cp: FloorPlanCablePath,
  trays: FloorPlanTray[],
  tiles: FloorPlanTile[],
  levels?: { ceilingMm: number; areas?: PlenumRect[] }
): Pt[] {
  const a = cp.a_tiles[0] ? tileCentreCells(tiles, cp.a_tiles[0]) : null
  const b = cp.b_tiles[0] ? tileCentreCells(tiles, cp.b_tiles[0]) : null
  if (!a || !b) return []
  const used = cp.tray_ids
    .map((tid) => trays.find((tr) => tr.id === tid))
    .filter((tr): tr is FloorPlanTray => !!tr)
  return routeCable(
    a,
    b,
    used.map((tr) => tr.points),
    undefined,
    levels &&
      used.map((tr) => trayElevationMm(tr, levels.ceilingMm, levels.areas))
  )
}

export interface CellPoint {
  x: number
  y: number
}

/** Centre point of a tile in CELL units (for the tray router). */
export function tileCentreCells(
  tiles: FloorPlanTile[],
  tileId: string
): Pt | null {
  const t = tiles.find((x) => x.id === tileId)
  if (!t) return null
  return [t.x + t.width / 2, t.y + t.height / 2]
}
