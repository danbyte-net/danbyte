import * as THREE from "three"

import { findPortMarker } from "@/lib/faceplate-geometry"

import {
  findModelPort,
  floorModelPortLocal,
  mappedModelSizeM,
  tileFootprintM,
} from "./device-model-ports"
import { deviceMountMatrix, mountBody, mountSpot } from "./mount-pose"
import { floorBoxAsRackBox, floorDeviceBoxM, portLocalM } from "./world"
import type { ScenePayload, SceneTile } from "./world"

type Vec3 = [number, number, number]

/** How far a lead comes straight out of its port before it turns (m), and
 * how far off the pole or the device's edge it runs. */
const STUB_M = 0.03
const CLEAR_M = 0.018

/**
 * A hanging device's end of a cable: out of its port (or off the middle of
 * its mounting face) and over to the pole. The run goes up at `rail` from
 * there, which is along the pole, as high as the route is and no higher.
 * Without a pole it leaves past the device's edge. `anchored` is false when the port's place is unknown.
 * A camera's port turns with it inside the body, so its cable starts at the
 * mounting, and runs where the camera at rest doesn't look: behind it, or
 * beside it on a wall.
 */
export function mountedLead(
  scene: ScenePayload,
  tile: SceneTile,
  port: string | null
): {
  entry: Vec3[]
  rail: { x: number; z: number }
  /** Level, away from the pole or the edge: where more leads lie beside it. */
  away: [number, number]
  anchored: boolean
} | null {
  const spot = mountSpot(scene, tile)
  if (!spot) return null
  const dev = tile.device ?? null
  const mapped = dev && port ? findModelPort(dev, port) : undefined
  const local =
    dev && mapped ? floorModelPortLocal(scene, tile, dev, mapped) : null
  let size = mountBody(tile)
  if (dev?.model_ports && local) {
    const [w, h, d] = mappedModelSizeM(
      dev,
      dev.model_ports,
      tileFootprintM(scene.plan, tile)
    )
    size = { w, h, d }
  }
  const m = deviceMountMatrix(spot, dev, size)
  const entry: THREE.Vector3[] = []
  let anchored = false
  if (dev?.camera) {
    entry.push(
      spot.at.clone(),
      spot.at.clone().addScaledVector(spot.out, CLEAR_M)
    )
    anchored = Boolean(local)
  } else if (local) {
    const p = new THREE.Vector3(...local.at).applyMatrix4(m)
    const n = new THREE.Vector3(...local.normal).transformDirection(m)
    entry.push(p, p.clone().addScaledVector(n, STUB_M))
    anchored = true
  } else if (dev && port && floorDeviceBoxM(dev)) {
    // The port as marked on the type's photo.
    const box = floorBoxAsRackBox(size, 0)
    const find = (panel: "front" | "rear") =>
      findPortMarker(
        dev.image_ports?.[panel] ?? [],
        port,
        dev.vc_position ?? null
      )
    const front = find("front")
    const mark = front ?? find("rear")
    if (mark) {
      const p = new THREE.Vector3(
        ...portLocalM(box, mark, !front)
      ).applyMatrix4(m)
      const n = new THREE.Vector3(0, 0, front ? -1 : 1).transformDirection(m)
      entry.push(p, p.clone().addScaledVector(n, STUB_M))
      anchored = true
    }
  }
  if (!entry.length)
    entry.push(spot.at.clone().addScaledVector(spot.out, CLEAR_M))
  // Which side of the pole, or which edge, it goes by: the port's own, else
  // the device's top.
  const from = entry[entry.length - 1]
  const by = from.clone().sub(spot.at)
  by.addScaledVector(spot.out, -by.dot(spot.out))
  if (dev?.camera && spot.kind !== "tray-side") {
    if (spot.kind === "wall") by.set(spot.out.z, 0, -spot.out.x)
    else by.copy(spot.top).negate()
  } else if (by.length() < 0.01) by.copy(spot.top)
  by.addScaledVector(spot.out, -by.dot(spot.out)).normalize()
  if (spot.pole > 0) {
    const off = by.multiplyScalar(CLEAR_M)
    entry.push(spot.at.clone().add(off))
  } else {
    const flat = spot.kind === "ceiling" || spot.kind === "tray-under"
    // Off a wall or a tray's side it leaves by the top.
    if (!flat && !(dev?.camera && spot.kind === "wall")) by.set(0, 1, 0)
    const lie = Math.max(size.w, size.h, flat ? size.d : 0) / 2
    const edge = spot.at.clone().addScaledVector(by, lie + CLEAR_M)
    if (!flat) edge.addScaledVector(spot.out, CLEAR_M)
    entry.push(edge)
  }
  const end = entry[entry.length - 1]
  let away: [number, number] = [end.x - spot.at.x, end.z - spot.at.z]
  let far = Math.hypot(...away)
  if (far < 1e-6) {
    away = [spot.top.x, spot.top.z]
    far = Math.hypot(...away) || 1
  }
  return {
    entry: entry.map((v) => v.toArray()),
    rail: { x: end.x, z: end.z },
    away: [away[0] / far, away[1] / far],
    anchored,
  }
}
