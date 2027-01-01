import * as THREE from "three"
import { describe, expect, it } from "vitest"

import type { ModelView } from "@/lib/api"

import { modelTiltsToBottom, poseAim, turnJoints } from "./joints"
import { viewDirection } from "../floorplan/hand-view"
import { openPose } from "./view-motion"
import { PartRig, rigOf, viewShot } from "./part-rig"
import { hungPose } from "./viewer-mount"

const HALF = Math.PI / 2

function node(
  name: string,
  parent: THREE.Object3D,
  at: [number, number, number],
  data: Record<string, unknown> = {}
) {
  const o = new THREE.Object3D()
  o.name = name.replace(/[:.\s]/g, "_")
  o.userData = { gltfName: name, ...data }
  o.position.set(...at)
  parent.add(o)
  return o
}

const joint = (min: number, max: number, rest: number, axis: string) => ({
  danbyte_axis: axis,
  danbyte_min: min,
  danbyte_max: max,
  danbyte_rest: rest,
})

/** A dome camera: its cover turns with the pan, and both are in a part that
 * slides out. +Z is away from the ceiling. */
function camera() {
  const root = new THREE.Group()
  const body = node("part:Camera", root, [0, 0, 0])
  node("axis", body, [0, 0, 0]).rotation.set(HALF, 0, 0)
  node("port:eth0", body, [0.04, 0, 0])
  const pan = node("joint:pan", body, [0, 0, 0.03], joint(-180, 180, 0, "z"))
  const cover = node("part:Cover", pan, [0, 0, 0.02])
  node("axis.001", cover, [0, 0, 0]).rotation.set(HALF, 0, 0)
  cover.add(
    new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.06, 0.02)).translateX(0.01)
  )
  const tilt = node("joint:tilt", pan, [0, 0, 0.04], joint(0, 60, 45, "x"))
  const roll = node("joint:roll", tilt, [0, 0, 0], joint(-95, 95, 0, "z"))
  node("fov", roll, [0, 0, 0.015]).rotation.set(HALF, 0, 0)
  root.updateMatrixWorld(true)
  return root
}

const OPEN: ModelView = {
  id: "open",
  name: "Open",
  move: [
    { part: "Cover", slide: 72 },
    { part: "Camera", slide: 62 },
  ],
}

const find = (root: THREE.Object3D, name: string) => {
  let got: THREE.Object3D | null = null
  root.traverse((o) => {
    if (o.userData.gltfName === name) got = o
  })
  return got! as THREE.Object3D
}
/** Where a node is and which way its arrow (+Y) points. */
const pose = (root: THREE.Object3D, name: string) => {
  root.updateMatrixWorld(true)
  const m = find(root, name).matrixWorld
  const r = (v: THREE.Vector3) => v.toArray().map((n) => +n.toFixed(4) + 0)
  return {
    at: r(new THREE.Vector3().setFromMatrixPosition(m)),
    y: r(new THREE.Vector3(0, 1, 0).transformDirection(m)),
    x: r(new THREE.Vector3(1, 0, 0).transformDirection(m)),
  }
}
const s45 = +Math.SQRT1_2.toFixed(4)

describe("turnJoints", () => {
  it("stands at its rest without an aim", () => {
    const root = camera()
    expect(turnJoints(root, null)).toBe(true)
    expect(pose(root, "fov").y).toEqual([0, -s45, s45])
  })

  it("turns the tilt inside the pan, and the cover with the pan", () => {
    const root = camera()
    turnJoints(root, { aim_pan: 90, aim_tilt: 45, aim_roll: null })
    expect(pose(root, "fov").y).toEqual([s45, 0, s45])
    expect(pose(root, "part:Cover").x).toEqual([0, 1, 0])
    expect(pose(root, "port:eth0").at).toEqual([0.04, 0, 0])
  })

  it("starts from the file every time, on a copy too", () => {
    const root = camera()
    turnJoints(root, { aim_pan: 90, aim_tilt: 10, aim_roll: 30 })
    const copy = root.clone(true)
    turnJoints(copy, { aim_pan: 0, aim_tilt: 0, aim_roll: 0 })
    expect(pose(copy, "fov")).toEqual(pose(camera(), "fov"))
  })

  it("tells which way its lens tilts", () => {
    const up = new THREE.Vector3(0, 1, 0)
    expect(modelTiltsToBottom(camera(), up)).toBe(true)
    expect(modelTiltsToBottom(camera(), up.negate())).toBe(false)
    expect(modelTiltsToBottom(new THREE.Group(), up)).toBe(false)
  })

  it("is false for a model without joints", () => {
    expect(turnJoints(new THREE.Group(), { aim_pan: 5 })).toBe(false)
  })
})

