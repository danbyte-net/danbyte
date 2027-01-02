import { useCallback, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  FloorPlan,
  FloorPlanTray,
  FloorPlanTrayWritePayload,
  FloorPlanWallOpening,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

import { followTrays } from "./mounting"
import { viaQuery } from "./snapshot"
import { areaName } from "./shapes"
import type { AreaShape, PlanShape, Pt } from "./shapes"
import {
  areaFromRing,
  areaOutline,
  areasFollowingWalls,
  doorFromDrag,
  fitOpenings,
  flipDoor,
  isClosedRun,
  joinRuns,
  linkedWallLabel,
  outlineIsRing,
  outlineShift,
  outlineWalls,
  rebuildWalls,
  rectsOverlap,
  runsMatch,
  segLength,
  splitRun,
  structureLists,
  translatePoints,
  wallRing,
  wallsFollowingArea,
} from "./structure"
import type {
  RaisedRow,
  RunRow,
  StructShape,
  TrayRow,
  WallRing,
  WallRow,
} from "./structure"
import {
  cellBox,
  outlineContains,
  raisedOutline,
  signedArea,
} from "./raised-floor-shape"
import { floorPlanContentsKey } from "./use-floor-plan-data"
import type { PlanEditState } from "./use-plan-edit-state"
import { isTemp, tempId } from "./use-tile-edits"

/** Where the thickness a wall was last given is kept, in this browser. */
const THICKNESS_KEY = "floorplan:wall-thickness"

/** The thickness the next new wall gets: the one last set on a wall here,
 * else none (the standard 100 mm). */
export function lastWallThickness(): number | null {
  try {
    const v = Number(window.localStorage.getItem(THICKNESS_KEY))
    return Number.isFinite(v) && v >= 20 && v <= 2000 ? v : null
  } catch {
    return null
  }
}

export function rememberWallThickness(mm: number | null) {
  try {
    if (mm == null) window.localStorage.removeItem(THICKNESS_KEY)
    else window.localStorage.setItem(THICKNESS_KEY, String(mm))
  } catch {
    // Storage blocked: the next wall takes the standard thickness.
  }
}

const now = () => new Date().toISOString()

/** Walls just made from areas, linked to them unless the toolbar's choice
 * says otherwise: each wall with its area. */
export interface WallLinkChoice {
  pairs: { wallId: string; areaId: string }[]
  /** The area's name, or null for walls round several areas. */
  name: string | null
}

/** Rebuilding an area's linked walls would drop these doors: the walls'
 * labels and the doors' numbers, asked before anything changes. */
export interface WallUpdateDrops {
  areaId: string
  doors: string[]
}

const isArea = (s: PlanShape | undefined): s is AreaShape => s?.kind === "area"

/** A new wall in the draft, from its points. */
export function newWall(points: Pt[], extra: Partial<WallRow> = {}): WallRow {
  return {
    part: "wall",
    id: tempId(),
    label: "",
    points,
    height_mm: null,
    thickness_mm: lastWallThickness(),
    color: "",
    openings: [],
    created_at: now(),
    updated_at: "",
    ...extra,
  }
}

/** Structure edits - raised floors, walls (with their doors) and trays - on
 * the editor's draft, like tiles: each one an undo step, all written by
 * Save. A tray's cables are the exception: they are written at once. */
export function useStructureEdits({
  id,
  plan,
  ed,
  onVersion,
}: {
  id: string
  plan: FloorPlan | undefined
  ed: PlanEditState
  /** A row was written outside the draft: the version its edits are now
   * based on. */
  onVersion?: (rowId: string, version: string) => void
}) {
  const qc = useQueryClient()
  const via = viaQuery(plan)
  const {
    structure,
    areaArmed,
    setAreaArmed,
    setSelectedAreaId,
    setSelectedWallId,
    setDoorArmed,
    setSelectedDoor,
    setSelectedTrayId,
    setStructSel,
    setDrawPoints,
    setNamingPoints,
    mode,
  } = ed
  // The link choice after "Add walls around this", and the doors an
  // "Update walls" would drop, waiting for a yes.
  const [linkChoice, setLinkChoice] = useState<WallLinkChoice | null>(null)
  const [updateDrops, setUpdateDrops] = useState<WallUpdateDrops | null>(null)
  const applyDraft = ed.draft.apply
  const grid = plan
    ? { w: plan.grid_width, h: plan.grid_height }
    : { w: 0, h: 0 }

  /** Rows changed, made and removed together - one undo step. An area
   * whose linked walls changed follows them in the same step (see
   * {@link areasFollowingWalls}). */
  const commit = useCallback(
    ({
      update = [],
      create = [],
      remove = [],
    }: {
      update?: StructShape[]
      create?: StructShape[]
      remove?: string[]
    }) => {
      const byId = new Map(update.map((r) => [r.id, r]))
      const gone = new Set(remove)
      applyDraft((d) => {
        const linkedArea = (r: StructShape | undefined) =>
          r?.part === "wall" && r.source_area ? [r.source_area] : []
        // The areas whose walls this touches: before and after the edit.
        const areaIds = new Set<string>([
          ...d.structure
            .filter((r) => byId.has(r.id) || gone.has(r.id))
            .flatMap(linkedArea),
          ...[...update, ...create].flatMap(linkedArea),
        ])
        const rows = [
          ...d.structure
            .filter((r) => !gone.has(r.id))
            .map((r) => byId.get(r.id) ?? r),
          ...create,
        ]
        const synced = areasFollowingWalls(d.shapes, rows, areaIds)
        const dirty = new Set(d.dirty)
        for (const r of [...update, ...create]) dirty.add(r.id)
        for (const x of synced.changed) dirty.add(x)
        for (const x of gone) dirty.delete(x)
        // What hangs on a tray goes with it (mounting.ts).
        const hung = plan
          ? followTrays(
              d.tiles,
              {
                ceilingMm: plan.ceiling_mm,
                trays: structureLists(d.structure).trays,
                areas: structureLists(d.structure).raised,
              },
              structureLists(rows).trays,
              plan,
              // A run cut in two, or two joined: the piece they are on.
              structureLists([...create, ...(gone.size ? update : [])]).trays
            )
          : null
        for (const x of hung?.keys() ?? []) dirty.add(x)
        const tiles = hung?.size
          ? d.tiles.map((t) => hung.get(t.id) ?? t)
          : d.tiles
        let deleted = d.deleted
        const saved = d.structure.filter((r) => gone.has(r.id) && !isTemp(r.id))
        if (saved.length) {
          const next = new Set(d.deleted)
          for (const r of saved) next.add(`${r.part}:${r.id}`)
          deleted = next
        }
        return {
          ...d,
          tiles,
          structure: rows,
          shapes: synced.shapes,
          dirty,
          deleted,
        }
      })
    },
    [applyDraft, plan]
  )

  const find = useCallback(
    (rowId: string) => structure.find((r) => r.id === rowId),
    [structure]
  )
  /** One row patched. */
  const change = useCallback(
    (rowId: string, patch: Partial<StructShape>) => {
      const row = find(rowId)
      if (!row) return
      commit({ update: [{ ...row, ...patch } as StructShape] })
    },
    [find, commit]
  )
  const remove = useCallback(
    (rowId: string) => commit({ remove: [rowId] }),
    [commit]
  )

  // ── Raised floors ──────────────────────────────────────────────────────
  const raisedFits = (
    rowId: string | null,
    rect: { x: number; y: number; width: number; height: number }
  ) =>
    !structureLists(structure).raised.some(
      (r) => r.id !== rowId && rectsOverlap(r, rect)
    )
  const patchArea = (areaId: string, body: Partial<RaisedRow>) => {
    const row = find(areaId)
    if (row?.part !== "raised_floor") return
    const next = { ...row, ...body }
    if (!raisedFits(areaId, next)) {
      toast.error("Raised floors must not overlap.")
      return
    }
    change(areaId, body)
  }
  const deleteArea = (areaId: string) => {
    remove(areaId)
    setSelectedAreaId(null)
  }
  /** Structure mode: a completed drag-rect becomes a raised-floor area. */
  const createAreaAt = (rect: {
    x: number
    y: number
    w: number
    h: number
  }) => {
    if (areaArmed !== "rect" || !plan) return
    const row: RaisedRow = {
      part: "raised_floor",
      id: tempId(),
      x: rect.x,
      y: rect.y,
      width: rect.w,
      height: rect.h,
      points: [],
      plenum_mm: 300,
      label: "",
      color: "",
      created_at: now(),
      updated_at: "",
    }
    if (!raisedFits(null, row)) {
      toast.error("Raised floors must not overlap.")
      return
    }
    commit({ create: [row] })
    setSelectedAreaId(row.id)
    setAreaArmed(false)
  }
  /** A polygon raised floor from its outline (cell units), kept on the
   * plan. `replace`: raised floors standing mostly inside it go in the
   * same step - a pad pieced together from strips becomes the one
   * polygon - and lend it their depth, colour and name. */
  const newRaisedPolygon = (
    outline: readonly Pt[],
    { replace = false, label = "" }: { replace?: boolean; label?: string } = {}
  ): RaisedRow | null => {
    if (!plan) return null
    const r = (v: number) => Math.round(v * 1000) / 1000
    const points = outline.map(
      ([x, y]) =>
        [
          r(Math.min(Math.max(x, 0), plan.grid_width)),
          r(Math.min(Math.max(y, 0), plan.grid_height)),
        ] as [number, number]
    )
    if (points.length < 3 || Math.abs(signedArea(points)) < 1e-3) return null
    const others = structureLists(structure).raised
    const under = replace
      ? others.filter((o) => {
          const ring = raisedOutline(o)
          const cx = ring.reduce((s, p) => s + p[0], 0) / ring.length
          const cy = ring.reduce((s, p) => s + p[1], 0) / ring.length
          return outlineContains(points, [cx, cy])
        })
      : []
    const first = under.at(0)
    const row: RaisedRow = {
      part: "raised_floor",
      id: tempId(),
      ...cellBox(points),
      points,
      plenum_mm: first?.plenum_mm ?? 300,
      label: label || first?.label || "",
      color: first?.color ?? "",
      created_at: now(),
      updated_at: "",
    }
    const gone = new Set(under.map((o) => o.id))
    if (others.some((o) => !gone.has(o.id) && rectsOverlap(o, row))) {
      toast.error("Raised floors must not overlap.")
      return null
    }
    commit({ create: [row], remove: [...gone] })
    setSelectedAreaId(row.id)
    if (gone.size)
      toast.success(
        `Replaced ${gone.size} raised floor${gone.size === 1 ? "" : "s"} under it.`
      )
    return row
  }
  /** Structure mode: a closed polygon becomes a raised floor. */
  const createRaisedPolygon = (outline: readonly Pt[]) => {
    if (areaArmed !== "polygon") return
    if (newRaisedPolygon(outline)) setAreaArmed(false)
  }
  /** An area's outline as a raised floor ("Raised floor from this area"). */
  const raisedFromArea = (areaId: string) => {
    const area = ed.shapes.find(
      (s): s is AreaShape => s.kind === "area" && s.id === areaId
    )
    if (!area) return
    newRaisedPolygon(areaOutline(area), {
      replace: true,
      label: areaName(area) || "",
    })
  }

  // ── Walls and doors ────────────────────────────────────────────────────
  const wallOf = (wallId: string): WallRow | null => {
    const w = find(wallId)
    return w?.part === "wall" ? w : null
  }
  const patchWall = (wallId: string, body: Partial<WallRow>) => {
    const w = wallOf(wallId)
    if (!w) return
    // Points moved under the doors: each stays inside its segment.
    const openings =
      body.points && !body.openings
        ? fitOpenings(body.points, w.openings)
        : body.openings
    if ("thickness_mm" in body) rememberWallThickness(body.thickness_mm ?? null)
    change(wallId, openings ? { ...body, openings } : body)
  }
  const deleteWall = (wallId: string) => {
    remove(wallId)
    setSelectedWallId(null)
    setSelectedDoor(null)
  }
  const createWall = (points: Pt[]) => {
    const w = newWall(points)
    commit({ create: [w] })
    setSelectedWallId(w.id)
    return w
  }
  /** A door dragged (or clicked) along segment `seg` from `t0` to `t1`
   * cells. */
  const addDoor = (wallId: string, seg: number, t0: number, t1: number) => {
    const w = wallOf(wallId)
    if (!w || !plan) return
    const span = doorFromDrag(w.points, w.openings, seg, t0, t1, plan.cell_mm)
    if (!span) {
      toast.error("No room for a door there.")
      return
    }
    const door: FloorPlanWallOpening = {
      seg,
      ...span,
      height_mm: null,
      hinge: "start",
      side: "left",
    }
    const openings = [...w.openings, door].sort(
      (a, b) => a.seg - b.seg || a.from - b.from
    )
    change(wallId, { openings })
    setDoorArmed(false)
    setSelectedWallId(wallId)
    setSelectedDoor({ wallId, index: openings.indexOf(door) })
  }
  /** "Add door here": a door of the standard width at `at` cells. */
  const placeDoor = (wallId: string, seg: number, at: number) =>
    addDoor(wallId, seg, at, at)
  const changeDoor = (
    wallId: string,
    index: number,
    door: FloorPlanWallOpening
  ) => {
    const w = wallOf(wallId)
    if (!w || !w.openings[index]) return
    change(wallId, {
      openings: w.openings.map((o, i) => (i === index ? door : o)),
    })
  }
  const flipDoorAt = (wallId: string, index: number) => {
    const o = wallOf(wallId)?.openings[index]
    if (o) changeDoor(wallId, index, flipDoor(o))
  }
  const deleteDoor = (wallId: string, index: number) => {
    const w = wallOf(wallId)
    if (!w) return
    change(wallId, { openings: w.openings.filter((_, i) => i !== index) })
    setSelectedDoor(null)
  }

  /** Walls round areas (rectangles at any turn, polygons): one per unbroken
   * stretch of outline, exactly on it, joined at the corners, leaving out
   * what a wall already runs along - one undo step. Each is named after its
   * area and linked to it; the toolbar then offers to keep the link.
   * `extra` are areas made in the same step, not in the draft yet (Detect
   * outline's Accept + walls); `appendLink` adds the walls to the link
   * choice already on offer instead of replacing it. */
  const wallsAroundAreas = (
    areaIds: string[],
    {
      extra = [],
      appendLink = false,
    }: { extra?: AreaShape[]; appendLink?: boolean } = {}
  ) => {
    if (!plan) return
    const areas = [
      ...ed.shapes.filter(
        (s): s is AreaShape =>
          s.kind === "area" &&
          areaIds.includes(s.id) &&
          !extra.some((x) => x.id === s.id)
      ),
      ...extra.filter((x) => areaIds.includes(x.id)),
    ]
    const runs = outlineWalls(
      areas.map(areaOutline),
      structureLists(structure).walls,
      grid
    )
    if (!runs.length) {
      toast.info("Walls already run all the way round.")
      return
    }
    const made = runs.map((r) => {
      const area = areas[r.outline]
      const mine = runs.filter((x) => x.outline === r.outline)
      return newWall(r.points, {
        label: linkedWallLabel(areaName(area), mine.indexOf(r), mine.length),
        source_area: area.id,
      })
    })
    commit({ create: made })
    setSelectedWallId(made[0].id)
    const pairs = made.map((w) => ({ wallId: w.id, areaId: w.source_area! }))
    setLinkChoice((prev) =>
      appendLink && prev
        ? { pairs: [...prev.pairs, ...pairs], name: null }
        : {
            pairs,
            name: areas.length === 1 ? areaName(areas[0]) || "Area" : null,
          }
    )
    toast.success(
      made.length === 1 ? "Added a wall" : `Added ${made.length} walls`
    )
  }

  /** The walls linked to an area, in the draft. */
  const linkedTo = (areaId: string) =>
    structureLists(structure).walls.filter((w) => w.source_area === areaId)

  /** The link choice answered: the walls just made linked to their areas,
   * or not. */
  const setLinked = (on: boolean) => {
    if (!linkChoice) return
    const byWall = new Map(linkChoice.pairs.map((p) => [p.wallId, p.areaId]))
    const update = structureLists(structure)
      .walls.filter(
        (w) =>
          byWall.has(w.id) &&
          (w.source_area ?? null) !== (on ? byWall.get(w.id)! : null)
      )
      .map((w) => ({ ...w, source_area: on ? byWall.get(w.id)! : null }))
    if (update.length) commit({ update })
  }

  /** Walls no longer linked to their area (they stay where they are). */
  const unlinkWalls = (wallIds: string[]) => {
    const ids = new Set(wallIds)
    const update = structureLists(structure)
      .walls.filter((w) => ids.has(w.id) && w.source_area)
      .map((w) => ({ ...w, source_area: null }))
    if (update.length) commit({ update })
  }

  /**
   * An area about to take `patch`: when that only moves it, its linked
   * walls (and their doors) move with it; when it reshapes or turns it,
   * walls that ran along the old outline are rebuilt along the new one
   * (see `wallsFollowingArea`) - in the same step as the area, read from
   * the draft itself so a drag never runs ahead of it.
   */
  const followArea = (areaId: string, patch: Partial<PlanShape>) => {
    ed.draft.apply((d) => {
      const before = d.shapes.find((s) => s.id === areaId)
      if (!isArea(before)) return d
      const was = areaOutline(before)
      const after = areaOutline({ ...before, ...patch } as AreaShape)
      const shift = outlineShift(was, after)
      const moved: string[] = []
      let next: StructShape[]
      if (shift) {
        next = d.structure.map((r) => {
          if (r.part !== "wall" || r.source_area !== areaId) return r
          moved.push(r.id)
          return {
            ...r,
            points: translatePoints(r.points, shift[0], shift[1], grid),
          }
        })
      } else {
        const { walls } = structureLists(d.structure)
        const rebuilt = wallsFollowingArea(
          was,
          after,
          walls.filter((w) => w.source_area === areaId),
          walls.filter((w) => w.source_area !== areaId),
          grid
        )
        if (!rebuilt) return d
        const byId = new Map(rebuilt.map((w) => [w.id, w]))
        next = d.structure.map((r) => {
          const w = byId.get(r.id)
          if (!w) return r
          moved.push(r.id)
          return w
        })
      }
      if (!moved.length) return d
      const dirty = new Set(d.dirty)
      for (const x of moved) dirty.add(x)
      return { ...d, structure: next, dirty }
    })
  }

  /** The runs an area's linked walls would be rebuilt to, along its
   * outline as it is now; null when it has none. */
  const rebuildOf = (areaId: string) => {
    const area = ed.shapes.find((s) => s.id === areaId)
    const linked = linkedTo(areaId)
    if (!isArea(area) || !linked.length) return null
    const ids = new Set(linked.map((w) => w.id))
    const others = structureLists(structure).walls.filter((w) => !ids.has(w.id))
    const runs = outlineWalls([areaOutline(area)], others, grid).map(
      (r) => r.points
    )
    return { area, linked, runs }
  }

  /** Whether an area's linked walls no longer follow its outline (it was
   * reshaped or turned, or a wall was edited by hand). */
  const wallsOffOutline = (areaId: string) => {
    const r = rebuildOf(areaId)
    return !!r && !runsMatch(r.linked, r.runs)
  }

  /**
   * "Update walls": an area's linked walls rebuilt along its outline - the
   * same walls (their labels, heights, colours), new points, each door at
   * its place along its stretch. When doors would no longer fit they are
   * listed (`updateDrops`) and nothing changes until `force`.
   */
  const updateLinkedWalls = (areaId: string, force = false) => {
    const r = rebuildOf(areaId)
    if (!r) return
    const { area, linked, runs } = r
    const { openings, dropped } = rebuildWalls(linked, runs)
    if (dropped.length && !force) {
      setUpdateDrops({
        areaId,
        doors: dropped.map(
          (d) => `${linked[d.wall].label || "Wall"}: door ${d.index + 1}`
        ),
      })
      return
    }
    setUpdateDrops(null)
    const name = areaName(area)
    const update = linked.slice(0, runs.length).map((w, i) => ({
      ...w,
      points: runs[i],
      openings: openings[i],
    }))
    const create = runs.slice(linked.length).map((points, k) =>
      newWall(points, {
        label: linkedWallLabel(name, linked.length + k, runs.length),
        source_area: area.id,
        height_mm: linked[0].height_mm,
        thickness_mm: linked[0].thickness_mm ?? null,
        material: linked[0].material ?? null,
        color: linked[0].color,
      })
    )
    commit({
      update,
      create,
      remove: linked.slice(runs.length).map((w) => w.id),
    })
  }

  /** The outline an area's linked walls draw, or why they draw none; null
   * when it has no linked walls or already follows them. */
  const areaFromWalls = (areaId: string): WallRing | null => {
    const area = ed.shapes.find((s) => s.id === areaId)
    const linked = linkedTo(areaId)
    if (!isArea(area) || !linked.length) return null
    const r = wallRing(linked)
    if ("ring" in r && outlineIsRing(areaOutline(area), r.ring)) return null
    return r
  }

  /**
   * "Update area": the area's outline rebuilt from its linked walls, joined
   * end to end into one ring - one undo step. The walls and their doors
   * stay as they are.
   */
  const updateAreaFromWalls = (areaId: string) => {
    const r = areaFromWalls(areaId)
    const area = ed.shapes.find((s) => s.id === areaId)
    if (!r || !("ring" in r) || !isArea(area)) return
    const patch = areaFromRing(area, r.ring)
    ed.draft.apply((d) => ({
      ...d,
      shapes: d.shapes.map((s) =>
        s.id === areaId ? ({ ...s, ...patch } as PlanShape) : s
      ),
      dirty: new Set(d.dirty).add(areaId),
    }))
  }

  /** An area being deleted: its linked walls deleted with it, or kept and
   * unlinked - in the same step as the area's delete the caller makes. */
  const settleAreaWalls = (areaId: string, walls: "delete" | "keep") => {
    const linked = linkedTo(areaId)
    if (!linked.length) return
    if (walls === "delete") commit({ remove: linked.map((w) => w.id) })
    else unlinkWalls(linked.map((w) => w.id))
  }

  // ── Trays ─────────────────────────────────────────────────────────────
  const createTray = (payload: FloorPlanTrayWritePayload) => {
    const row: TrayRow = {
      part: "tray",
      id: tempId(),
      name: payload.name ?? "",
      kind: payload.kind ?? "",
      color: payload.color ?? "",
      points: payload.points ?? [],
      level: payload.level ?? "overhead",
      elevation_mm: payload.elevation_mm ?? null,
      capacity: payload.capacity ?? null,
      width_mm: payload.width_mm ?? null,
      side_height_mm: payload.side_height_mm ?? null,
      tray_type: payload.tray_type ?? null,
      description: payload.description ?? "",
      cables: [],
      hidden_cable_count: 0,
      created_at: now(),
      updated_at: "",
    }
    commit({ create: [row] })
    setSelectedTrayId(row.id)
  }
  const patchTray = (trayId: string, patch: FloorPlanTrayWritePayload) => {
    const { cable_ids: cableIds, ...rest } = patch
    if (cableIds) {
      patchCables.mutate({ trayId, cableIds })
      return
    }
    change(trayId, rest)
  }
  const deleteTray = (trayId: string) => {
    const n = ed.tiles.filter(
      (t) => t.mount === "tray" && t.mount_tray === trayId
    ).length
    remove(trayId)
    if (n)
      toast.info(
        `${n} ${n === 1 ? "device" : "devices"} on it now ${n === 1 ? "hangs" : "hang"} from the ceiling at the same height.`
      )
    setSelectedTrayId(null)
  }
  // A tray's cables are written at once: the cable side keeps its own
  // rules (who may change which cable), and a route reads them.
  const patchCables = useMutation({
    mutationFn: ({
      trayId,
      cableIds,
    }: {
      trayId: string
      cableIds: string[]
    }) =>
      api<FloorPlanTray>(`/api/floor-plan-trays/${trayId}/${via}`, {
        method: "PATCH",
        body: JSON.stringify({ cable_ids: cableIds }),
      }),
    onSuccess: (tray) => {
      onVersion?.(tray.id, tray.updated_at)
      qc.invalidateQueries({ queryKey: floorPlanContentsKey(id) })
      qc.invalidateQueries({ queryKey: ["floor-plan-cable-paths", id] })
    },
    onError: (err) => apiErrorToast(err),
  })

  // ── Runs: split and join ──────────────────────────────────────────────
  /** A wall or tray cut in two at `t` cells along segment `seg`. */
  const splitAt = (rowId: string, seg: number, t: number) => {
    const row = find(rowId)
    if (!row || row.part === "raised_floor") return
    const parts = splitRun(
      row.points,
      row.part === "wall" ? row.openings : [],
      seg,
      t,
      grid
    )
    if (!parts) {
      toast.error(
        row.part === "wall"
          ? "Split a wall between its doors, not at an end."
          : "Split a tray between its ends."
      )
      return
    }
    const first = { ...row, points: parts.a.points }
    const second = {
      ...row,
      id: tempId(),
      updated_at: "",
      points: parts.b.points,
    }
    if (first.part === "wall" && second.part === "wall") {
      first.openings = parts.a.openings
      second.openings = parts.b.openings
    }
    if (second.part === "tray") second.name = `${second.name} 2`.trim()
    commit({ update: [first], create: [second] })
  }
  /** Two walls (or two trays) that touch end to end made one. */
  const join = (aId: string, bId: string) => {
    const a = find(aId)
    const b = find(bId)
    if (!a || !b || a.part !== b.part || a.part === "raised_floor") return
    const ra = a
    const rb = b as RunRow
    const joined = joinRuns(
      { points: ra.points, openings: ra.part === "wall" ? ra.openings : [] },
      { points: rb.points, openings: rb.part === "wall" ? rb.openings : [] }
    )
    if (!joined) {
      toast.error("Only runs that meet end to end join.")
      return
    }
    const merged = { ...ra, points: joined.points }
    if (merged.part === "wall") merged.openings = joined.openings
    if (merged.part === "tray" && rb.part === "tray") {
      const ids = new Set(merged.cables.map((c) => c.id))
      merged.cables = [
        ...merged.cables,
        ...rb.cables.filter((c) => !ids.has(c.id)),
      ]
    }
    commit({ update: [merged], remove: [rb.id] })
    setStructSel(new Set())
    if (merged.part === "wall") setSelectedWallId(merged.id)
    else setSelectedTrayId(merged.id)
  }

  /** A bend put into a wall or tray at `t` cells along segment `seg`. */
  const addBend = (rowId: string, seg: number, t: number) => {
    const row = find(rowId)
    if (!row || row.part === "raised_floor") return
    const parts = splitRun(
      row.points,
      row.part === "wall" ? row.openings : [],
      seg,
      t,
      grid
    )
    if (!parts) return
    const joined = joinRuns(parts.a, parts.b)
    if (!joined) return
    change(rowId, {
      points: joined.points,
      ...(row.part === "wall" ? { openings: joined.openings } : {}),
    })
  }
  /** Point `index` of a wall or tray taken out (a run keeps two); the
   * segments either side become one, their doors on it. */
  const removePoint = (rowId: string, index: number) => {
    const row = find(rowId)
    if (!row || row.part === "raised_floor" || row.points.length <= 2) return
    const last = row.points.length - 1
    // A closed wall's seam is one corner (its first and last point): taken
    // out, the ring closes on the next corner, a triangle at least.
    if (
      row.part === "wall" &&
      (index === 0 || index === last) &&
      isClosedRun(row.points)
    ) {
      if (row.points.length <= 4) return
      const points = [...row.points.slice(1, last), row.points[1]]
      const lastLen = segLength(row.points, last - 1)
      const openings = row.openings.map((o) =>
        o.seg === 0
          ? { ...o, seg: last - 2, from: o.from + lastLen, to: o.to + lastLen }
          : o.seg === last - 1
            ? { ...o, seg: last - 2 }
            : { ...o, seg: o.seg - 1 }
      )
      change(rowId, { points, openings: fitOpenings(points, openings) })
      return
    }
    const points = row.points.filter((_, i) => i !== index)
    if (row.part === "tray") {
      change(rowId, { points })
      return
    }
    const before =
      index > 0
        ? Math.hypot(
            row.points[index][0] - row.points[index - 1][0],
            row.points[index][1] - row.points[index - 1][1]
          )
        : 0
    const openings = row.openings.flatMap((o) => {
      if (index === 0) return o.seg === 0 ? [] : [{ ...o, seg: o.seg - 1 }]
      if (index === row.points.length - 1) return o.seg === index - 1 ? [] : [o]
      if (o.seg < index) return [o]
      if (o.seg === index)
        return [
          { ...o, seg: index - 1, from: o.from + before, to: o.to + before },
        ]
      return [{ ...o, seg: o.seg - 1 }]
    })
    change(rowId, { points, openings: fitOpenings(points, openings) })
  }
  /** A wall, tray or raised floor deleted. */
  const deleteRow = (rowId: string) => {
    const row = find(rowId)
    if (!row) return
    if (row.part === "wall") deleteWall(rowId)
    else if (row.part === "tray") deleteTray(rowId)
    else deleteArea(rowId)
  }

  // ── Drawing a wall or a tray ──────────────────────────────────────────
  const addDrawPoint = useCallback((pt: [number, number]) => {
    setDrawPoints((prev) => {
      const arr = prev ?? []
      // Skip a duplicate of the last vertex (e.g. the extra click a
      // double-click-to-finish produces), so runs don't get zero-length hops.
      const last = arr.length ? arr[arr.length - 1] : null
      if (last && last[0] === pt[0] && last[1] === pt[1]) return arr
      return [...arr, pt]
    })
  }, [])
  // One polyline rig, two products: Cables mode finishes into the tray
  // naming dialog; Structure mode makes the wall at once (its inspector
  // opens on it for the rest).
  const finishDraw = () => {
    const pts = ed.drawPoints
    setDrawPoints(null)
    if (!pts || pts.length < 2) return
    if (mode === "structure") createWall(pts)
    else setNamingPoints(pts)
  }

  return {
    commit,
    change,
    patchArea,
    deleteArea,
    createAreaAt,
    createRaisedPolygon,
    raisedFromArea,
    patchWall,
    deleteWall,
    createWall,
    addDoor,
    placeDoor,
    changeDoor,
    flipDoor: flipDoorAt,
    deleteDoor,
    wallsAroundAreas,
    linkChoice,
    setLinkChoice,
    setLinked,
    linkedTo,
    unlinkWalls,
    followArea,
    wallsOffOutline,
    updateLinkedWalls,
    areaFromWalls,
    updateAreaFromWalls,
    updateDrops,
    setUpdateDrops,
    settleAreaWalls,
    createTray,
    patchTray,
    deleteTray,
    splitAt,
    join,
    addBend,
    removePoint,
    deleteRow,
    addDrawPoint,
    finishDraw,
  }
}

export type StructureEdits = ReturnType<typeof useStructureEdits>
