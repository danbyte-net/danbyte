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
  tightestBend,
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
  mm,
  trayBoxM,
  trayElevationM,
  TRAY_H_M,
  TRAY_RAIL_T_M,
  TRAY_W_M,
  trayRideY,
} from "./world"
import type {
  SceneDevice,
  SceneRack,
  ScenePayload,
  SceneTile,
  SceneTray,
} from "./world"
import { BEND_BY_DIA, layDiameterM, layTrays, mediumOf } from "./tray-lay"
import type {
  CableLay,
  LaidTray,
  RoomLay,
  TrayCable,
  TraySize,
} from "./tray-lay"
import { CableStraps } from "./cable-straps"
import {
  GUESS_OPACITY,
  GUESS_WIDTH,
  MergedCables,
  thinPoints,
} from "./cable-tubes-3d"
import type { CableTube } from "./cable-tubes-3d"
import { isMounted, nearestOn } from "../floorplan/mounting"
import { cabinetEntries } from "./cabinet-lay"
import type { CabinetEntry } from "./cabinet-lay"
import { mountedLead } from "./mount-cable"
import { rackFrameM, rackLocal, rackWayExits, underRoof } from "./way-geometry"
import type { EntryGeo } from "./way-geometry"
import { CableWaysContext } from "./cable-ways-3d"
import { useDrawnLoops } from "./natural-cables"
import type { TracePart } from "./trace-path"
import { useTracedCables } from "./trace-store"
import type { TraceStore } from "./trace-store"

/** Fallback tint for cables with no recorded colour. */
const CABLE_FALLBACK = "#64748b"

// ─── Shared run geometry ─────────────────────────────────────────────────────

export interface DeviceSite {
  tile: SceneTile
  devIndex: number
  /** The device stands on the floor (``tile.device``), not in a rack. */
  floor?: boolean
}

/** deviceId → its rack tile + device, or the tile it stands on, for
 * port-anchored endpoints. */