describe("a view opened with an aim", () => {
  const aim = { aim_pan: 90, aim_tilt: 20, aim_roll: 15 }

  it("keeps the aim, the parts sliding out", () => {
    const root = camera()
    turnJoints(root, aim)
    const closed = { fov: pose(root, "fov"), cover: pose(root, "part:Cover") }
    rigOf(root).apply(openPose(OPEN))
    const fov = pose(root, "fov")
    const cover = pose(root, "part:Cover")
    expect(fov.y).toEqual(closed.fov.y)
    expect(fov.x).toEqual(closed.fov.x)
    expect(fov.at[2] - closed.fov.at[2]).toBeCloseTo(0.062, 4)
    expect(cover.x).toEqual(closed.cover.x)
    expect(cover.at[2] - closed.cover.at[2]).toBeCloseTo(0.062 + 0.072, 4)
  })

  it("is the same when the camera is aimed while it stands open", () => {
    const before = camera()
    turnJoints(before, aim)
    rigOf(before).apply(openPose(OPEN))
    const after = camera()
    turnJoints(after, null)
    rigOf(after).apply(openPose(OPEN))
    turnJoints(after, aim)
    for (const n of ["fov", "part:Cover", "part:Camera", "port:eth0"])
      expect(pose(after, n)).toEqual(pose(before, n))
    rigOf(after).apply(openPose(null))
    turnJoints(before, aim)
    rigOf(before).apply(openPose(null))
    expect(pose(after, "fov")).toEqual(pose(before, "fov"))
  })

  it("frames what the aimed model shows", () => {
    const m = new THREE.Matrix4()
    const straight = viewShot(camera(), m, OPEN).bounds
    const turned = viewShot(camera(), m, OPEN, (r) =>
      turnJoints(r, { aim_pan: 90 })
    ).bounds
    expect(turned.max.y).toBeCloseTo(straight.max.x, 5)
  })

  it("takes a port in an open part", () => {
    const rig = new PartRig(camera())
    rig.apply(openPose(OPEN))
    expect(rig.isOpen("Camera")).toBe(true)
  })
})

describe("hungPose", () => {
  const size: [number, number, number] = [0.1, 0.1, 0.06]

  it("is nothing for a device on the floor or on no plan", () => {
    expect(hungPose(null, size)).toBeNull()
    expect(hungPose({ mount: "floor" }, size)).toBeNull()
  })

  it("looks down from a ceiling, seen from below, under its plate", () => {
    const h = hungPose({ mount: "ceiling", mount_drop_mm: 500 }, size)!
    const out = new THREE.Vector3(0, 0, -1).transformDirection(h.matrix)
    expect(out.y).toBeCloseTo(-1)
    expect(h.below).toBe(true)
    expect(h.plate!.at[1]).toBeGreaterThan(h.pole!.at[1])
    // No longer than the device is large.
    expect(h.pole!.length).toBeCloseTo(0.1)
  })

  it("looks out of a wall and stands upright", () => {
    const h = hungPose({ mount: "wall" }, size)!
    const up = new THREE.Vector3(0, 1, 0).transformDirection(h.matrix)
    expect(up.y).toBeCloseTo(1)
    expect(h.below).toBe(false)
    expect(h.pole).toBeNull()
  })

  it("draws no ceiling for a tray", () => {
    const h = hungPose({ mount: "tray", mount_side: "under" }, size)!
    expect(h.plate).toBeNull()
    expect(h.below).toBe(true)
  })
})

describe("a view set by hand, on the device's page", () => {
  const size: [number, number, number] = [0.1, 0.1, 0.06]
  // +Z out of the mounting is the front: stood upright it looks -Z.
  const upright = new THREE.Euler(0, Math.PI, 0)

  it.each([
    [{ mount: "ceiling" as const }, { turn: 120, down: 40 }],
    [
      { mount: "tray" as const, mount_tilt: 20 },
      { turn: 300, down: 50 },
    ],
    [{ mount: "wall" as const }, { turn: 30, down: 35 }],
    [{ mount: "floor" as const }, { turn: 330, down: 10 }],
  ])("turns the model to it: %o", (mount, view) => {
    const root = camera()
    const h = hungPose(mount, size, { u_height: 0, toBottom: true })
    const aim = poseAim(root, upright, { ...mount, view }, h?.matrix ?? null)
    turnJoints(root, aim)
    const look = new THREE.Vector3(...pose(root, "fov").y).applyEuler(upright)
    if (h) look.transformDirection(h.matrix)
    // Within what the tilt (0 to 60) allows.
    expect(look.dot(new THREE.Vector3(...viewDirection(view)))).toBeGreaterThan(
      0.99
    )
  })

  it("is the plan's own aim without one", () => {
    const own = { mount: "ceiling" as const, aim_pan: 12, view: null }
    expect(poseAim(camera(), upright, own, null)).toMatchObject({ aim_pan: 12 })
  })
})
