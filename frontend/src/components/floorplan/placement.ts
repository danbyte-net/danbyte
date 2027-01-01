import type {
  FloorPlan,
  FloorPlanPlaceable,
  FloorPlanRoomRef,
  FloorPlanTile,
  FloorTileMount,
} from "@/lib/api"

import { findCollision, tilesCollide } from "./canvas-geometry"
import { isMounted, mountPatch } from "./mounting"
import {
  isRackTile,
  reachStrips,
  snapToRack,
  trueFootprint,
  withReach,
} from "./real-size"
import { byZ, pointInBox, pointInPolygon } from "./shapes"
import type { AreaShape, PlanShape, Pt } from "./shapes"
import { shownLink } from "./shown-link"

// Placing devices, racks and cabinets on a floor (the Place picker, the
// unplaced list): where the new tiles go, which room's area they land in,
// and what "near" means for the picker's ranking. Pure, for the tests.

/** The routes a linked tile's object opens on. */
const ROUTES: Record<FloorPlanPlaceable["kind"], string> = {
  device: "/devices/",
  rack: "/racks/",
  cabinet: "/cabinets/",
}

/** The drag payload's MIME type: a list of placeable rows as JSON. */
export const PLACE_MIME = "application/x-danbyte-place"

/** A placeable object's key: `kind:id`. */
export const placeKey = (kind: string, id: string) => `${kind}:${id}`

/** The devices, racks and cabinets the editor's tiles link - saved or in
 * the unsaved draft - each to its (first) tile's id. */
export function placedOnFloor(tiles: FloorPlanTile[]): Map<string, string> {
  const out = new Map<string, string>()
  for (const t of tiles) {
    const l = shownLink(t.linked)
    if (
      !l ||
      !(l.kind === "device" || l.kind === "rack" || l.kind === "cabinet")
    )
      continue
    const key = placeKey(l.kind, l.id)
    if (!out.has(key)) out.set(key, t.id)
  }
  return out
}

/** Display > Photos: every tile with a photo drawn as it. A view - the
 * tiles' own saved `display` is not changed. */
export function asPhotos(tiles: FloorPlanTile[]): FloorPlanTile[] {
  return tiles.map((t) =>
    t.photo && t.display !== "photo" ? { ...t, display: "photo" } : t
  )
}

/** A row as the editor sees it: "on this floor" from its tiles (the draft
 * included) rather than from the last save. */
export function withDraftPlacement(
  row: FloorPlanPlaceable,
  onFloor: Map<string, string>,
  plan: Pick<FloorPlan, "id" | "name"> & { stack?: { name: string } | null }
): FloorPlanPlaceable {
  const elsewhere = row.placed_on.filter((p) => !p.this_floor)
  const savedHere = row.placed_on.length - elsewhere.length
  const tileId = onFloor.get(placeKey(row.kind, row.id))
  const here = tileId
    ? [
        {
          floor_plan: {
            id: plan.id,
            name: plan.name,
            stack: plan.stack?.name ?? "",
          },
          tile_id: tileId,
          this_floor: true,
        },
      ]
    : []
  return {
    ...row,
    placed_count: Math.max(0, row.placed_count - savedHere) + here.length,
    placed_on: [...here, ...elsewhere],
  }
}

/** Whether the point lies in the area (a turned rectangle or a polygon). */
export function areaContains(a: AreaShape, p: Pt): boolean {
  if (a.shape === "polygon") return pointInPolygon(p, a.points)
  return pointInBox(p, a)
}

/** The topmost area holding the point that stands for something: a room,
 * else a location - what "near" is for the Place picker. */
export function scopeAreaAt(shapes: PlanShape[], p: Pt): AreaShape | null {
  const areas = shapes
    .filter((s): s is AreaShape => s.kind === "area")
    .filter((a) => a.room || a.location)
    .sort(byZ)
  for (let i = areas.length - 1; i >= 0; i--)
    if (areaContains(areas[i], p)) return areas[i]
  return null
}