export function deviceSites(scene: ScenePayload): Map<string, DeviceSite> {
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
export interface EndRun {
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
  /** The cable hole of a cabinet it comes out of. */
  hole?: string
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

/** Where the cables come into each cabinet, by tile and cable: the open
 * cabinet draws them on from there (cabinet-cables-3d). */
export type CabinetEntries = ReadonlyMap<
  string,
  ReadonlyMap<string, CabinetEntry>
>

/** Each cable from outside through the hole of its cabinet that is nearest
 * to the tray it comes from, else to its other end. */
export function roomCabinetEntries(
  scene: ScenePayload,
  cables: readonly FloorPlanCablePath[],
  scale = 1
): CabinetEntries {
  const out = new Map<string, ReadonlyMap<string, CabinetEntry>>()
  for (const tile of scene.tiles) {
    if (!tile.cabinet) continue
    const { centre } = tileWorldPose(scene.plan, tile)
    const wanted = cables.flatMap((cp) => {
      const [a, b] = [cp.a_tiles[0], cp.b_tiles[0]]
      if (a === b || (a !== tile.id && b !== tile.id)) return []
      const other = scene.tiles.find((t) => t.id === (a === tile.id ? b : a))
      let from: Vec3 | null = null
      let near = Infinity
      for (const t of scene.trays) {
        if (!cp.tray_ids.includes(t.id)) continue
        const on = nearestOn(
          t.points.map((p) => cellToWorld(scene.plan, p[0], p[1])),
          centre
        )
        if (!on || on.d >= near) continue
        near = on.d
        from = [
          on.at[0],
          trayElevationM(scene.plan, t, scene.raised_floors),
          on.at[1],
        ]
      }
      if (!from && other) {
        const [x, z] = cellToWorld(
          scene.plan,
          other.x + other.w / 2,
          other.y + other.h / 2
        )
        from = [x, freeAirRideY(scene), z]
      }
      return from
        ? [
            {
              id: cp.id,
              dia: layDiameterM(cp.type, cp.outer_diameter_mm) * scale,
              toward: localOf(scene, tile, from),
            },
          ]
        : []
    })
    out.set(
      tile.id,
      cabinetEntries(
        tile.cabinet.holes ?? [],
        cabinetBoxM(tile.cabinet),
        wanted
      )
    )
  }
  return out
}

/** `roomCabinetEntries` of a room's cables; null while it has no cabinet. */
export function useCabinetEntries(
  planId: string,
  scene: ScenePayload | undefined,
  scale = 1
): CabinetEntries | null {
  const paths = useCablePaths(planId)
  return useMemo(
    () =>
      scene?.tiles.some((t) => t.cabinet)
        ? roomCabinetEntries(scene, paths.data?.cables ?? [], scale)
        : null,
    [scene, paths.data, scale]
  )
}

/** How far a run goes straight out of a cable hole before it turns. */
const HOLE_STUB_M = 0.05

/** A cable through a hole of a cabinet: straight out of it, and past the
 * back of the cabinet where it has to go the other way. */
function holeEndRun(
  scene: ScenePayload,
  tile: SceneTile,
  entry: CabinetEntry
): EndRun {
  const { depth } = cabinetBoxM(tile.cabinet!)
  const { at, out, side, from } = entry
  const on = (d: number): Vec3 => [
    at[0] + out[0] * d,
    at[1] + out[1] * d,
    at[2] + out[2] * d,
  ]
  const behind = depth / 2 + HOLE_STUB_M
  const way: Vec3[] =
    side === "bottom" && from !== "under"
      ? // It stands on the floor: out along it.
        [on(-0.004), [at[0], 0.01, behind]]
      : side === "top" && from !== "over"
        ? [on(-0.004), on(HOLE_STUB_M), [at[0], on(HOLE_STUB_M)[1], behind]]
        : [on(-0.004), on(HOLE_STUB_M)]
  const last = way[way.length - 1]
  return {
    entry: way.map((p) => worldOf(scene, tile, ...p)),
    railAt: (y) => worldOf(scene, tile, last[0], y, last[2]),
    rear: false,
    anchored: true,
    hole: entry.hole ?? side,
    local: {
      tile,
      x: last[0],
      y: last[1],
      z: last[2],
      stubZ: last[2],
      chanX: last[0],
    },
  }
}

/**
 * A cable to a device in a DIN-rail cabinet ends on the cabinet: on its
 * cable hole (`entry`), or without one on the middle of its top, as through
 * a gland plate, each cable in its lane across the top so that several
 * leads into one box stay apart.
 */
function cabinetEndRun(
  scene: ScenePayload,
  tile: SceneTile,
  across: number,
  entry?: CabinetEntry
): EndRun | null {
  if (!tile.cabinet) return null
  if (entry) return holeEndRun(scene, tile, entry)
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
export function endsOf(
  scene: ScenePayload,
  sites: Map<string, DeviceSite>,
  cp: FloorPlanCablePath,
  cords?: CordLookup | null,
  exits?: WayExits | null,
  entries?: CabinetEntries | null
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
      ? cabinetEndRun(
          scene,
          cabinet,
          endLane.across,
          entries?.get(tileId)?.get(cp.id)
        )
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
  lay?: RoomLay | null,
  entries?: CabinetEntries | null
): CableRun | null {
  const { plan } = scene
  const tileCentre = (tileId: string): Pt | null => {
    const t = scene.tiles.find((x) => x.id === tileId)
    return t ? [t.x + t.w / 2, t.y + t.h / 2] : null
  }
  const a = cp.a_tiles[0] ? tileCentre(cp.a_tiles[0]) : null
  const b = cp.b_tiles[0] ? tileCentre(cp.b_tiles[0]) : null
  if (!a || !b) return null
  // A lead between two devices in one cabinet: the cabinet draws it, open.
  if (cp.a_tiles[0] === cp.b_tiles[0] && cabinetTileOf(scene, cp.a_tiles[0]))
    return null
  // Both ends in one rack along a way: the rack draws it.
  if (
    exits &&
    cp.a_tiles[0] === cp.b_tiles[0] &&
    rackDrawsAll(scene, cp.a_tiles[0], cp.id)
  )
    return null
  const { A, B, ends } = endsOf(scene, sites, cp, cords, exits, entries)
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
      points: laidPoints(inTray, laidLead(scene, A), laidLead(scene, B)),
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

/** The same of a tray that has a size or lanes of its own. */
function traySizeOf(t: SceneTray): TraySize | undefined {
  if (!t.laid && !t.width_mm && !t.side_height_mm) return undefined
  const { w, h } = trayBoxM(t)
  return {
    width: w - (TRAY_W_M - TRAY_SIZE.width),
    height: h - TRAY_RAIL_T_M,
    rim: h - TRAY_RAIL_T_M,
    half: w / 2 + 0.006,
  }
}

/** Its lanes' places in metres. */
const laidOf = ({ laid }: SceneTray): LaidTray | undefined =>
  laid
    ? {
        reversed: laid.reversed,
        places: new Map(
          Object.entries(laid.places).map(([id, [x, y]]) => [
            id,
            [mm(x), mm(y)],
          ])
        ),
        rings: laid.bundles.map(([x, y, r]) => [mm(x), mm(y), mm(r)]),
      }
    : undefined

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
  scale = 1,
  entries?: CabinetEntries | null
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
    const { A, B } = endsOf(scene, sites, cp, null, exits, entries)
    const near = mine.map((i) => ({
      points: trays[i].points.map((p) => cellToWorld(plan, p[0], p[1])),
      floor: heights[i] - TRAY_H_M / 2 + TRAY_RAIL_T_M,
    }))
    const dia = layDiameterM(cp.type, cp.outer_diameter_mm) * scale
    const ends = [A, B].map((e) =>
      laidEnd(scene, e, near, ownBendM(cp) ?? BEND_BY_DIA * dia, dia)
    ) as TrayCable["ends"]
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
      dia,
      bend: ownBendM(cp),
      medium: mediumOf(cp.type),
      way,
      trayIds: cp.tray_ids,
      ends,
    })
  }
  levelEnds(ways)
  return layTrays(
    trays.map((t, i) => ({
      id: t.id,
      points: t.points.map((p) => cellToWorld(plan, p[0], p[1])),
      floor: heights[i] - TRAY_H_M / 2 + TRAY_RAIL_T_M,
      size: traySizeOf(t),
      laid: laidOf(t),
    })),
    ways,
    TRAY_SIZE
  )
}

