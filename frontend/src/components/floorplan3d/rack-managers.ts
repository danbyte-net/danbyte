import { PANEL_MM } from "@/lib/faceplate-geometry"
import { EAR_PLATE_MM } from "@/lib/rack-mount"

import { pathwayLoads } from "./way-geometry"
import type { PathwayLoad, ScenePathway, SceneWay } from "./way-geometry"
import { mm, rackBaseM, rackRailPlanesM } from "./world"
import type { ScenePayload, SceneRack } from "./world"

/** An opening of a cable manager, on the part (mm: `x` right of its middle
 * seen from its front, `y` behind the front of its ears, `z` above its
 * bottom; api.rack_pathways manager_passes). */
export interface ManagerPass {
  name: string
  kind: "finger" | "d-ring" | "brush" | "hole"
  at: [number, number, number]
  /** Its size along x, y and z; 0 where it is in no metal. */
  s: [number, number, number]
  /** The way out of it. */
  out: [number, number, number]
  /** The metal's edge radius, and the opening's corner radius. */
  r?: number
  corner?: number
  /** The side it is open to, and the slit there. */
  open?: "front" | "rear" | "top" | "bottom"
  gap?: number
  gap_at?: [number, number, number]
}

/** What a horizontal cable manager is: an accessory type of kind
 * cable-manager (api.scene_geo managers_geo). */
export interface ManagerPart {
  name: string
  u_height: number | null
  model_url: string | null
  /** Its channel: the middle and the size (length, depth, height). */
  run: {
    at: [number, number, number]
    s: [number | null, number, number]
  } | null
  passes: ManagerPass[]
}

/** A horizontal cable manager in a rack's units. */
export interface RackManager {
  /** Its id in the 3D view: unique in the room, never a device's. */
  id: string
  pathway: ScenePathway
  part: ManagerPart | null
  rear: boolean
  /** Its lowest unit from the rack's bottom (0-based) and its height. */
  u: number
  h: number
}

const PREFIX = "manager:"

export const isManagerId = (id: string) => id.startsWith(PREFIX)

/** The rack's horizontal managers, from the bottom up. One that is a device
 * in the rack is left out: the device draws it. */
export function rackManagers(rack: SceneRack): RackManager[] {
  const out: RackManager[] = []
  for (const p of rack.pathways ?? []) {
    if (p.kind !== "horizontal" || p.u_from == null || p.device) continue
    const lo = Math.min(p.u_from, p.u_to ?? p.u_from) - rack.starting_unit
    const h = Math.abs((p.u_to ?? p.u_from) - p.u_from) + 1
    const u = rack.desc_units ? rack.u_height - lo - h : lo
    if (u < 0 || u + h > rack.u_height) continue
    out.push({
      id: `${PREFIX}${rack.id}:${p.key}`,
      pathway: p,
      part: (p.part && rack.managers?.[p.part]) || null,
      rear: p.face === "rear",
      u,
      h,
    })
  }
  return out.sort((a, b) => a.u - b.u || a.id.localeCompare(b.id))
}

/** Where a manager's front stands (rack frame, m): the bottom of its units
 * and the front of its ears, an ear plate ahead of its rail. */
export function managerPlaceM(
  rack: SceneRack,
  m: Pick<RackManager, "u" | "h" | "rear">,
  depthM: number
): { y: number; h: number; z: number } {
  const pitch = mm(PANEL_MM.uPitch)
  const rails = rackRailPlanesM(depthM, rack.look)
  const plate = EAR_PLATE_MM / 1000
  return {
    y: rackBaseM(rack) + m.u * pitch,
    h: m.h * pitch,
    z: m.rear ? rails.rear + plate : rails.front - plate,
  }
}

/** What runs through each manager, by its view id. */
export function managerLoads(
  rack: SceneRack,
  managers: readonly RackManager[]
): Map<string, PathwayLoad<SceneWay>> {
  const byKey = pathwayLoads(
    new Map(managers.map((m) => [m.pathway.key, m.pathway])),
    rack.ways ?? []
  )
  return new Map(
    managers.map((m) => [
      m.id,
      byKey.get(m.pathway.key) ?? { ways: [], share: 0 },
    ])
  )
}

/** How full, of its fill limit. */
export const fullText = (share: number) => `${Math.round(share * 100)} % full`

/** A room's racks share its managers' parts: hand each rack the lot. */
export function shareManagers(scene: ScenePayload): ScenePayload {
  const managers = scene.managers
  if (!managers || !Object.keys(managers).length) return scene
  return {
    ...scene,
    tiles: scene.tiles.map((t) =>
      t.rack ? { ...t, rack: { ...t.rack, managers } } : t
    ),
  }
}
