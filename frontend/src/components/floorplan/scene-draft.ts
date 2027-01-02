import type { FloorPlanTile, FloorPlanTray, RaisedFloorArea } from "@/lib/api"

import type {
  SceneRaisedFloor,
  ScenePayload,
  SceneTile,
  SceneTray,
  SceneWall,
} from "../floorplan3d/world"

import { tileHasFov, tileIsZone } from "./canvas-geometry"
import type { ViewOptions } from "./camera-view"
import { structureLists } from "./structure"
import type { RaisedRow, StructShape, TrayRow, WallRow } from "./structure"

/**
 * The editor's draft laid over the saved room, so the 3D room draws every
 * change as it is made. What the draft does not hold - racks, devices, their
 * models - stays the saved room's; a row nothing changed keeps its object,
 * and a list nothing changed in its array, so the room rebuilds only what
 * moved.
 */

/** `base` with the fields of `patch` that differ; `base` when none do. */
function patched<T extends object>(base: T, patch: Partial<T>): T {
  for (const k of Object.keys(patch) as (keyof T)[]) {
    const [a, b] = [base[k], patch[k]]
    if (a === b || (a == null && b == null)) continue
    if (
      typeof a === "object" &&
      typeof b === "object" &&
      JSON.stringify(a) === JSON.stringify(b)
    )
      continue
    return { ...base, ...patch }
  }
  return base
}

/** The colour the server gives a tile in the room (the scene endpoint). */
const tileColor = (t: FloorPlanTile) =>
  t.tile_type?.color ||
  t.role_type?.color ||
  t.color ||
  (t.tile_type || t.role_type ? "" : (t.linked?.role?.color ?? ""))

function draftTile(t: FloorPlanTile, base: SceneTile | undefined): SceneTile {
  const kind =
    t.linked?.kind === "rack" ||
    t.linked?.kind === "cabinet" ||
    t.linked?.kind === "device"
      ? t.linked.kind
      : "other"
  const linkId = t.linked?.id ?? null
  // Linked to another object since: the saved one's shape is not its.
  const own =
    (base?.rack?.id ?? base?.cabinet?.id ?? base?.device?.id ?? null) === linkId
  const from: SceneTile = base ?? {
    id: t.id,
    x: t.x,
    y: t.y,
    w: t.width,
    h: t.height,
    orientation: t.orientation,
    status: t.status,
    label: t.label,
    kind,
    color: tileColor(t),
    icon: t.linked?.icon,
    is_zone: tileIsZone(t),
    rack: null,
  }
  return patched(from, {
    x: t.x,
    y: t.y,
    w: t.width,
    h: t.height,
    orientation: t.orientation,
    status: t.status,
    label: t.label,
    color: tileColor(t),
    is_zone: tileIsZone(t),
    has_fov: tileHasFov(t),
    type_name: t.tile_type?.name ?? t.role_type?.name ?? "",
    mount: t.mount ?? "floor",
    mount_height_mm: t.mount_height_mm ?? null,
    mount_drop_mm: t.mount_drop_mm ?? null,
    mount_tray: t.mount_tray ?? null,
    mount_side: t.mount_side ?? "under",
    mount_tilt: t.mount_tilt ?? 0,
    aim_pan: t.aim_pan ?? null,
    aim_tilt: t.aim_tilt ?? null,
    aim_roll: t.aim_roll ?? null,
    fov_deg: t.fov_deg,
    fov_distance: t.fov_distance,
    fov_direction: t.fov_direction,
    fov_ptz: t.fov_ptz,
    ...(own || t.linked?.hidden
      ? {}
      : {
          kind,
          rack: null,
          cabinet: null,
          device: null,
          device_name: kind === "device" ? (t.linked?.name ?? "") : "",
        }),
  })
}

const draftTray = (t: TrayRow, base: SceneTray | undefined): SceneTray =>
  patched(
    base ?? {
      id: t.id,
      name: t.name,
      kind: t.kind,
      color: t.color,
      level: t.level,
      elevation_mm: t.elevation_mm,
      points: t.points,
      cable_count: t.cables.length,
    },
    {
      name: t.name,
      kind: t.kind,
      color: t.color,
      level: t.level,
      elevation_mm: t.elevation_mm,
      points: t.points,
    }
  )

