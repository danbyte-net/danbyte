import type { FloorPlanCableEnd, FloorPlanCablePath } from "@/lib/api"

import { SOLO_PLAN, fitBoxView, OBJECT_VIEWS, soloTile } from "./object-view"
import type { ObjectView } from "./object-view"
import { rackFrameM, rackLocal, rackWayExits, squared } from "./way-geometry"
import type { EntryGeo, SceneCord, SceneWayEnd, Vec3 } from "./way-geometry"
import { rackFootprintM } from "./world"
import type { ScenePayload, SceneRack, SceneTile } from "./world"

/**
 * The racks beside a rack in its own 3D view: where they stand, and the
 * cables to them as the runs of a small room. The row is only a picture: it
 * is not where the racks stand, and nothing of it is stored. Three-free and
 * unit-tested.
 */

/** How many racks are shown at first and added each time, and the most
 * (api.scene_geo CONNECTED_RACKS). */
export const RACKS_STEP = 4
export const RACKS_MAX = 24
/** Between two racks of the row (m). */
export const ROW_GAP_M = 0.6
/** The lowest bundle over the tallest rack, and each next one over that (m). */
const OVER_M = 0.3
const LEVEL_M = 0.13
/** The bundles of cables that leave through the floor (m). */
const UNDER_M = -0.2

/** A cable to another rack (api.scene_geo connected_geo): its ends in this
 * rack and in that one. */
export interface ConnectedCable extends Omit<SceneCord, "ends"> {
  ends: (SceneWayEnd & { rack: string })[]
}

export interface ConnectedRack {
  id: string
  name: string
  cable_count: number
  cables: ConnectedCable[]
}

/** `GET /api/racks/{id}/connected/`. */
export interface ConnectedRacksPayload {
  total: number
  racks: ConnectedRack[]
}

/** A rack of the row: its tile, and how many racks stand between it and the
 * page's own. */
export interface Neighbour {
  link: ConnectedRack
  tile: SceneTile
  rank: number
}

/**
 * The connected racks in a row with the page's own, which stays where it is:
 * one to each side in turn, so the ones with the most cables stand nearest.
 * All fronts face the same way, and the gap is between their cable managers
 * where they stand past the racks. A rack added later moves none of the others.
 */
export function placeRow(
  own: SceneRack,
  racks: readonly { link: ConnectedRack; rack: SceneRack }[]
): Neighbour[] {
  // Seen from the front, -x is to the right: the first one goes there.
  const mine = halvesM(own)
  const edge = [mine.right, mine.left]
  return racks.map(({ link, rack }, i) => {
    const side = i % 2
    const { left, right } = halvesM(rack)
    const [near, far] = side === 0 ? [left, right] : [right, left]
    const out = edge[side] + ROW_GAP_M + near
    edge[side] = out + far
    const tile = soloTile(rack.id, { rack })
    const x = side === 0 ? -out : out
    return { link, rank: Math.floor(i / 2), tile: { ...tile, x: tile.x + x } }
  })
}

/** From a rack's middle to its left and its right, its cable managers
 * included (m). */
function halvesM(rack: SceneRack): { left: number; right: number } {
  const half = rackFootprintM(rack).width / 2
  const past = rack.reach_mm
  return {
    left: half + (past?.left_mm ?? 0) / 1000,
    right: half + (past?.right_mm ?? 0) / 1000,
  }
}

/** The middle of a tile across the row (m). */
export const tileX = (t: SceneTile) => t.x + t.w / 2

/** The box round the row, cables and all (m). */
export function rowBox(
  own: SceneRack,
  row: readonly Neighbour[]
): { min: Vec3; max: Vec3 } {
  const all = [
    { rack: own, x: 0 },
    ...row.map((n) => ({ rack: n.tile.rack!, x: tileX(n.tile) })),
  ].map(({ rack, x }) => ({
    x,
    ...rackFootprintM(rack),
    ...halvesM(rack),
  }))
  const depth = Math.max(...all.map((r) => r.depth))
  const top =
    Math.max(...all.map((r) => r.height)) +
    (row.length ? OVER_M + LEVEL_M * Math.max(...row.map((n) => n.rank)) : 0)
  return {
    min: [Math.min(...all.map((r) => r.x - r.right)), 0, -depth / 2],
    max: [Math.max(...all.map((r) => r.x + r.left)), top, depth / 2],
  }
}

/** Where to look at the whole row from, in a view `aspect` wide over high. */
export function rowViewpoint(
  box: ReturnType<typeof rowBox>,
  view: ObjectView,
  aspect: number
) {
  const { yaw, pitch } = OBJECT_VIEWS[view]
  const mid = (box.min[0] + box.max[0]) / 2
  const { dist, target, position } = fitBoxView(
    {
      width: box.max[0] - box.min[0],
      height: box.max[1],
      depth: box.max[2] - box.min[2],
    },
    yaw,
    pitch,
    aspect,
    1.12
  )
  return {
    dist,
    target: [target[0] + mid, target[1], target[2]] as Vec3,
    position: [position[0] + mid, position[1], position[2]] as [
      number,
      number,
      number,
    ],
  }
}

/** The run of a cable between two racks; a cable with several ports at an
 * end has one to each (`cableOf` names the cable). */
export interface RowRun {
  rackId: string
  /** The height and depth its bundle lies at (m). */
  y: number
  z: number
  path: FloorPlanCablePath
}

export const cableOf = (runId: string) => runId.split("#")[0]