/** The topmost area linked to a room that holds the point. */
export function roomAreaAt(shapes: PlanShape[], p: Pt): AreaShape | null {
  const areas = shapes
    .filter((s): s is AreaShape => s.kind === "area" && !!s.room)
    .sort(byZ)
  for (let i = areas.length - 1; i >= 0; i--)
    if (areaContains(areas[i], p)) return areas[i]
  return null
}

/** The Place picker's "near": the room or location of the area under the
 * pointer, else of the area at the middle of the view. */
export interface NearScope {
  room: FloorPlanRoomRef | null
  location: { id: string; name: string; color: string } | null
}

export function nearScope(
  shapes: PlanShape[],
  pointer: Pt | null,
  centre: Pt | null
): NearScope | null {
  for (const p of [pointer, centre]) {
    if (!p) continue
    const a = scopeAreaAt(shapes, p)
    if (a) return { room: a.room, location: a.room ? null : a.location }
  }
  return null
}

const r3 = (v: number) => Math.round(v * 1000) / 1000

/** The most cells a drop scans for a free one, row by row from the drop. */
export const DROP_SCAN_CELLS = 20_000

/** The footprint a row is placed with. A rack or cabinet: its real width ×
 * depth when both are known. Else on a grid plan one cell; on a free plan a
 * device's measured width × depth, else - with a photo - its true width with
 * the photo's aspect, else one cell. */
export function placedSize(
  row: FloorPlanPlaceable,
  plan: Pick<FloorPlan, "layout_mode" | "cell_mm">
): { width: number; height: number; display: "icon" | "photo" } {
  const fp = trueFootprint(row.size_mm, plan)
  // From above: a rack's photo is of its front.
  if (fp && row.kind !== "device") return { ...fp, display: "icon" }
  if (plan.layout_mode !== "free")
    return { width: 1, height: 1, display: "icon" }
  const display = row.photo ? "photo" : "icon"
  if (fp) return { ...fp, display }
  if (!row.photo) return { width: 1, height: 1, display: "icon" }
  const cell = plan.cell_mm || 600
  const width = Math.min(
    8,
    Math.max(0.25, row.photo.width_mm ? row.photo.width_mm / cell : 1)
  )
  const height = Math.max(0.1, width * (row.photo.aspect ?? 1))
  return { width: r3(width), height: r3(height), display: "photo" }
}

/** A row to place, with the mounting picked for it on the device's form. */
export type PlaceRow = FloorPlanPlaceable & { mount?: FloorTileMount }

/** The mounting a device's new tile gets: the one picked for it, else what
 * its role suggests; nothing for a device that stands, a rack or a cabinet. */
function defaultMounting(row: PlaceRow) {
  const mount =
    row.kind === "device" ? (row.mount ?? row.role?.default_mount) : ""
  return mount && mount !== "floor" ? mountPatch({}, mount) : {}
}

/** A new tile linked to the row's object - no tile type: it draws in the
 * object's role colour and icon. */
export function linkedTile(
  row: PlaceRow,
  rect: { x: number; y: number; width: number; height: number },
  id: string,
  display: "icon" | "photo",
  z = 0
): FloorPlanTile {
  const now = new Date().toISOString()
  return {
    id,
    ...rect,
    tile_type: null,
    role_type: null,
    orientation: 0,
    label: "",
    color: "",
    status: "",
    link_kind: row.kind,
    linked: {
      kind: row.kind,
      id: row.id,
      name: row.name,
      route: `${ROUTES[row.kind]}${row.id}`,
      room: row.room,
      role: row.role ? { icon: "", ...row.role } : null,
      size_mm: row.size_mm ?? null,
      reach_mm: row.reach_mm ?? null,
      ...(row.kind === "device" ? { camera: row.camera ?? null } : {}),
    },
    fov_deg: null,
    fov_distance: null,
    fov_direction: null,
    fov_anchor: "",
    fov_ptz: false,
    display,
    z,
    ...defaultMounting(row),
    photo: row.photo,
    created_at: now,
    updated_at: now,
  }
}

