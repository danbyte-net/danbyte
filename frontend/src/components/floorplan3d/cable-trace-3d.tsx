import {
  useContext,
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react"
import { useFrame, useThree } from "@react-three/fiber"
import { Line } from "@react-three/drei"
import * as THREE from "three"

import { isCameraMoving } from "./camera-motion"
import { useQuery } from "@tanstack/react-query"

import { api, type FloorPlanCableEnd, type FloorPlanCablePath } from "@/lib/api"
import { findPortMarker, normalizePortName } from "@/lib/faceplate-geometry"
import { routeCable, type Pt } from "@/components/floorplan/cable-route"

import {
  cordLead,
  endSignature,
  roundCorners,
  bendMm,
  jacketCount,
  runCable,
} from "@/lib/cord-run"
import type { CordEnd } from "@/lib/cord-run"
import { fibreColor, fibreGrade } from "@/lib/fibre-colours"

import { useCordEnds } from "./cord-ends"
import type { JacketsProfile } from "./jacket-geometry"
import { findModelPort, floorModelPortLocal } from "./device-model-ports"

import {
  cabinetBoxM,
  cableLane,
  cableRadiusM,
  cellToWorld,
  tileWorldPose,
  deviceBoxM,
  filletPath,
  floorBoxAsRackBox,
  floorDeviceBoxM,
  floorTopM,
  freeAirRideY,
  offsetPolyline,
  portLocalM,
  rackOpeningM,
  effectiveMount,
  sideStripBoxM,
  stripPortLocalM,
  syntheticPortMarkers,
  rackFootprintM,
  trayElevationM,
  TRAY_H_M,
  TRAY_RAIL_T_M,
  TRAY_W_M,
  trayRideY,
} from "./world"
import type { SceneDevice, SceneRack, ScenePayload, SceneTile } from "./world"
import { BEND_BY_DIA, layDiameterM, layTrays, mediumOf } from "./tray-lay"
import type { CableLay, RoomLay, TrayCable } from "./tray-lay"
import {
  GUESS_OPACITY,
  GUESS_WIDTH,
  MergedCables,
  thinPoints,
} from "./cable-tubes-3d"
import type { CableTube } from "./cable-tubes-3d"
import { isMounted, nearestOn } from "../floorplan/mounting"
import { mountedLead } from "./mount-cable"
import { rackWayExits } from "./way-geometry"
import { CableWaysContext } from "./cable-ways-3d"
import { useDrawnLoops } from "./natural-cables"
import type { TracePart } from "./trace-path"
import { useTracedCables } from "./trace-store"
import type { TraceStore } from "./trace-store"

/** Fallback tint for cables with no recorded colour. */
const CABLE_FALLBACK = "#64748b"

// ─── Shared run geometry ─────────────────────────────────────────────────────

interface DeviceSite {
  tile: SceneTile
  devIndex: number
  /** The device stands on the floor (``tile.device``), not in a rack. */
  floor?: boolean
}

/** deviceId → its rack tile + device, or the tile it stands on, for
 * port-anchored endpoints. */
function deviceSites(scene: ScenePayload): Map<string, DeviceSite> {
  const map = new Map<string, DeviceSite>()
  for (const tile of scene.tiles) {
    // A floor device anchors on its box, or - 0U gear too - on the ports
    // mapped onto its model.
    if (
      tile.device &&
      (isMounted(tile) ||
        floorDeviceBoxM(tile.device) ||
        (tile.device.model && tile.device.model_ports))
    )
      map.set(tile.device.id, { tile, devIndex: -1, floor: true })
    if (!tile.rack) continue
    tile.rack.devices.forEach((d, i) => map.set(d.id, { tile, devIndex: i }))
  }
  return map
}

/**
 * A port on a rack-unit device standing on the floor: on its box's port
 * side - the marker's spot when the photo marks it, else the middle of the
 * panel it is likely on - out a short stub, then straight up from there to
 * wherever the run rides. Same `portLocalM` the racked box uses, on the box
 * the room draws.
 */
function floorEndRun(
  scene: ScenePayload,
  tile: SceneTile,
  point: { port: string }
): EndRun | null {
  const dev = tile.device
  if (!dev) return null
  if (isMounted(tile)) return mountedEndRun(scene, tile, point.port)
  const mapped = modelPortEndRun(scene, tile, point)
  if (mapped) return mapped
  const size = floorDeviceBoxM(dev)
  if (!size) return null
  const box = floorBoxAsRackBox(size, floorTopM(scene, tile))
  const find = (panel: "front" | "rear") =>
    findPortMarker(
      dev.image_ports?.[panel] ?? [],
      point.port,
      dev.vc_position ?? null
    )
  const onFront = find("front")
  const m = onFront ?? find("rear")
  const synth = m
    ? undefined
    : syntheticPortMarkers(dev).find(
        (s) => normalizePortName(s.name) === normalizePortName(point.port)
      )
  const rear = synth ? true : onFront ? false : m != null || dev.is_full_depth
  const [lx, ly, lz] = portLocalM(box, m ?? synth ?? { x: 0.5, y: 0.5 }, rear)
  const outZ = rear ? 0.06 : -0.06
  const world = (x: number, y: number, z: number): Vec3 =>
    worldOf(scene, tile, x, y, z)
  return {
    entry: [world(lx, ly, lz), world(lx, ly, lz + outZ)],
    railAt: (y) => world(lx, y, lz + outZ),
    rear,
    anchored: Boolean(m ?? synth),
    local: { tile, x: lx, y: ly, z: lz, stubZ: lz + outZ, chanX: lx },
  }
}

/** A device on a wall, the ceiling or a tray (mount-cable.ts): its lead
 * runs along the pole, when it hangs on one. */
function mountedEndRun(
  scene: ScenePayload,
  tile: SceneTile,
  port: string | null
): EndRun | null {
  const lead = mountedLead(scene, tile, port)
  if (!lead) return null
  const [x, y, z] = localOf(scene, tile, lead.entry[0])
  const next = localOf(scene, tile, lead.entry[1] ?? lead.entry[0])
  return {
    entry: lead.entry,
    railAt: (ry) => [lead.rail.x, ry, lead.rail.z],
    rear: true,
    anchored: lead.anchored,
    away: lead.away,
    local: { tile, x, y, z, stubZ: next[2], chanX: x },
  }
}

/**
 * A port mapped onto a floor device's 3D model: the cable leaves the exact
 * spot on the model, out a short stub along the surface's normal, then
 * straight up (or down to the floor) from there to wherever the run rides.
 */
function modelPortEndRun(
  scene: ScenePayload,
  tile: SceneTile,
  point: { port: string }
): EndRun | null {
  const dev = tile.device
  const port = dev ? findModelPort(dev, point.port) : undefined
  const local = dev && port ? floorModelPortLocal(scene, tile, dev, port) : null
  if (!local) return null
  const floorY = floorTopM(scene, tile)
  const [lx, ly0, lz] = local.at
  const ly = floorY + ly0
  const [nx, ny, nz] = local.normal
  const sx = lx + nx * MODEL_STUB_M
  const sy = ly + ny * MODEL_STUB_M
  const sz = lz + nz * MODEL_STUB_M
  const world = (x: number, y: number, z: number): Vec3 =>
    worldOf(scene, tile, x, y, z)
  return {
    entry: [world(lx, ly, lz), world(sx, sy, sz)],
    railAt: (y) => world(sx, y, sz),
    rear: nz > 0,
    anchored: true,
    local: { tile, x: lx, y: ly, z: lz, stubZ: sz, chanX: sx },
  }
}

/** How far a lead leaves a model port along its normal before it turns. */
const MODEL_STUB_M = 0.05

type Vec3 = [number, number, number]

/**
 * How a cable LEAVES one end: out of the port quad, a short stub off the
 * face, then a sideways sweep - clear of the faceplates, at stub depth - to
 * the cabinet's NEAREST front corner, where the riser runs like a vertical
 * cable manager hugging the rack edge. (History: v1 jogged across the
 * faceplate AT the face plane and sliced panels; v2 dropped straight down
 * in front of the port and curtained every faceplate below it. The corner
 * channel is how an installer actually dresses a lead.) `entry` is ordered
 * port → stub → corner; `railAt(y)` continues the riser in that column.
 */
interface EndRun {
  entry: Vec3[]
  railAt: (y: number) => Vec3
  /** Which face the lead exits - true = rear. Two same-face ends on one rack
   * patch directly; opposite faces must wrap the side, not cut through. */
  rear: boolean
  /** False when no marker matched the port and the lead is anchored on the
   * panel's centre - the card says so, rather than the run looking wrong. */
  anchored: boolean
  /** A hanging device's: level, away from its pole or edge (mount-cable). */
  away?: Pt
  /** Rack-LOCAL anchor + tile, so a same-rack run can be routed in local
   * coords (rotation-safe) and transformed once. `chanX` is this end's side
   * channel; `stubZ` is the depth the lead exits to. */
  local: {
    tile: SceneTile
    x: number
    y: number
    z: number
    stubZ: number
    chanX: number
  }
}

/** X-ray cables sit above the ghosts/glass but under the active trace. */
const XRAY_CABLE_ORDER = 5

/** Rack-local (x, y, z) → world, applying the tile's centre and orientation.
 * Same transform RackMesh puts on its group. */
function worldOf(
  scene: ScenePayload,
  tile: SceneTile,
  x: number,
  y: number,
  z: number
): Vec3 {
  const {
    centre: [cx, cz],
    rotY: th,
  } = tileWorldPose(scene.plan, tile)
  return [
    cx + x * Math.cos(th) + z * Math.sin(th),
    y,
    cz - x * Math.sin(th) + z * Math.cos(th),
  ]
}

/** World → rack-local (x, y, z): the inverse of `worldOf`. */
function localOf(scene: ScenePayload, tile: SceneTile, p: Vec3): Vec3 {
  const {
    centre: [cx, cz],
    rotY: th,
  } = tileWorldPose(scene.plan, tile)
  const dx = p[0] - cx
  const dz = p[2] - cz
  return [
    dx * Math.cos(th) - dz * Math.sin(th),
    p[1],
    dx * Math.sin(th) + dz * Math.cos(th),
  ]
}

/**
 * An end whose port has a cord drawn in it (port-plugs, cord-ends): the
 * run starts at the cord's `cable` empty and leaves along its +Z, then
 * carries on as the end did - to the rack's corner channel, or straight
 * up or down from the lead on the floor.
 */
function withCord(scene: ScenePayload, end: EndRun, cord: CordEnd): EndRun {
  const [at, lead] = cordLead(cord)
  const tile = end.local.tile
  const la = localOf(scene, tile, at)
  const ls = localOf(scene, tile, lead)
  const rest = end.entry.slice(2)
  return {
    ...end,
    entry: [at, lead, ...rest],
    railAt: rest.length ? end.railAt : (y) => [lead[0], y, lead[2]],
    anchored: true,
    local: { ...end.local, x: la[0], y: la[1], z: la[2], stubZ: ls[2] },
  }
}

/** The cords drawn in the room, by device and port name. */
export interface CordLookup {
  get: (deviceId: string, port: string) => CordEnd | null
}

/** A port on a racked device in its rack's own frame (m): the port, the
 * end of the short stub out of its face, which way it faces (rear: the
 * rack's +Z side), whether a marker anchored it, and the corner lane x the
 * room's runs rise in. Null when the device has no place in the rack. */
export interface PortLocal {
  p: Vec3
  stub: Vec3
  rear: boolean
  anchored: boolean
  chanX: number
  /** A side-mounted 0U strip's outlet (a PDU). */
  strip: boolean
}

export function portLocal(
  rack: SceneRack,
  dev: SceneDevice,
  portName: string
): PortLocal | null {
  const { width, depth } = rackFootprintM(rack)

  // ── Side-mounted 0U strip (a vertical PDU). No U, so deviceBoxM geometry
  // would be nonsense - anchor on the STRIP instead, at the SAME spot
  // SideStripMesh draws that port's clickable quad (stripPortLocalM is the
  // one layout both consume). Before this, every power cable in the room
  // resolved to null and simply was not drawn.
  if (dev.position == null) {
    const mount = effectiveMount(rack, dev)
    if (!mount) return null
    const strip = sideStripBoxM(rack, dev, width, depth)
    const q = stripPortLocalM(strip, dev, portName)
    const outward = mount === "side_left" ? -1 : 1
    const chanX = outward * (width / 2 + 0.04)
    // A stub straight out of the outlet, then across to the rail lane.
    const stubX = q.x + q.dir[0] * 0.05
    const stubZ = q.z + q.dir[1] * 0.05
    return {
      p: [q.x, q.y, q.z],
      stub: [stubX, q.y, stubZ],
      rear: q.out === 1,
      anchored: true,
      chanX,
      strip: true,
    }
  }

  // Search BOTH panels. The port's own panel decides where the cable lands,
  // not the face the chassis is bolted to - a front-mounted server has its
  // NICs and PSU inlets on its REAR, which is the whole reason hot aisles are
  // where the cabling lives. Keying this off dev.face sent every run to the
  // cold aisle regardless of where the port physically is.
  //
  // Exact name first, then the shared case/spacing-tolerant normalization:
  // imported photo markers routinely disagree with the live component names
  // by case alone ("Psu 1" vs "PSU 1"), and exact-only matching silently
  // dropped those anchors to the middle of the face. Marker names are
  // rendered with the device's stack position: without it a second stack
  // member's `{position}` ports never matched and landed mid-face.
  const find = (panel: "front" | "rear") =>
    findPortMarker(
      dev.image_ports?.[panel] ?? [],
      portName,
      dev.vc_position ?? null
    )
  const onFront = find("front")
  const m = onFront ?? find("rear")
  // Which of the device's OWN panels we resolved it to. With no marker at all
  // we cannot know, so fall back to the REAR for full-depth gear: that is
  // where a rack server's data and power land. (portLocalM converts the panel
  // to the rack-space side, so rear-mounted gear comes out right too.)
  const portRear = onFront ? false : m != null || dev.is_full_depth
  const box = deviceBoxM(rack, dev, width, depth)
  // A matched marker gives the exact port. Without one, a POWER component
  // still has its synthetic quad - the same row DeviceMesh renders, from the
  // same layout function - so the anchor is a spot you can actually click.
  // Anything else anchors on the middle of the device's panel: not nothing.
  // Returning null here sent the run to a drop at the tile centre, i.e.
  // inside the cabinet, which is why in-rack cables looked like they dived
  // into the middle of the rack and could not be traced.
  const synth = m
    ? undefined
    : syntheticPortMarkers(dev).find(
        (s) => normalizePortName(s.name) === normalizePortName(portName)
      )
  const panelRear = synth ? true : portRear
  const [lx, ly, lz] = portLocalM(
    box,
    m ?? synth ?? { x: 0.5, y: 0.5 },
    panelRear
  )
  // Stub OUT of the face (toward the rack-space side portLocalM resolved the
  // panel to), then sweep sideways at stub depth - clear of every faceplate -
  // to the nearest RAIL edge, and rise there: the corner channel, like a
  // vertical manager bolted to the rail. The channel sits 2 cm outside the
  // rail opening, not outside the cabinet wall: in an 800 mm cabinet the wall
  // is 20 cm past the gear, and a lead dressed out there left the rack in a
  // horseshoe. The riser tucks 3 cm in front of the face, not out in the
  // aisle.
  const outZ = panelRear !== box.mountedRear ? 0.06 : -0.06
  const chanX = (lx >= 0 ? 1 : -1) * (rackOpeningM(rack) / 2 + 0.02)
  return {
    p: [lx, ly, lz],
    stub: [lx, ly, lz + outZ],
    rear: panelRear,
    anchored: Boolean(m ?? synth),
    chanX,
    strip: false,
  }
}

/** Resolve one termination to its port-anchored EndRun, or null. */
function portEndRun(
  scene: ScenePayload,
  sites: Map<string, DeviceSite>,
  point: { device: string; port: string }
): EndRun | null {
  const site = sites.get(point.device)
  if (site?.floor) return floorEndRun(scene, site.tile, point)
  if (!site?.tile.rack) return null
  const { tile } = site
  const rack = tile.rack!
  const dev = rack.devices[site.devIndex]
  const at = portLocal(rack, dev, point.port)
  if (!at) return null
  const world = (x: number, y: number, z: number): Vec3 =>
    worldOf(scene, tile, x, y, z)
  const [lx, ly, lz] = at.p
  const stubZ = at.stub[2]
  if (at.strip) {
    const [sx, , sz] = at.stub
    return {
      entry: [world(lx, ly, lz), world(sx, ly, sz), world(at.chanX, ly, sz)],
      railAt: (y) => world(at.chanX, y, sz),
      rear: at.rear,
      anchored: true,
      local: { tile, x: lx, y: ly, z: lz, stubZ: sz, chanX: at.chanX },
    }
  }
  const chanZ = lz + (stubZ - lz) * 0.5
  return {
    entry: [
      world(lx, ly, lz),
      world(lx, ly, stubZ),
      world(at.chanX, ly, chanZ),
    ],
    railAt: (y) => world(at.chanX, y, chanZ),
    rear: at.rear,
    anchored: at.anchored,
    local: { tile, x: lx, y: ly, z: lz, stubZ, chanX: at.chanX },
  }
}

/**
 * A cable to a device in a DIN-rail cabinet ends on the cabinet: the room
 * draws the enclosure closed, so the run drops onto the middle of its top,
 * as through a gland plate, and each cable keeps its lane across the top so
 * several leads into one box stay apart.
 */
function cabinetEndRun(
  scene: ScenePayload,
  tile: SceneTile,
  across: number
): EndRun | null {
  if (!tile.cabinet) return null
  const { width, height } = cabinetBoxM(tile.cabinet)
  const room = Math.max(0, width / 2 - 0.03)
  const x = Math.max(-room, Math.min(room, across))
  return {
    entry: [worldOf(scene, tile, x, height, 0)],
    railAt: (y) => worldOf(scene, tile, x, y, 0),
    rear: false,
    anchored: true,
    local: { tile, x, y: height, z: 0, stubZ: 0, chanX: x },
  }
}

/** Whether a cable path's end lands on a cabinet tile. */
function cabinetTileOf(
  scene: ScenePayload,
  tileId: string | undefined
): SceneTile | null {
  const t = tileId ? scene.tiles.find((x) => x.id === tileId) : undefined
  return t?.cabinet ? t : null
}

/**
 * A cable's 3D run: port quad → stub off the face → vertical riser in front
 * of the port → the assigned trays (the same 2D route the flat canvas draws)
 * → down the far riser → the far port. Same-rack cables skip the room trip
 * entirely: stub → stub. Ends fall back to a drop at the endpoint tile when
 * the port can't be anchored (no marker / device not placed), and land on
 * the top of a cabinet's box when the device sits in one. Underfloor rides
 * derive their depth from the raised-floor area beneath the run.
 */
export function cableRunPoints(
  scene: ScenePayload,
  sites: Map<string, DeviceSite>,
  cp: FloorPlanCablePath,
  cords?: CordLookup | null,
  exits?: WayExits | null
): Vec3[] | null {
  return cableRun(scene, sites, cp, cords, exits)?.points ?? null
}

/** Where each rack's cable ways leave it (way-geometry rackWayExits), by
 * tile: a run with a way at an end starts there, the rack drawing the rest
 * (cable-ways-3d). Null: the ways are hidden, runs go port to port. */
export type WayExits = ReadonlyMap<string, ReadonlyMap<string, Vec3>>

/** `rackWayExits` of every rack tile in the room. */
export function roomWayExits(
  scene: ScenePayload
): Map<string, Map<string, Vec3>> {
  const out = new Map<string, Map<string, Vec3>>()
  for (const t of scene.tiles) {
    if (!t.rack?.ways?.length) continue
    out.set(t.id, rackWayExits(t.rack))
  }
  return out
}

/** Whether a rack draws this cable between two of its own ports (an AB
 * way), so the room draws none of it. */
function rackDrawsAll(
  scene: ScenePayload,
  tileId: string,
  cableId: string
): boolean {
  const t = scene.tiles.find((x) => x.id === tileId)
  return !!t?.rack?.ways?.some((w) => w.cable_id === cableId && w.end === "AB")
}

/** A cable's run and the cords at its ends (null where none is drawn). */
export interface CableRun {
  points: Vec3[]
  a: CordEnd | null
  b: CordEnd | null
  /** Which way each end's port faces, level in the room (null: the run
   * starts at a way's exit, or a drop with no port). */
  faces?: [[number, number] | null, [number, number] | null]
  /** It lies in a tray, at this diameter (m): its points already turn in
   * arcs, and are drawn as they are. */
  laid?: number
}

/** The way an end's lead leaves its port, level in the room: out of the
 * rack's face its port is on. */
function endFacing(scene: ScenePayload, end: EndRun): [number, number] | null {
  const dz = end.local.stubZ - end.local.z
  if (Math.abs(dz) < 1e-4) return null
  const o = worldOf(scene, end.local.tile, 0, 0, 0)
  const f = worldOf(scene, end.local.tile, 0, 0, Math.sign(dz))
  const h = Math.hypot(f[0] - o[0], f[2] - o[2])
  return h > 1e-9 ? [(f[0] - o[0]) / h, (f[2] - o[2]) / h] : null
}

/** The cords a cable's run would start and end at, without routing it. */
function runCords(
  scene: ScenePayload,
  sites: Map<string, DeviceSite>,
  cp: FloorPlanCablePath,
  cords: CordLookup
): [CordEnd | null, CordEnd | null] {
  const one = (points: FloorPlanCableEnd[]) => {
    for (const p of points) {
      if (p.hidden) continue
      if (portEndRun(scene, sites, p)) return cords.get(p.device, p.port)
    }
    return null
  }
  return [one(cp.a_points), one(cp.b_points)]
}

/** A cable's two ends, each at its port, its way out of the rack, or its
 * tile, and the cords drawn there. */
function endsOf(
  scene: ScenePayload,
  sites: Map<string, DeviceSite>,
  cp: FloorPlanCablePath,
  cords?: CordLookup | null,
  exits?: WayExits | null
): { A: EndRun; B: EndRun; ends: [CordEnd | null, CordEnd | null] } {
  const { plan } = scene
  const endLane = cableLane(cp.id)

  const ends: [CordEnd | null, CordEnd | null] = [null, null]
  const endRun = (
    points: FloorPlanCableEnd[],
    tileId: string,
    side: 0 | 1
  ): EndRun => {
    // A way through this end's rack: the run starts where it leaves the
    // rack (past its roof or floor entry), the rack draws it to the port.
    const out = exits?.get(tileId)?.get(`${cp.id}|${side === 0 ? "A" : "B"}`)
    const wayTile = out ? scene.tiles.find((x) => x.id === tileId) : undefined
    if (out && wayTile) {
      const at = worldOf(scene, wayTile, out[0], out[1], out[2])
      return {
        entry: [at],
        railAt: (y) => worldOf(scene, wayTile, out[0], y, out[2]),
        rear: true,
        anchored: true,
        local: {
          tile: wayTile,
          x: out[0],
          y: out[1],
          z: out[2],
          stubZ: out[2],
          chanX: out[0],
        },
      }
    }
    for (const p of points) {
      if (p.hidden) continue
      const r = portEndRun(scene, sites, p)
      if (!r) continue
      const cord = cords?.get(p.device, p.port) ?? null
      if (!cord) return r
      ends[side] = cord
      return withCord(scene, r, cord)
    }
    const cabinet = cabinetTileOf(scene, tileId)
    const onCabinet = cabinet
      ? cabinetEndRun(scene, cabinet, endLane.across)
      : null
    if (onCabinet) return onCabinet
    // Fallback: a plain drop at the endpoint tile's centre.
    const t = scene.tiles.find((x) => x.id === tileId)
    const hung = t && isMounted(t) ? mountedEndRun(scene, t, null) : null
    if (hung) return { ...hung, anchored: false }
    const y = t?.rack ? rackFootprintM(t.rack).height * 0.7 : 0.8
    const [x, z] = cellToWorld(
      plan,
      t ? t.x + t.w / 2 : 0,
      t ? t.y + t.h / 2 : 0
    )
    return {
      entry: [[x, y, z]],
      railAt: (ry) => [x, ry, z],
      rear: true,
      anchored: false,
      local: { tile: t ?? scene.tiles[0], x: 0, y, z: 0, stubZ: 0, chanX: 0 },
    }
  }

  return {
    A: endRun(cp.a_points, cp.a_tiles[0], 0),
    B: endRun(cp.b_points, cp.b_tiles[0], 1),
    ends,
  }
}

/** `cableRunPoints` with the cords: an end with a cord drawn starts at its
 * `cable` empty, and the corners bend no tighter than its `min_bend_mm`
 * where there is room (lib/cord-run). */
export function cableRun(
  scene: ScenePayload,
  sites: Map<string, DeviceSite>,
  cp: FloorPlanCablePath,
  cords?: CordLookup | null,
  exits?: WayExits | null,
  lay?: RoomLay | null
): CableRun | null {
  const { plan } = scene
  const tileCentre = (tileId: string): Pt | null => {
    const t = scene.tiles.find((x) => x.id === tileId)
    return t ? [t.x + t.w / 2, t.y + t.h / 2] : null
  }
  const a = cp.a_tiles[0] ? tileCentre(cp.a_tiles[0]) : null
  const b = cp.b_tiles[0] ? tileCentre(cp.b_tiles[0]) : null
  if (!a || !b) return null
  // A lead between two devices in one cabinet stays inside its closed box.
  if (cp.a_tiles[0] === cp.b_tiles[0] && cabinetTileOf(scene, cp.a_tiles[0]))
    return null
  // Both ends in one rack along a way: the rack draws it.
  if (
    exits &&
    cp.a_tiles[0] === cp.b_tiles[0] &&
    rackDrawsAll(scene, cp.a_tiles[0], cp.id)
  )
    return null
  const { A, B, ends } = endsOf(scene, sites, cp, cords, exits)
  // The cable's own or its type's smallest bend, else a drawn cord's - the
  // length the cable's label names, else the cord's - at the model's scale.
  const drawn = runCable(ends[0], ends[1])
  const bend = drawn ? bendMm(drawn.cable, cp.label) : null
  const minBend =
    ownBendM(cp) ?? (drawn && bend ? (bend / 1000) * drawn.scale : 0)
  const faces: CableRun["faces"] = [endFacing(scene, A), endFacing(scene, B)]
  const fillet = (pts: Vec3[], r: number): CableRun => ({
    points: minBend > 0 ? roundCorners(pts, minBend, r) : filletPath(pts, r),
    a: ends[0],
    b: ends[1],
    faces,
  })

  // Same rack (or same tile). Three shapes:
  //  · SAME face, CLOSE (a PSU→PDU cord, two ports a U apart): a short
  //    direct patch - port → stub → stub → port.
  //  · SAME face, FAR (a switch's front port to a server five U down): the
  //    direct patch became a diagonal across every faceplate in between, so
  //    it takes the corner channel like an installer would - out, over to
  //    the side, down the rail, back in.
  //  · OPPOSITE faces (front↔rear): a straight hop would spear through the
  //    gear, so wrap the SIDE - port → stub → side corner (front depth) →
  //    same-side corner (rear depth) → stub → port.
  // The side is the one nearer the two ports' midpoint (a tie goes to A's),
  // so a lead never wraps the far edge and then crosses the whole face to
  // reach its port. Every run gets its own small lane offset in the channel
  // (the same stagger the trays use), so ten leads down one rail read as
  // ten leads, not one crossing bundle.
  if (cp.a_tiles[0] === cp.b_tiles[0]) {
    const la = A.local
    const lb = B.local
    const w = (x: number, y: number, z: number) =>
      worldOf(scene, la.tile, x, y, z)
    const lane = cableLane(cp.id)
    const far = Math.abs(la.y - lb.y) > 0.15 || Math.abs(la.x - lb.x) > 0.25
    if (A.rear === B.rear && !far) {
      return fillet(
        [
          w(la.x, la.y, la.z),
          w(la.x, la.y, la.stubZ),
          w(lb.x, lb.y, lb.stubZ),
          w(lb.x, lb.y, lb.z),
        ],
        0.05
      )
    }
    const mid = (la.x + lb.x) / 2
    const sideSign =
      Math.abs(mid) < 1e-6 ? Math.sign(la.chanX) || 1 : Math.sign(mid)
    const side = sideSign * (Math.abs(la.chanX) + Math.abs(lane.across))
    // Riser depth per end: the stub depth plus the lane's lift, pushed
    // outward from that end's face.
    const outA = Math.sign(la.stubZ - la.z) || 1
    const outB = Math.sign(lb.stubZ - lb.z) || 1
    const zA = la.stubZ + outA * lane.lift
    const zB = lb.stubZ + outB * lane.lift
    if (A.rear === B.rear) {
      return fillet(
        [
          w(la.x, la.y, la.z),
          w(la.x, la.y, zA),
          w(side, la.y, zA),
          w(side, lb.y, zA),
          w(lb.x, lb.y, zA),
          w(lb.x, lb.y, lb.z),
        ],
        0.06
      )
    }
    // Opposite faces - built in local coords so a rotated rack can't turn
    // "the side" into a diagonal through the gear.
    return fillet(
      [
        w(la.x, la.y, la.z),
        w(la.x, la.y, zA),
        w(side, la.y, zA),
        w(side, lb.y, zA),
        w(side, lb.y, zB),
        w(lb.x, lb.y, zB),
        w(lb.x, lb.y, lb.z),
      ],
      0.06
    )
  }

  const inTray = lay?.cables.get(cp.id)
  if (inTray)
    return {
      points: laidPoints(scene, inTray, A, B, minBend),
      a: ends[0],
      b: ends[1],
      faces,
      laid: inTray.dia,
    }

  const trays = scene.trays.filter((t) => cp.tray_ids.includes(t.id))
  const areas = scene.raised_floors
  // Trays crossing at different heights do not join, as the server routes.
  const route = routeCable(
    a,
    b,
    trays.map((t) => t.points),
    undefined,
    trays.map((t) => Math.round(trayElevationM(plan, t, areas) * 1000))
  )
  // Ride INSIDE the assigned trays - on the basket floor at their (average)
  // elevation, not on the tray datum, which buried every run in the tin.
  // Straight runs with no tray fly at 2/3 room height so they read as an
  // abstract link. Each cable gets a deterministic LANE across the tray and a
  // small height stagger, so ten runs in one duct render as ten parallel runs
  // rather than one overdrawn line.
  const lane = cableLane(cp.id)
  const rideY = trays.length
    ? trayRideY(
        trays.reduce((s, t) => s + trayElevationM(plan, t, areas), 0) /
          trays.length,
        lane.lift
      )
    : freeAirRideY(scene, lane.lift)

  const rideWorld = offsetPolyline(
    route.map((p) => cellToWorld(plan, p[0], p[1])),
    lane.across
  )
  const pts: Vec3[] = []
  pts.push(...A.entry, A.railAt(rideY)) // leave the A port, rise the corner…
  for (const [x, z] of rideWorld) pts.push([x, rideY, z]) // …ride the lane…
  pts.push(B.railAt(rideY), ...[...B.entry].reverse()) // …drop to the B port.
  // Hard corners become bends - nobody installs cable at 90°.
  return fillet(pts, 0.12)
}

/** The smallest radius the cable or its type says it may bend in (m). */
function ownBendM(cp: FloorPlanCablePath): number | undefined {
  return cp.min_bend_mm ? cp.min_bend_mm / 1000 : undefined
}

/** How a cable's middle rests on the tray's wires. */
const TRAY_SIZE = {
  // Inside the wires of its sides.
  width: TRAY_W_M - 0.008,
  height: TRAY_H_M - TRAY_RAIL_T_M,
  rim: TRAY_H_M - TRAY_RAIL_T_M,
  half: TRAY_W_M / 2 + 0.006,
}

/** The bend every cable takes where a tray turns (m): one for all, so that
 * neighbours stay beside each other round the corner. */
const TRAY_BEND_M = 0.08

/** The line an end goes up or down in, x/z. */
const riserOf = (e: EndRun): Pt => {
  const p = e.railAt(0)
  return [p[0], p[2]]
}

/** Within this of a tray (cells) `routeCable` takes an end for a point on
 * it, and its route has no drop there. */
const AT_TRAY = 0.375

/** The part of a route that lies in the trays, both ends on them. An end
 * right at a tray, as a device hanging from it, is put on it. */
export function trayWay(
  route: readonly Pt[],
  ends: readonly [Pt, Pt],
  trays: readonly (readonly Pt[])[]
): Pt[] {
  const far = (p: Pt, q: Pt) => Math.hypot(p[0] - q[0], p[1] - q[1])
  const from = (way: readonly Pt[], end: Pt): Pt[] => {
    const [first, ...rest] = way
    if (far(first, end) < 1e-6) return rest
    const at = trays
      .map((t) => nearestOn(t, end))
      .reduce((a, h) => (h && (!a || h.d < a.d) ? h : a), null)?.at
    if (!at || far(at, end) > AT_TRAY) return rest
    // `first` is a tray's point near the end: a corner on the way, or one
    // the cable never comes to.
    const next = rest.at(0) ?? at
    return far(first, at) + far(at, next) - far(first, next) < 1e-6
      ? [at, ...rest]
      : [at, ...way]
  }
  if (route.length < 2) return []
  return from(from(route, ends[0]).reverse(), ends[1]).reverse()
}

/**
 * Where every cable of the room lies in its trays (tray-lay). The cords at
 * the ports don't count: they come in one by one as the models load, and
 * the cables must not move for them.
 */
export function layRoom(
  scene: ScenePayload,
  sites: Map<string, DeviceSite>,
  cables: readonly FloorPlanCablePath[],
  exits?: WayExits | null,
  scale = 1
): RoomLay {
  const { plan, trays } = scene
  const heights = trays.map((t) => trayElevationM(plan, t, scene.raised_floors))
  const cell = cellToWorld(plan, 1, 0)[0]
  const ways: TrayCable[] = []
  for (const cp of cables) {
    const mine = trays.flatMap((t, i) =>
      cp.tray_ids.includes(t.id) ? [i] : []
    )
    if (!mine.length || cp.a_tiles[0] === cp.b_tiles[0]) continue
    if (
      ![cp.a_tiles[0], cp.b_tiles[0]].every((id) =>
        scene.tiles.some((t) => t.id === id)
      )
    )
      continue
    const { A, B } = endsOf(scene, sites, cp, null, exits)
    const ends = [A, B].map((e, i) => ({
      at: riserOf(e),
      key: (i ? cp.b_tiles : cp.a_tiles)[0],
    })) as TrayCable["ends"]
    // Trays crossing at different heights do not join, as the server routes.
    const at = ends.map((e) => [e.at[0] / cell, e.at[1] / cell]) as [Pt, Pt]
    const route = routeCable(
      at[0],
      at[1],
      mine.map((i) => trays[i].points),
      undefined,
      mine.map((i) => Math.round(heights[i] * 1000))
    )
    const way = trayWay(
      route,
      at,
      mine.map((i) => trays[i].points)
    ).map((p) => cellToWorld(plan, p[0], p[1]))
    if (!way.length) continue
    if (way.length < 2) way.push(way[0])
    ways.push({
      id: cp.id,
      dia: layDiameterM(cp.type, cp.outer_diameter_mm) * scale,
      bend: ownBendM(cp),
      medium: mediumOf(cp.type),
      way,
      trayIds: cp.tray_ids,
      ends,
    })
  }
  return layTrays(
    trays.map((t, i) => ({
      id: t.id,
      points: t.points.map((p) => cellToWorld(plan, p[0], p[1])),
      floor: heights[i] - TRAY_H_M / 2 + TRAY_RAIL_T_M,
    })),
    ways,
    TRAY_SIZE
  )
}

/** How many cables go down side by side at a rack's corner: more where
 * many do, up to the cabinet's wall. */
const riserCols = (n: number) =>
  Math.max(4, Math.min(9, Math.ceil(Math.sqrt(n))))

/** A run through its trays: out of the port, up the rack, over the tray's
 * side in its turn, along its place, and down again. */
function laidPoints(
  scene: ScenePayload,
  lay: CableLay,
  A: EndRun,
  B: EndRun,
  minBend: number
): Vec3[] {
  const bend = minBend || BEND_BY_DIA * lay.dia
  const lead = (end: EndRun, i: 0 | 1): Vec3[] => {
    const entry = end.entry.map((p) => [...p] as Vec3)
    let shift: Vec3 = [0, 0, 0]
    if (end.away) {
      // Along the pole, or past the device's edge: three beside each other,
      // the next ones outside them.
      const [ax, az] = end.away
      const n = lay.slot[i]
      const side = [0, 1, -1][n % 3] * lay.pitch[i]
      const out = Math.floor(n / 3) * lay.pitch[i]
      shift = [ax * out - az * side, 0, az * out + ax * side]
    } else if (entry.length > 2) {
      // A corner of the rack takes them all: a block of places, not one.
      const { tile, chanX, z, stubZ } = end.local
      const n = lay.slot[i]
      const cols = riserCols(lay.fan[i])
      const o = worldOf(scene, tile, 0, 0, 0)
      const p = worldOf(
        scene,
        tile,
        Math.sign(chanX) * (n % cols) * lay.pitch[i],
        0,
        Math.sign(stubZ - z) * Math.floor(n / cols) * lay.pitch[i]
      )
      shift = [p[0] - o[0], 0, p[2] - o[2]]
    }
    if (end.away || entry.length > 2) {
      const last = entry[entry.length - 1]
      entry[entry.length - 1] = [
        last[0] + shift[0],
        last[1],
        last[2] + shift[2],
      ]
    }
    const from = entry[entry.length - 1][1]
    const [over, side, down] = lay.exits[i]
    const riser = (y: number): Vec3 => {
      const p = end.railAt(y)
      return [p[0] + shift[0], y, p[2] + shift[2]]
    }
    if (from > over[1]) {
      // Up from a tray under the floor: clear of the others first.
      const y = Math.min(from, over[1] + 0.1)
      return [...entry, riser(y), over]
    }
    const rack = end.local.tile.rack
    const roof = rack && entry.length > 2 ? rackFootprintM(rack).height : from
    // Above the rack and what goes in there, below the tray. A hanging
    // device's goes along its pole all the way to there.
    const y = Math.max(
      from,
      end.away ? down[1] : Math.min(roof + 0.03, down[1])
    )
    return [
      ...entry,
      riser(y),
      [down[0], Math.max(down[1], y), down[2]],
      side,
      over,
    ]
  }
  const ride = lay.ride
  // Each end is rounded with the cable's own bend up to half way to the
  // next corner, the corners between with the tray's.
  const mid = (a: Vec3, b: Vec3): Vec3 => [
    (a[0] + b[0]) / 2,
    (a[1] + b[1]) / 2,
    (a[2] + b[2]) / 2,
  ]
  const m = ride.length - 1
  const m1 = mid(ride[0], ride[1])
  const m2 = mid(ride[m - 1], ride[m])
  const head = roundCorners([...lead(A, 0), ride[0], m1], bend)
  const tail = roundCorners([...lead(B, 1), ride[m], m2], bend).reverse()
  const inner =
    m > 1 ? roundCorners([m1, ...ride.slice(1, m), m2], TRAY_BEND_M) : [m1]
  return [
    ...head.slice(0, -1),
    ...inner.slice(0, m > 1 ? -1 : undefined),
    ...(m > 1 ? tail : tail.slice(1)),
  ]
}

/** Whether each end of ``cp`` anchored on a port marker (A, B). An end that
 * did not is drawn at its panel's centre; the cable card says so. An end on
 * a cabinet's tile lands on the cabinet, where it belongs. */
/** The box round a cable's 3D run, for the camera to frame (Find, the
 * cable panel); null when the run cannot be drawn here. */
export function cableRunBox(
  scene: ScenePayload,
  cp: FloorPlanCablePath
): { min: Vec3; max: Vec3 } | null {
  const pts = cableRunPoints(scene, deviceSites(scene), cp)
  if (!pts?.length) return null
  const min: Vec3 = [Infinity, Infinity, Infinity]
  const max: Vec3 = [-Infinity, -Infinity, -Infinity]
  for (const p of pts)
    for (let i = 0; i < 3; i++) {
      min[i] = Math.min(min[i], p[i])
      max[i] = Math.max(max[i], p[i])
    }
  return { min, max }
}

export function cableEndsAnchored(
  scene: ScenePayload,
  cp: FloorPlanCablePath
): [boolean, boolean] {
  const sites = deviceSites(scene)
  const one = (points: FloorPlanCableEnd[], tileId: string | undefined) => {
    for (const p of points) {
      if (p.hidden) continue
      const r = portEndRun(scene, sites, p)
      if (r) return r.anchored
    }
    return cabinetTileOf(scene, tileId) !== null
  }
  return [one(cp.a_points, cp.a_tiles[0]), one(cp.b_points, cp.b_tiles[0])]
}

/** Shared cable-paths fetch - same endpoint + query key as the 2D canvas. */
export function useCablePaths(planId: string) {
  return useQuery({
    queryKey: ["floor-plan-cable-paths", planId],
    queryFn: () =>
      api<{ cables: FloorPlanCablePath[] }>(
        `/api/floor-plans/${planId}/cable-paths/`
      ),
    staleTime: 60_000,
  })
}

// ─── The traced cables' runs ─────────────────────────────────────────────────

/**
 * The traced cables' runs through the room while the cable layer is off
 * (the View menu's Cables): each is put in the view's trace
 * (trace-highlight), which draws it. With the layer on, it puts them.
 */
export function CableTrace3D({
  planId,
  scene,
  scale = 1,
  exits = null,
}: {
  planId: string
  scene: ScenePayload
  scale?: number
  exits?: WayExits | null
}) {
  const store = useContext(CableWaysContext)?.trace ?? null
  const traced = useTracedCables(store)
  const paths = useCablePaths(planId)
  const sites = useMemo(() => deviceSites(scene), [scene])
  const cords = useCordEnds()
  const version = useCordVersion(cords)
  // The places come from all the cables, so a traced one keeps its own.
  const any = traced.size > 0
  const lay = useMemo(
    () =>
      any
        ? layRoom(scene, sites, paths.data?.cables ?? [], exits, scale)
        : null,
    [any, scene, sites, paths.data, exits, scale]
  )
  const runs = useMemo(() => {
    const out: { cp: FloorPlanCablePath; run: CableRun }[] = []
    for (const cp of paths.data?.cables ?? []) {
      if (!traced.has(cp.id)) continue
      const run = cableRun(scene, sites, cp, cords, exits, lay)
      if (run) out.push({ cp, run })
    }
    return out
    // `version` stands for what `cords` holds.
  }, [paths.data, traced, scene, sites, cords, version, exits, lay])
  usePutTraced(store, traced, runs, scale)
  return null
}

/** Put the traced runs among `runs` in the view's trace (dropped again
 * when they change or the trace moves on). */
function usePutTraced(
  store: TraceStore | null,
  traced: ReadonlySet<string>,
  runs: readonly { cp: FloorPlanCablePath; run: CableRun }[],
  scale: number
) {
  useEffect(() => {
    if (!store || !traced.size) return
    const keys: string[] = []
    for (const { cp, run } of runs) {
      if (!traced.has(cp.id)) continue
      const part = runTracePart(cp, run, scale)
      store.put(part)
      keys.push(part.key)
    }
    return () => keys.forEach((k) => store.drop(k))
  }, [store, traced, runs, scale])
}

/** A run's points on the smooth curve its tube takes, 2 cm apart. */
export function smoothPoints(run: readonly Vec3[]): Vec3[] {
  const v = run.map((p) => new THREE.Vector3(p[0], p[1], p[2]))
  let len = 0
  for (let i = 0; i < v.length - 1; i++) len += v[i].distanceTo(v[i + 1])
  const path = new THREE.CatmullRomCurve3(v, false, "centripetal")
  const segments = Math.min(1200, Math.max(48, Math.round(len / 0.02)))
  return path.getSpacedPoints(segments).map((p) => [p.x, p.y, p.z] as Vec3)
}

/** A room run as the trace draws it: along the same smooth curve its tube
 * takes, A to B, at the cable's width (its cord's jackets side by side
 * where a cord is drawn). */
export function runTracePart(
  cp: Pick<
    FloorPlanCablePath,
    "id" | "type" | "outer_diameter_mm" | "a_points" | "b_points"
  >,
  run: CableRun,
  scale = 1
): TracePart {
  const points = run.laid ? run.points : smoothPoints(run.points)
  const { radius: r, pitch, count } = runJacket(cp, run, scale)
  const radius = r + (pitch * (count - 1)) / 2
  const label = (ends: FloorPlanCableEnd[]) => {
    for (const e of ends)
      if (!e.hidden) return `${e.device_name ?? ""} · ${e.port}`
    return undefined
  }
  return {
    key: `run:${cp.id}`,
    cableId: cp.id,
    points,
    radius,
    rank: 1,
    aLabel: label(cp.a_points),
    bLabel: label(cp.b_points),
    aFace: run.faces?.[0] ?? null,
    bFace: run.faces?.[1] ?? null,
  }
}

// ─── All-cables layer ────────────────────────────────────────────────────────

/**
 * Every cable on the plan, drawn port-to-port through its trays - the room's
 * physical cabling at a glance. Hover brightens; click selects (the scene
 * shows the cable card). A traced cable's run goes to the view's trace
 * (trace-highlight), which draws it; the rest ghost while there is one.
 */
export function CablesLayer({
  planId,
  scene,
  xray = false,
  scale = 1,
  look = "auto",
  selectedId,
  onSelect,
  skip,
  exits = null,
  dimOthers = false,
}: {
  planId: string
  scene: ScenePayload
  /** X-ray shell mode: cables draw through racks - seeing the runs is the
   * point of opening the room up. Solid/cutaway keep physical occlusion. */
  xray?: boolean
  /** Jacket multiplier from the View menu - 1 is life size. */
  scale?: number
  /** "tubes": real tubes, shaded like the room, whatever the count.
   * "lines": the screen-space line renderer for every run - constant width
   * at any distance, flat solid colour. "auto": tubes up to TUBE_LIMIT,
   * lines past it (the motion cull keeps orbiting smooth either way). */
  look?: "auto" | "tubes" | "lines"
  selectedId: string | null
  onSelect: (cableId: string) => void
  /** Cables another layer draws (a switch stack's, stack-scene). */
  skip?: ReadonlySet<string>
  /** Where the racks' cable ways leave them (`roomWayExits`): runs with a
   * way start there. Null: port to port. */
  exits?: WayExits | null
  /** A cable way is picked (cable-ways-3d): the other runs ghost. */
  dimOthers?: boolean
}) {
  const store = useContext(CableWaysContext)?.trace ?? null
  const traced = useTracedCables(store)
  const paths = useCablePaths(planId)
  const sites = useMemo(() => deviceSites(scene), [scene])
  const cords = useCordEnds()
  const version = useCordVersion(cords)
  const lay = useMemo(
    () => layRoom(scene, sites, paths.data?.cables ?? [], exits, scale),
    [scene, sites, paths.data, exits, scale]
  )
  // Each run is kept while the cords at its ends are the same, so a cord
  // appearing on one device re-routes only that device's runs - and their
  // tubes, keyed on the points, are the only ones rebuilt.
  const cache = useRef<{
    base: unknown[]
    runs: Map<string, { sig: string; run: CableRun | null }>
  }>({ base: [], runs: new Map() })
  const runs = useMemo(() => {
    const base = [paths.data, scene, sites, cords, exits, lay]
    if (base.some((b, i) => b !== cache.current.base[i]))
      cache.current = { base, runs: new Map() }
    const kept = cache.current.runs
    const cables = paths.data?.cables ?? []
    const out: { cp: FloorPlanCablePath; run: CableRun }[] = []
    for (const cp of cables) {
      if (skip?.has(cp.id)) continue
      const [a, b] = cords ? runCords(scene, sites, cp, cords) : [null, null]
      const sig = `${endSignature(a)}\u0000${endSignature(b)}`
      let hit = kept.get(cp.id)
      if (!hit || hit.sig !== sig) {
        hit = { sig, run: cableRun(scene, sites, cp, cords, exits, lay) }
        kept.set(cp.id, hit)
      }
      if (hit.run) out.push({ cp, run: hit.run })
    }
    return out
    // `version` stands for what `cords` holds.
  }, [paths.data, scene, sites, cords, version, skip, exits, lay])

  // Each run is its own Line2/tube draw call, so a big hall is well over a
  // thousand per frame - the dominant cost while orbiting. Hide the bulk layer
  // WHILE THE CAMERA MOVES (large plans only) and show it again on settle: you
  // can't read an individual cable mid-orbit anyway. group.visible skips the
  // draw without unmounting, so there's nothing to rebuild when it returns.
  // The selected/traced run is exempt - it stays up so a trace never blinks.
  const group = useRef<THREE.Group>(null)
  const shown = useRef(true)
  const invalidate = useThree((s) => s.invalidate)
  const tubes = look !== "lines"
  // A near rack draws its short patches itself, hanging (cable-loops-3d).
  // Deferred: a hall's racks get theirs one after another, and the loops
  // fade in meanwhile.
  const loops = useDeferredValue(useDrawnLoops())
  const rest = useMemo(
    () => (loops.size ? runs.filter(({ cp }) => !loops.has(cp.id)) : runs),
    [runs, loops]
  )
  const cull = !tubes && rest.length > MOTION_CULL_LIMIT
  // Kept per run, so that one cord coming in builds one tube again.
  const made = useRef(
    new WeakMap<CableRun, { scale: number; tube: CableTube }>()
  )
  const cableTubes = useMemo(
    () =>
      tubes
        ? rest.map(({ cp, run }) => {
            const has = made.current.get(run)
            if (has?.scale === scale) return has.tube
            const tube = runTube(cp, run, scale)
            made.current.set(run, { scale, tube })
            return tube
          })
        : [],
    [tubes, rest, scale]
  )
  const [sure, guesses] = useMemo(() => {
    const guessed = new Set(
      rest.flatMap(({ cp, run }) => (isGuess(cp, run) ? [cp.id] : []))
    )
    return [
      cableTubes.filter((t) => !guessed.has(t.cableId)),
      cableTubes.filter((t) => guessed.has(t.cableId)),
    ]
  }, [rest, cableTubes])
  const hidden = useMemo(
    () => new Set([...traced, ...(selectedId ? [selectedId] : [])]),
    [traced, selectedId]
  )
  usePutTraced(store, traced, rest, scale)
  // While a cable is traced, everything else steps back.
  const dim = dimOthers || traced.size > 0
  useFrame(() => {
    if (!cull) return
    const want = !isCameraMoving()
    if (want !== shown.current && group.current) {
      shown.current = want
      group.current.visible = want
      invalidate()
    }
  })

  return (
    <>
      {tubes && (
        <MergedCables
          tubes={sure}
          bundles={lay.bundles}
          hidden={hidden}
          xray={xray}
          dim={dim ? DIM_OPACITY : null}
          order={xray ? XRAY_CABLE_ORDER : 0}
          onSelect={onSelect}
        />
      )}
      {tubes && guesses.length > 0 && (
        <MergedCables
          tubes={guesses}
          guess
          hidden={hidden}
          xray={xray}
          dim={dim ? DIM_OPACITY : null}
          order={xray ? XRAY_CABLE_ORDER : 0}
          onSelect={onSelect}
        />
      )}
      <group ref={group}>
        {!tubes &&
          rest.map(({ cp, run }) =>
            hidden.has(cp.id) ? null : (
              <CableLine
                key={cp.id}
                points={run.points}
                color={runColor(cp, run)}
                scale={scale}
                xray={xray}
                dim={dim}
                guess={isGuess(cp, run)}
                onClick={() => onSelect(cp.id)}
              />
            )
          )}
      </group>
    </>
  )
}

/** The other runs while a cable is traced or its way picked. */
const DIM_OPACITY = 0.15

/** Above this run count, lines hide while the camera moves - each line is
 * its own draw call. */
const MOTION_CULL_LIMIT = 300

/** A run's cross-section from the cord at its ends (lib/cord-run): a round
 * jacket, or a zip cord's two jackets or a ribbon's `count` at their
 * pitch, all at life size times the View menu's scale. */
export type RunProfile =
  { kind: "round"; radius: number } | ({ kind: "jackets" } & JacketsProfile)

export function runProfile(
  run: CableRun,
  scale = 1,
  outer?: number | null
): RunProfile | null {
  const drawn = runCable(run.a, run.b, outer)
  if (!drawn) return null
  const k = (drawn.scale * scale) / 1000
  const radius = (drawn.cable.jacket_mm / 2) * k
  const count = jacketCount(drawn.cable)
  if (count === 1) return { kind: "round", radius }
  return {
    kind: "jackets",
    radius,
    count,
    pitch: (drawn.cable.pitch_mm ?? drawn.cable.jacket_mm) * k,
    startUp: run.a?.y ?? null,
    endUp: run.b?.y ?? null,
  }
}

/** The jackets a run is drawn with (m). In a tray it is as thick as its
 * place there, whatever the cord at its port. */
function runJacket(
  cp: Pick<FloorPlanCablePath, "type" | "outer_diameter_mm">,
  run: CableRun,
  scale: number
): CableTube["jacket"] {
  const pr = runProfile(run, scale, cp.outer_diameter_mm)
  if (pr?.kind === "jackets") {
    const wide = pr.pitch * (pr.count - 1) + 2 * pr.radius
    if (!run.laid || wide <= run.laid + 1e-6)
      return { radius: pr.radius, pitch: pr.pitch, count: pr.count }
  }
  const radius = run.laid
    ? run.laid / 2
    : (pr?.radius ?? cableRadiusM(cp.type, cp.outer_diameter_mm) * scale)
  return { radius, pitch: 0, count: 1 }
}

/** Nobody recorded its route and no tray holds it: from rack to rack
 * through the air is only a guess. */
export function isGuess(
  cp: Pick<FloorPlanCablePath, "path" | "a_tiles" | "b_tiles">,
  run: Pick<CableRun, "laid">
): boolean {
  return !cp.path && !run.laid && cp.a_tiles[0] !== cp.b_tiles[0]
}

function runTube(
  cp: FloorPlanCablePath,
  run: CableRun,
  scale: number
): CableTube {
  const jacket = runJacket(cp, run, scale)
  return {
    cableId: cp.id,
    points: run.laid ? run.points : thinPoints(smoothPoints(run.points)),
    color: runColor(cp, run),
    radius: ((jacket.count - 1) * jacket.pitch) / 2 + jacket.radius,
    jacket,
    startUp: run.a?.y ?? null,
    endUp: run.b?.y ?? null,
    apart: [0, 0],
  }
}

/** A run's colour: a fibre run with a cord drawn takes the cord's jacket
 * colour (lib/fibre-colours), so the run continues the stub; else the
 * cable's colour, else the room's cable grey. */
export function runColor(
  cp: Pick<FloorPlanCablePath, "color" | "type">,
  run: Pick<CableRun, "a" | "b">
): string {
  if (runCable(run.a, run.b) && fibreGrade(cp.type))
    return fibreColor(cp.color, cp.type)
  return cp.color || CABLE_FALLBACK
}

/** The cord store's version, for memos that read it (0 without one). */
const NO_CORDS = { subscribe: () => () => {}, getVersion: () => 0 }
function useCordVersion(
  store: {
    subscribe: (fn: () => void) => () => void
    getVersion: () => number
  } | null
): number {
  const s = store ?? NO_CORDS
  return useSyncExternalStore(s.subscribe, s.getVersion, s.getVersion)
}

function CableLine({
  points,
  color,
  scale = 1,
  xray = false,
  dim = false,
  guess = false,
  onClick,
}: {
  points: [number, number, number][]
  color: string
  scale?: number
  xray?: boolean
  /** Another cable is traced: this one steps back. */
  dim?: boolean
  /** Its route is a guess (`isGuess`). */
  guess?: boolean
  onClick: () => void
}) {
  const [hovered, setHovered] = useState(false)
  return (
    <Line
      points={points}
      color={color}
      lineWidth={(hovered ? 5 : guess ? 3.5 * GUESS_WIDTH : 3.5) * scale}
      transparent
      opacity={
        dim
          ? DIM_OPACITY
          : hovered && !xray
            ? 1
            : guess && !hovered
              ? GUESS_OPACITY
              : xray
                ? 0.55
                : 0.8
      }
      depthTest={!xray}
      depthWrite={!dim}
      renderOrder={xray ? XRAY_CABLE_ORDER : 0}
      onClick={(e) => {
        e.stopPropagation()
        onClick()
      }}
      onPointerOver={(e) => {
        e.stopPropagation()
        setHovered(true)
        document.body.style.cursor = "pointer"
      }}
      onPointerOut={() => {
        setHovered(false)
        document.body.style.cursor = ""
      }}
    />
  )
}