/** How many cables go up side by side at a rack's corner: more where many
 * do, up to the cabinet's wall. */
const riserCols = (n: number) =>
  Math.max(4, Math.min(9, Math.ceil(Math.sqrt(n))))

/** An end's way from its port to where the run from the tray comes straight
 * down (up) to, at `at`; `slot` is its number of how many, `pitch` apart. */
type Lead = (
  at: Vec3,
  bend: number,
  slot: number,
  of: number,
  pitch: number
) => Vec3[]

/** Within a rack, from its corner channel under the roof (over the floor)
 * to the opening. */
function laidLead(scene: ScenePayload, end: EndRun): Lead {
  const { tile, chanX, z, stubZ } = end.local
  const last = end.entry[end.entry.length - 1]
  if (end.away)
    return (at, bend) => {
      // Out of the port and into the line along the pole in one bend.
      const [p, q] = end.entry
      const way = Math.sign(at[1] - last[1]) || 1
      return softTurn(p, unitOf(p, q), at, [0, way, 0], bend)
    }
  if (tile.cabinet && !end.hole)
    return (at) => [
      [at[0], at[1] + (at[1] > 0.05 ? -IN_CABINET_M : IN_CABINET_M), at[2]],
      at,
    ]
  const inside = end.entry.length > 2 && tile.rack
  if (!inside)
    return (at, bend) =>
      roundCorners(
        [...end.entry, [at[0], last[1], at[2]] as Vec3, at].filter(
          (p, i, all) => !i || distance(p, all[i - 1]) > 1e-4
        ),
        bend
      )
  const frame = rackFrameM(inside)
  return (at, bend, slot, of, pitch) => {
    // A corner of the rack takes them all: a block of places, not one.
    const cols = riserCols(of)
    const o = worldOf(scene, tile, 0, 0, 0)
    const p = worldOf(
      scene,
      tile,
      Math.sign(chanX) * (slot % cols) * pitch,
      0,
      Math.sign(stubZ - z) * Math.floor(slot / cols) * pitch
    )
    const corner: Vec3 = [last[0] + p[0] - o[0], last[1], last[2] + p[2] - o[2]]
    const y =
      at[1] >= frame.heightM - 1e-3
        ? underRoof(frame.topUnitM, frame.heightM)
        : at[1] <= 1e-3
          ? frame.baseM / 2
          : null
    return roundCorners(
      [
        ...end.entry.slice(0, -1),
        corner,
        ...(y === null
          ? [[at[0], last[1], at[2]] as Vec3]
          : ([
              [corner[0], y, corner[2]],
              [at[0], y, at[2]],
            ] as Vec3[])),
        at,
      ],
      bend
    )
  }
}