/**
 * Where each row goes when dropped at `at` (cells). On a grid plan the first
 * takes the cell under the drop - or the next free place to its right - and
 * the rest follow along the row (wrapping), never onto another tile; racks
 * and cabinets stand side by side with their fronts in line and room for the
 * cable managers between them. On a free plan they stand side by side from the drop point, the first centred
 * on it. Rows with no room left are left out.
 */
export function placementRects(
  rows: PlaceRow[],
  at: Pt,
  plan: Pick<
    FloorPlan,
    "layout_mode" | "cell_mm" | "grid_width" | "grid_height"
  >,
  tiles: FloorPlanTile[]
): {
  row: PlaceRow
  x: number
  y: number
  width: number
  height: number
  display: "icon" | "photo"
}[] {
  const out: ReturnType<typeof placementRects> = []
  /** What a new rack reaches past its tile, before and after it. */
  const reachOf = (row: PlaceRow): Pt => {
    const rect = { x: 0, y: 0, ...placedSize(row, plan) }
    const t = linkedTile(row, rect, "new", "icon")
    const past = reachStrips(t, plan)
    return [
      past.find((s) => s.x < 0)?.width ?? 0,
      past.find((s) => s.x > 0)?.width ?? 0,
    ]
  }
  if (plan.layout_mode === "free") {
    let x: number | null = null
    for (const row of rows) {
      const size = placedSize(row, plan)
      const reach = reachOf(row)
      const left = x === null ? at[0] - size.width / 2 : x + reach[0]
      const nx = Math.max(0, Math.min(plan.grid_width - size.width, left))
      const ny = Math.max(
        0,
        Math.min(plan.grid_height - size.height, at[1] - size.height / 2)
      )
      out.push({ row, x: r3(nx), y: r3(ny), ...size })
      x = nx + size.width + reach[1] + 0.25
    }
    return out
  }
  // The floor taken: for a rack what the managers of the others reach over
  // too, for the rest their tiles.
  const taken = [...tiles]
  const floor = tiles.map((t) => withReach(t, plan))
  const sizes = rows.map((row) => placedSize(row, plan))
  // The cell row it scans, and where it is along it. Racks take their line
  // (`y`) from the rack they come to stand beside.
  let cy = Math.max(
    0,
    Math.min(
      Math.floor(plan.grid_height - (sizes.at(0)?.height ?? 1)),
      Math.floor(at[1])
    )
  )
  let y = cy
  let x = Math.max(0, Math.min(plan.grid_width - 1, Math.floor(at[0])))
  // Row by row from the drop, at most a few thousand places: a 2048-cell
  // plan has millions, and a crowded drop spot never scans them all.
  const cells = Math.min(plan.grid_width * plan.grid_height, DROP_SCAN_CELLS)
  for (const [i, row] of rows.entries()) {
    const { width, height } = sizes[i]
    const racks = row.kind !== "device"
    // One that hangs goes over what stands, never onto another hanging one.
    const hangs = defaultMounting(row)
    const [before, after] = racks ? reachOf(row) : [0, 0]
    const grown = (rect: { x: number; y: number }) => ({
      x: rect.x - before,
      y: rect.y,
      width: width + before + after,
      height,
    })
    const clash = (rect: Parameters<typeof tilesCollide>[0]) =>
      isMounted(hangs)
        ? taken.find((t) => isMounted(t) && tilesCollide(rect, t))
        : findCollision(racks ? floor : taken, racks ? grown(rect) : rect)
    let found = false
    for (let n = 0; n < cells && !found; n++) {
      // Only racks and cabinets stand off the cells.
      if (!racks) {
        x = Math.ceil(r3(x) - 0.005)
        y = cy
      }
      if (x + width > plan.grid_width + 0.005) {
        x = 0
        cy += 1
        if (cy + height > plan.grid_height) cy = 0
        y = cy
      }
      const rect = { x: r3(x), y: r3(y), width, height }
      if (rect.y + height > plan.grid_height + 0.005) {
        x = plan.grid_width
        continue
      }
      const hit = clash(rect)
      if (hit) {
        x = hit.x + hit.width + before
        if (
          racks &&
          isRackTile(hit) &&
          hit.orientation === 0 &&
          Math.abs(hit.y - cy) < 1
        )
          y = hit.y
        continue
      }
      out.push({ row, ...rect, display: "icon" })
      const stands = {
        ...rect,
        ...hangs,
        orientation: 0,
        linked: { kind: row.kind },
        id: `taken-${out.length}`,
      } as FloorPlanTile
      taken.push(stands)
      floor.push({ ...stands, ...grown(rect) })
      x = rect.x + width
      found = true
    }
    if (!found) break
  }
  return out
}