/**
 * The row as a room, for the ends of the room's cable runs (cable-trace-3d),
 * and where the bundle to each rack lies: over the racks between, the farther
 * rack's higher. `ways`: a cable with a
 * way through a rack comes out where that says; one that leaves both racks
 * through the floor runs below it.
 */
export function rowRoom(
  own: SceneTile,
  row: readonly Neighbour[],
  ways: boolean
): {
  scene: ScenePayload
  runs: RowRun[]
  exits: Map<string, Map<string, Vec3>>
} {
  const tiles = [own, ...row.map((n) => n.tile)]
  const names = new Map(
    tiles.flatMap((t) => t.rack!.devices.map((d) => [d.id, d.name]))
  )
  const exits = new Map(
    tiles.map((t) => [t.id, ways ? rackWayExits(t.rack!) : new Map()])
  )
  const top = Math.max(...tiles.map((t) => rackFootprintM(t.rack!).height))
  const runs: RowRun[] = []
  const point = (e: SceneWayEnd): FloorPlanCableEnd => ({
    device: e.device,
    port: e.port,
    device_name: names.get(e.device) ?? "",
  })
  for (const { link, tile, rank } of row) {
    const over: FloorPlanCablePath[] = []
    const under: FloorPlanCablePath[] = []
    const depths: number[] = []
    for (const cable of link.cables) {
      const near = cable.ends.filter((e) => e.rack === own.id)
      const far = cable.ends.filter((e) => e.rack === link.id)
      const outs = [near, far].map((ends, i) => {
        const at = exits.get(i ? tile.id : own.id)!
        const key = `${cable.cable_id}|${ends[0]?.end}`
        return { at, key, y: at.get(key)?.[1] as number | undefined }
      })
      const down = outs.every((o) => o.y != null && o.y < 0)
      for (const o of outs) {
        // Down at one end and up at the other: over the top, as the rest.
        if (!down && o.y != null && o.y < 0) o.at.delete(o.key)
        const out = o.at.get(o.key)
        if (out && !down) depths.push(out[2])
      }
      const n = near.length && far.length && Math.max(near.length, far.length)
      for (let i = 0; i < n; i++) {
        const [a, b] = [near, far].map((l) => l[Math.min(i, l.length - 1)])
        const swap = a.end === "B"
        const [p, q] = swap ? [b, a] : [a, b]
        ;(down ? under : over).push({
          id: i ? `${cable.cable_id}#${i}` : cable.cable_id,
          label: cable.label,
          color: cable.color,
          type: cable.type,
          outer_diameter_mm: cable.outer_diameter_mm,
          min_bend_mm: cable.min_bend_mm,
          a_tiles: [p.rack],
          b_tiles: [q.rack],
          a_points: [point(p)],
          b_points: [point(q)],
          tray_ids: [],
        })
      }
    }
    if (!depths.length)
      depths.push(roofZ(own.rack!) ?? 0, roofZ(tile.rack!) ?? 0)
    const z = depths.reduce((s, d) => s + d, 0) / depths.length
    for (const [paths, y] of [
      [over, top + OVER_M + rank * LEVEL_M],
      [under, UNDER_M - rank * LEVEL_M],
    ] as const) {
      for (const path of paths) runs.push({ rackId: link.id, y, z, path })
    }
  }
  const scene = { plan: SOLO_PLAN, tiles, trays: [], as_of: "" }
  return { scene, runs, exits }
}

/** Air between two cables of a bundle (m). */
const BUNDLE_GAP_M = 0.001

/**
 * The cables to one rack as one bundle: each straight up from where it comes
 * out of its rack, across to its place in the bundle, along to the other rack
 * and down the same way. Square runs, so they lie side by side and the
 * corners all turn alike. `a` and `b` end where the cable goes up.
 */
export function bundleRuns<T extends { a: Vec3[]; b: Vec3[]; dia: number }>(
  cables: readonly T[],
  y: number,
  z: number
): { cable: T; points: Vec3[] }[] {
  if (!cables.length) return []
  const pitch = Math.max(...cables.map((c) => c.dia)) + BUNDLE_GAP_M
  const cols = Math.ceil(Math.sqrt(cables.length * 2))
  const up = y < 0 ? -1 : 1
  const last = (l: readonly Vec3[]) => l[l.length - 1]
  const order = [...cables].sort(
    (p, q) => last(p.a)[2] - last(q.a)[2] || last(p.a)[0] - last(q.a)[0]
  )
  return order.map((cable, i) => {
    const at = y + up * Math.floor(i / cols) * pitch
    const deep = z + ((i % cols) - (cols - 1) / 2) * pitch
    const [p, q] = [last(cable.a), last(cable.b)]
    return {
      cable,
      points: squared([
        ...cable.a,
        [p[0], at, p[2]],
        [p[0], at, deep],
        [q[0], at, deep],
        [q[0], at, q[2]],
        ...[...cable.b].reverse(),
      ]),
    }
  })
}

/** How far back the opening in a rack's roof is (rack frame, m). */
function roofZ(rack: SceneRack): number | null {
  const at = (rack.pathways ?? []).flatMap((p) => {
    if (p.kind !== "entry" || p.surface !== "top" || p.subkind === "sealed")
      return []
    const g = p.geo as EntryGeo
    return [rackLocal(rackFrameM(rack).depthM, g.x, g.y, 0)[2]]
  })
  return at.length ? Math.max(...at) : null
}