/** How far a cable goes on into a closed cabinet (m). */
const IN_CABINET_M = 0.04

const distance = (a: Vec3, b: Vec3) =>
  Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])
const unitOf = (a: Vec3, b: Vec3): Vec3 => {
  const l = distance(a, b) || 1
  return [(b[0] - a[0]) / l, (b[1] - a[1]) / l, (b[2] - a[2]) / l]
}

/** One soft bend from `a`, leaving along `u`, to `b`, arriving along `v`:
 * the shortest that is nowhere tighter than `bend`, else the softest. A
 * port that faces the other way gets a half turn first. */
export function softTurn(
  a: Vec3,
  u: Vec3,
  b: Vec3,
  v: Vec3,
  bend: number
): Vec3[] {
  const on = (p: Vec3, d: Vec3, l: number): Vec3 => [
    p[0] + d[0] * l,
    p[1] + d[1] * l,
    p[2] + d[2] * l,
  ]
  const facing = u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
  if (facing < -0.5) {
    // Round to the side `b` is on, then on from there.
    const to: Vec3 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
    const up = to[0] * v[0] + to[1] * v[1] + to[2] * v[2]
    const off = unitOf(
      [up * v[0], up * v[1], up * v[2]],
      Math.hypot(to[0] - up * v[0], to[1] - up * v[1], to[2] - up * v[2]) > 1e-4
        ? to
        : [up * v[0] + 1, up * v[1], up * v[2]]
    )
    const r = bend * 1.05
    const c1 = on(a, u, r)
    const c2 = on(c1, off, 2 * r)
    const back = on(c2, v, r)
    return [
      ...roundCorners([a, c1, c2, back], r).slice(0, -1),
      ...softTurn(back, v, b, v, bend),
    ]
  }
  let best: Vec3[] = [a, b]
  let soft = 0
  for (const k of [0.8, 1.1, 1.4, 1.8, 2.3, 3]) {
    const m = k * Math.max(distance(a, b), bend)
    const pts = Array.from({ length: 25 }, (_, i): Vec3 => {
      const t = i / 24
      const [t2, t3] = [t * t, t * t * t]
      const at = (x: 0 | 1 | 2) =>
        (2 * t3 - 3 * t2 + 1) * a[x] +
        (t3 - 2 * t2 + t) * m * u[x] +
        (3 * t2 - 2 * t3) * b[x] +
        (t3 - t2) * m * v[x]
      return [at(0), at(1), at(2)]
    })
    const r = tightestBend(pts)
    if (r > soft) [best, soft] = [pts, r]
    if (soft >= bend) break
  }
  if (soft < bend && facing < 0.7) {
    // No room for one bend: a tight quarter first, then over.
    const r = bend * 1.05
    const c = on(a, u, r)
    const up = on(c, v, r)
    const pts = [
      ...roundCorners([a, c, up], r).slice(0, -1),
      ...softTurn(up, v, b, v, bend),
    ]
    if (tightestBend(pts) > soft) return pts
  }
  return best
}

/** Where a cable's end leaves its trays for (tray-lay `LayEnd`): the rack's
 * opening nearest to them, a cabinet's top, its way's exit, or its port. */