/** Where a tile already on the floor goes when its row is dropped at `at`
 * (cells): its own size, centred on the drop on a free plan, from the cell
 * under it on a grid - inside the plan, a rack beside the one it meets. Null when that lands on another
 * tile. */
export function droppedRect(
  tile: FloorPlanTile,
  at: Pt,
  plan: Pick<
    FloorPlan,
    "layout_mode" | "cell_mm" | "grid_width" | "grid_height"
  >,
  tiles: FloorPlanTile[]
): { x: number; y: number } | null {
  const clamp = (v: number, size: number, max: number) =>
    Math.max(0, Math.min(max - size, v))
  if (plan.layout_mode === "free") {
    return {
      x: r3(clamp(at[0] - tile.width / 2, tile.width, plan.grid_width)),
      y: r3(clamp(at[1] - tile.height / 2, tile.height, plan.grid_height)),
    }
  }
  const rect = {
    x: clamp(Math.floor(at[0]), tile.width, plan.grid_width),
    y: clamp(Math.floor(at[1]), tile.height, plan.grid_height),
    width: tile.width,
    height: tile.height,
  }
  // A device keeps to whole cells where the edge pulls it back.
  if (!isRackTile(tile)) {
    rect.x = Math.floor(rect.x)
    rect.y = Math.floor(rect.y)
  }
  const hit = isMounted(tile) ? null : findCollision(tiles, rect, tile.id)
  const here = { x: r3(rect.x), y: r3(rect.y) }
  const rack = isRackTile(tile)
  // Two racks whose managers would meet stand apart where there is room.
  const tight =
    rack &&
    !!findCollision(
      tiles.map((t) => withReach(t, plan)),
      withReach({ ...tile, ...rect }, plan),
      tile.id
    )
  if (!hit && !tight) return here
  const beside = rack ? snapToRack(tile, rect, tiles, 1, plan) : null
  const to = beside && { ...rect, x: beside.x, y: beside.y }
  return to &&
    to.x >= 0 &&
    to.y >= 0 &&
    to.x + to.width <= plan.grid_width &&
    to.y + to.height <= plan.grid_height &&
    !findCollision(tiles, to, tile.id)
    ? { x: to.x, y: to.y }
    : hit
      ? null
      : here
}

/** Placed objects whose tile stands in a room's area while the object
 * names another room (or none), grouped by that area's room: the "Set room
 * to X?" prompt. Never applied by itself. */
export function roomPrompts(
  tiles: FloorPlanTile[],
  shapes: PlanShape[]
): {
  room: FloorPlanRoomRef
  objects: { kind: string; id: string; name: string }[]
}[] {
  const byRoom = new Map<
    string,
    {
      room: FloorPlanRoomRef
      objects: { kind: string; id: string; name: string }[]
    }
  >()
  for (const t of tiles) {
    const l = shownLink(t.linked)
    if (
      !l ||
      !(l.kind === "device" || l.kind === "rack" || l.kind === "cabinet")
    )
      continue
    const area = roomAreaAt(shapes, [t.x + t.width / 2, t.y + t.height / 2])
    if (!area?.room || l.room?.id === area.room.id) continue
    const entry = byRoom.get(area.room.id) ?? { room: area.room, objects: [] }
    entry.objects.push({ kind: l.kind, id: l.id, name: l.name })
    byRoom.set(area.room.id, entry)
  }
  return [...byRoom.values()]
}