const draftWall = (w: WallRow, base: SceneWall | undefined): SceneWall => {
  const row = {
    label: w.label,
    points: w.points,
    height_mm: w.height_mm,
    thickness_mm: w.thickness_mm ?? null,
    material: w.material ?? null,
    color: w.color,
    openings: w.openings,
    exterior: w.exterior ?? false,
  }
  return patched(base ?? { id: w.id, ...row }, row)
}

/** A raised floor as the room reads it. */
export const sceneRaisedOf = (
  r: Omit<RaisedRow, "part">,
  base?: SceneRaisedFloor
): SceneRaisedFloor => {
  const row = {
    x: r.x,
    y: r.y,
    w: r.width,
    h: r.height,
    points: r.points ?? [],
    plenum_mm: r.plenum_mm,
    label: r.label,
    color: r.color,
  }
  return patched(base ?? { id: r.id, ...row }, row)
}

/** What the plan's cameras hang on, as their views read it. */
export const planRoom = (
  ceilingMm: number | undefined,
  trays: readonly FloorPlanTray[] | undefined,
  raised: readonly RaisedFloorArea[] | undefined
): ViewOptions["room"] => ({
  ceilingMm: ceilingMm ?? 3000,
  trays: trays ?? [],
  raised_floors: (raised ?? []).map((r) => sceneRaisedOf(r)),
})

/** Lays a draft over the room: give it the same function every time, as it
 * remembers the rows and lists it made. */
export function sceneDrafter() {
  const rows = new WeakMap<object, { base: unknown; out: unknown }>()
  const lists = new Map<string, unknown[]>()

  function list<R extends { id: string }, S extends { id: string }>(
    name: string,
    drafts: readonly R[],
    saved: S[],
    make: (row: R, base: S | undefined) => S
  ): S[] {
    const byId = new Map(saved.map((s) => [s.id, s]))
    const out = drafts.map((r) => {
      const base = byId.get(r.id)
      const hit = rows.get(r)
      if (hit && hit.base === base) return hit.out as S
      const made = make(r, base)
      rows.set(r, { base, out: made })
      return made
    })
    // The saved order, new rows last: the draft lists them its own way.
    const order = new Map(saved.map((s, i) => [s.id, i]))
    out.sort(
      (a, b) =>
        (order.get(a.id) ?? Infinity) - (order.get(b.id) ?? Infinity) || 0
    )
    const same = (l: readonly unknown[] | undefined) =>
      !!l && l.length === out.length && l.every((v, i) => v === out[i])
    if (same(saved)) return saved
    const last = lists.get(name)
    if (same(last)) return last as S[]
    lists.set(name, out)
    return out
  }

  let last: { key: unknown[]; out: ScenePayload } | null = null
  return (
    saved: ScenePayload,
    tiles: readonly FloorPlanTile[],
    structure: readonly StructShape[],
    /** The draft's walls as drawn (`drawnWalls`), the same ones until they
     * change. */
    walls?: readonly WallRow[]
  ): ScenePayload => {
    const s = structureLists(structure)
    const next = {
      tiles: list("tiles", tiles, saved.tiles, draftTile),
      trays: list("trays", s.trays, saved.trays, draftTray),
      walls: list("walls", walls ?? s.walls, saved.walls ?? NONE, draftWall),
      raised_floors: list(
        "raised",
        s.raised,
        saved.raised_floors ?? NONE,
        sceneRaisedOf
      ),
    }
    const key = [saved, next.tiles, next.trays, next.walls, next.raised_floors]
    if (last && key.every((v, i) => v === last!.key[i])) return last.out
    const same =
      next.tiles === saved.tiles &&
      next.trays === saved.trays &&
      next.walls === (saved.walls ?? NONE) &&
      next.raised_floors === (saved.raised_floors ?? NONE)
    last = { key, out: same ? saved : { ...saved, ...next } }
    return last.out
  }
}

const NONE: never[] = []