function laidEnd(
  scene: ScenePayload,
  end: EndRun,
  trays: readonly { points: Pt[]; floor: number }[],
  bend: number,
  dia: number
): TrayCable["ends"][0] {
  const { tile, chanX } = end.local
  const last = end.entry[end.entry.length - 1]
  const at = riserOf(end)
  const near = (p: Pt) =>
    trays
      .map((t) => ({ d: nearestOn(t.points, p)?.d ?? Infinity, t }))
      .reduce((a, b) => (b.d < a.d ? b : a))
  const { floor } = near(at).t
  /** On from its own height to where a bend toward the tray ends. */
  const toward = (most: number) => {
    const gap = floor - last[1]
    return last[1] + Math.sign(gap) * Math.min(most, Math.abs(gap) / 2)
  }
  const o = worldOf(scene, tile, 0, 0, 0)
  const flat = (x: number, z: number): Pt => {
    const p = worldOf(scene, tile, x, 0, z)
    return [p[0], p[2]]
  }
  const x1 = flat(1, 0)
  const axis: Pt = [x1[0] - o[0], x1[1] - o[2]]
  if (end.away)
    return {
      at,
      key: tile.id,
      y: toward(4 * bend),
      away: end.away,
      axis: [-end.away[1], end.away[0]],
      room: [3.5 * dia, 1],
    }
  if (end.hole)
    return {
      at,
      own: true,
      key: `${tile.id}|${end.hole}`,
      y: toward(2.5 * bend),
    }
  if (tile.cabinet) {
    const box = cabinetBoxM(tile.cabinet)
    const over = floor > box.height
    return {
      at: flat(0, 0),
      key: tile.id,
      y: over ? box.height : 0,
      axis,
      room: [Math.max(0.05, box.width - 0.06), box.depth * 0.6],
      ...(over ? { roof: box.height } : {}),
    }
  }
  if (!tile.rack) return { at, own: true, key: tile.id, y: toward(2.5 * bend) }

  const { rack } = tile
  const { heightM, depthM } = rackFrameM(rack)
  const over = floor > heightM - 0.05
  const under = floor < -0.05
  const openings = (rack.pathways ?? []).filter(
    (p) =>
      p.kind === "entry" &&
      p.surface === (over ? "top" : "bottom") &&
      p.subkind !== "sealed"
  )
  const best = openings
    .map((p) => {
      const g = p.geo as EntryGeo
      const [x, , z] = rackLocal(depthM, g.x, g.y, 0)
      const mid = flat(x, z)
      return { key: p.key, g, mid, d: near(mid).d }
    })
    .reduce<{ key: string; g: EntryGeo; mid: Pt; d: number } | null>(
      (a, b) => (a && a.d <= b.d + 1e-6 ? a : b),
      null
    )
  const roof = over ? { roof: heightM } : {}
  // A way of its own through the rack: it comes out where that says.
  if (end.entry.length === 1 && end.anchored)
    return {
      at,
      own: true,
      key: `${tile.id}|${best?.key ?? ""}`,
      y: last[1],
      ...roof,
    }
  if (!over && !under)
    // The tray passes beside it: along the corner channel to there.
    return {
      at,
      key: `${tile.id}|${chanX > 0}|${end.rear}`,
      y: toward(2.5 * bend),
      axis,
      room: [0.05, 0.1],
    }
  const y = over ? heightM : 0
  if (best)
    return {
      at: best.mid,
      key: `${tile.id}|${best.key}`,
      y,
      axis,
      room: [best.g.w / 1000, best.g.d / 1000],
      ...roof,
    }
  if (rack.look?.frame === "4-post" || rack.look?.frame === "2-post")
    // Down the corner it goes up in: straight, or along the frame's side.
    return {
      at,
      key: `${tile.id}|${chanX > 0}|${end.rear}`,
      y,
      axis,
      room: [0.05, 0.1],
      ...(rack.look.frame === "4-post" ? roof : {}),
    }
  return {
    at: flat(0, depthM / 2 - 0.04),
    key: `${tile.id}|rear`,
    y,
    axis,
    room: [0.3, 0.06],
    ...roof,
  }
}

/** The cables that leave together end their way down at one height. */
function levelEnds(ways: readonly TrayCable[]) {
  const by = new Map<string, TrayCable["ends"][0][]>()
  for (const w of ways)
    for (const e of w.ends) by.set(e.key, [...(by.get(e.key) ?? []), e])
  for (const list of by.values()) {
    const ys = list.map((e) => e.y as number)
    const y = Math.max(...ys)
    if (y - Math.min(...ys) < 0.5) for (const e of list) e.y = y
  }
}

/** A run through its trays: out of the port, through the rack's opening and
 * up beside the others, over the tray's side in its turn, along its place,
 * and down again. */
function laidPoints(lay: CableLay, A: Lead, B: Lead): Vec3[] {
  const { ride } = lay
  const mid = (a: Vec3, b: Vec3): Vec3 => [
    (a[0] + b[0]) / 2,
    (a[1] + b[1]) / 2,
    (a[2] + b[2]) / 2,
  ]
  const m = ride.length - 1
  const m1 = mid(ride[0], ride[1])
  const m2 = mid(ride[m - 1], ride[m])
  // From the port to half way along the first stretch. The line down has
  // its bends; the corner at its first point and the one into the tray get
  // the cable's own.
  const outer = (lead: Lead, i: 0 | 1, on: Vec3, half: Vec3): Vec3[] => {
    const line = lay.exits[i]
    const bend = lay.bend[i]
    const end = line[line.length - 1]
    // Over the side it starts level, else upright.
    const level = Math.abs(line[0][1] - line[1][1]) < 1e-9
    const from = level ? 1 : 0
    return [
      ...lead(end, bend, lay.slot[i], lay.fan[i], lay.pitch[i]).slice(0, -1),
      ...line.slice(from + 1).reverse(),
      ...roundCorners([...line.slice(0, from + 1).reverse(), on, half], bend),
    ]
  }
  const head = outer(A, 0, ride[0], m1)
  const tail = outer(B, 1, ride[m], m2).reverse()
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
  entries = null,
}: {
  planId: string
  scene: ScenePayload
  scale?: number
  exits?: WayExits | null
  entries?: CabinetEntries | null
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
        ? layRoom(scene, sites, paths.data?.cables ?? [], exits, scale, entries)
        : null,
    [any, scene, sites, paths.data, exits, scale, entries]
  )
  const runs = useMemo(() => {
    const out: { cp: FloorPlanCablePath; run: CableRun }[] = []
    for (const cp of paths.data?.cables ?? []) {
      if (!traced.has(cp.id)) continue
      const run = cableRun(scene, sites, cp, cords, exits, lay, entries)
      if (run) out.push({ cp, run })
    }
    return out
    // `version` stands for what `cords` holds.
  }, [paths.data, traced, scene, sites, cords, version, exits, lay, entries])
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
  entries = null,
  inRacks = true,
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
  onSelect: (cableId: string, at?: [number, number, number]) => void
  /** Cables another layer draws (a switch stack's, stack-scene). */
  skip?: ReadonlySet<string>
  /** Where the racks' cable ways leave them (`roomWayExits`): runs with a
   * way start there. Null: port to port. */
  exits?: WayExits | null
  /** Where they come into the cabinets (`roomCabinetEntries`). */
  entries?: CabinetEntries | null
  /** False: the cables in the racks are hidden. Those between two ports of
   * one rack are left out, and the others start where they leave it. One
   * picked or traced still runs from port to port. */
  inRacks?: boolean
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
    () =>
      layRoom(scene, sites, paths.data?.cables ?? [], exits, scale, entries),
    [scene, sites, paths.data, exits, scale, entries]
  )
  // Each run is kept while the cords at its ends are the same, so a cord
  // appearing on one device re-routes only that device's runs - and their
  // tubes, keyed on the points, are the only ones rebuilt.
  const cache = useRef<{
    base: unknown[]
    runs: Map<string, { sig: string; run: CableRun | null }>
  }>({ base: [], runs: new Map() })
  const runs = useMemo(() => {
    const base = [paths.data, scene, sites, cords, exits, lay, entries]
    if (base.some((b, i) => b !== cache.current.base[i]))
      cache.current = { base, runs: new Map() }
    const kept = cache.current.runs
    const cables = paths.data?.cables ?? []
    const out: { cp: FloorPlanCablePath; run: CableRun }[] = []
    for (const cp of cables) {
      if (skip?.has(cp.id)) continue
      const [a, b] = cords ? runCords(scene, sites, cp, cords) : [null, null]
      const whole = !inRacks && (cp.id === selectedId || traced.has(cp.id))
      if (!inRacks && !whole && cp.a_tiles[0] === cp.b_tiles[0]) continue
      const sig = `${whole}\u0000${endSignature(a)}\u0000${endSignature(b)}`
      let hit = kept.get(cp.id)
      if (!hit || hit.sig !== sig) {
        hit = {
          sig,
          run: cableRun(
            scene,
            sites,
            cp,
            cords,
            whole ? null : exits,
            lay,
            entries
          ),
        }
        kept.set(cp.id, hit)
      }
      if (hit.run) out.push({ cp, run: hit.run })
    }
    return out
    // `version` stands for what `cords` holds.
  }, [
    paths.data,
    scene,
    sites,
    cords,
    version,
    skip,
    exits,
    lay,
    entries,
    inRacks,
    selectedId,
    traced,
  ])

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
      {tubes && <CableStraps straps={lay.straps} dim={dim} xray={xray} />}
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

export function runTube(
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
export function useCordVersion(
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
