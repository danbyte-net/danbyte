import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { mountedLead } from "./mount-cable"
import { mountHardware } from "./mount-hardware"
import { cameraDome } from "./mount-dome"
import {
  CAMERA_BODY,
  DEFAULT_BODY,
  PLATE_T_M,
  cameraEye,
  deviceMountMatrix,
  hungModelTargetM,
  lieOf,
  mountBody,
  mountSpot,
} from "./mount-pose"
import type { ScenePayload, SceneTile } from "./world"

const scene = {
  plan: {
    grid_width: 20,
    grid_height: 20,
    cell_mm: 1000,
    ceiling_mm: 3000,
  },
  tiles: [],
  raised_floors: [],
  walls: [
    { id: "w", points: [[0, 5], [10, 5]], height_mm: null, thickness_mm: 200, openings: [] }, // prettier-ignore
  ],
  trays: [
    { id: "t", points: [[0, 10], [10, 10]], level: "overhead", elevation_mm: 2500 }, // prettier-ignore
  ],
} as unknown as ScenePayload

const tile = (over: Partial<SceneTile>) =>
  ({ id: "a", x: 3, y: 3, w: 1, h: 1, orientation: 0, ...over }) as SceneTile

const v = (x: THREE.Vector3) => x.toArray().map((n) => +n.toFixed(4) + 0)
const AP = { w: 0.2, h: 0.2, d: 0.05 }

/** The body's corners in the room. */
function span(m: THREE.Matrix4, s: typeof AP) {
  const box = new THREE.Box3(
    new THREE.Vector3(-s.w / 2, 0, -s.d / 2),
    new THREE.Vector3(s.w / 2, s.h, s.d / 2)
  ).applyMatrix4(m)
  return { min: v(box.min), max: v(box.max) }
}

describe("mountSpot", () => {
  it("stands on the floor without a mounting", () => {
    expect(mountSpot(scene, tile({}))).toBeNull()
    expect(mountSpot(scene, tile({ mount: "floor" }))).toBeNull()
  })

  it("hangs flat under the ceiling, its top to the tile's front", () => {
    const spot = mountSpot(scene, tile({ mount: "ceiling", orientation: 90 }))!
    expect(v(spot.at)).toEqual([3.5, 3, 3.5])
    expect(v(spot.face)).toEqual([0, -1, 0])
    expect(v(spot.top)).toEqual([1, 0, 0])
    const m = deviceMountMatrix(spot, null, AP)
    expect(m.determinant()).toBeCloseTo(1)
    expect(span(m, AP)).toEqual({
      min: [3.4, 2.95, 3.4],
      max: [3.6, 3, 3.6],
    })
  })

  it("hangs at the end of a pole", () => {
    const spot = mountSpot(
      scene,
      tile({ mount: "ceiling", mount_drop_mm: 500 })
    )!
    expect(spot.pole).toBe(0.5)
    expect(v(spot.at)).toEqual([3.5, 2.5, 3.5])
    expect(v(cameraEye(spot, null, AP).at)).toEqual([3.5, 2.45, 3.5])
  })

  it("puts its back on the nearest wall, on the tile's side, facing out", () => {
    // Above the wall (y 4..5): the face looks up the plan, whatever way
    // the tile is turned.
    const above = mountSpot(
      scene,
      tile({ y: 4, mount: "wall", orientation: 180, mount_height_mm: 2000 })
    )!
    expect(v(above.at)).toEqual([3.5, 2, 4.9])
    expect(v(above.face)).toEqual([0, 0, -1])
    expect(v(above.top)).toEqual([0, 1, 0])
    const below = mountSpot(scene, tile({ y: 5, mount: "wall" }))!
    expect(v(below.at)).toEqual([3.5, 2.4, 5.1])
    expect(v(below.face)).toEqual([0, 0, 1])
    expect(span(deviceMountMatrix(below, null, AP), AP).min[2]).toBeCloseTo(5.1)
  })

  it("faces the tile's front with no wall in reach", () => {
    const spot = mountSpot(
      scene,
      tile({ y: 15, mount: "wall", orientation: 90 })
    )!
    expect(v(spot.at)).toEqual([3.5, 2.4, 15.5])
    expect(v(spot.face)).toEqual([1, 0, 0])
  })

  it("hangs under a tray, on the tray's own line", () => {
    const spot = mountSpot(
      scene,
      tile({ y: 10, mount: "tray", mount_tray: "t" })
    )!
    expect(spot.kind).toBe("tray-under")
    expect(v(spot.at)).toEqual([3.5, 2.46 - PLATE_T_M, 10])
  })

  it("sits on the left or right of a tray as seen along it", () => {
    const at = (mount_side: "left" | "right") =>
      mountSpot(scene, tile({ y: 10, mount: "tray", mount_tray: "t", mount_side }))! // prettier-ignore
    // The run goes to +x; its left is up the plan.
    expect(v(at("left").face)).toEqual([0, 0, -1])
    expect(v(at("left").at)).toEqual([3.5, 2.5, 10 - 0.1 - PLATE_T_M])
    expect(v(at("right").face)).toEqual([0, 0, 1])
  })

  it("tilts the whole device, clear of what it hangs on", () => {
    const wall = mountSpot(
      scene,
      tile({ y: 5, mount: "wall", mount_tilt: 30 })
    )!
    expect(wall.face.y).toBeCloseTo(-0.5)
    expect(wall.face.z).toBeCloseTo(Math.cos(Math.PI / 6))
    const s = span(deviceMountMatrix(wall, null, AP), AP)
    expect(s.min[2]).toBeGreaterThanOrEqual(5.1 - 1e-6)
    const up = mountSpot(scene, tile({ mount: "ceiling", mount_tilt: 30 }))!
    expect(up.face.z).toBeCloseTo(-0.5)
    expect(span(deviceMountMatrix(up, null, AP), AP).max[1]).toBeLessThan(
      3.0001
    )
  })
})

describe("which side lies against the mounting", () => {
  it("turns a model that was drawn lying over, and leaves rack gear upright", () => {
    const lying = { w: 0.2, h: 0.04, d: 0.2 }
    expect(lieOf(null, AP, "ceiling")).toBe("back")
    expect(lieOf({ u_height: 0 }, lying, "ceiling")).toBe("base")
    expect(lieOf({ u_height: 1 }, lying, "ceiling")).toBe("top")
    expect(lieOf({ u_height: 1 }, lying, "wall")).toBe("back")
    const spot = mountSpot(scene, tile({ mount: "ceiling" }))!
    for (const dev of [{ u_height: 0 }, { u_height: 1 }]) {
      const m = deviceMountMatrix(spot, dev, lying)
      expect(m.determinant()).toBeCloseTo(1)
      const s = span(m, lying)
      expect(s.min[1]).toBeCloseTo(2.96)
      expect(s.max[1]).toBeCloseTo(3)
    }
  })
})

describe("what holds it", () => {
  it("draws a plate at a tray, a pole with a flange, and nothing on a bare ceiling", () => {
    const spot = (over: Partial<SceneTile>) => ({
      spot: mountSpot(scene, tile(over))!,
      standoff: 0,
    })
    expect(mountHardware([spot({ mount: "ceiling" })])).toEqual({
      boxes: [],
      rods: [],
    })
    const plate = mountHardware([spot({ mount: "tray", mount_tray: "t" })])
    expect([plate.boxes.length, plate.rods.length]).toEqual([1, 0])
    const pole = mountHardware([
      spot({ mount: "tray", mount_tray: "t", mount_drop_mm: 500 }),
    ])
    expect([pole.boxes.length, pole.rods.length]).toEqual([1, 2])
  })
})

describe("the cable to a hanging device", () => {
  it("runs along the pole to what it hangs from", () => {
    const lead = mountedLead(
      scene,
      tile({ mount: "ceiling", mount_drop_mm: 500 }),
      null
    )!
    // Beside the pole's end; from there the run climbs at `rail`, to the
    // height of its route: never up to the ceiling and back down.
    const foot = lead.entry[lead.entry.length - 1]
    expect(foot[1]).toBeCloseTo(2.5)
    expect(Math.max(...lead.entry.map((p) => p[1]))).toBeLessThan(2.6)
    expect(Math.hypot(foot[0] - 3.5, foot[2] - 3.5)).toBeLessThan(0.03)
    expect(lead.rail).toEqual({ x: foot[0], z: foot[2] })
  })
  it("leaves past the device's edge without one", () => {
    const lead = mountedLead(scene, tile({ mount: "ceiling" }), null)!
    const end = lead.entry[lead.entry.length - 1]
    expect(end[2]).toBeCloseTo(3.5 - DEFAULT_BODY.h / 2 - 0.018)
  })
  it("starts at a camera's mounting and goes behind it", () => {
    const cam = tile({
      mount: "ceiling",
      device: { id: "d", u_height: 0, camera: { joints: [], lenses: [] } },
    } as unknown as Partial<SceneTile>)
    const { entry } = mountedLead(scene, cam, "eth0")!
    expect(entry[0]).toEqual([3.5, 3, 3.5])
    // The tile's front, where it looks, is to -Z.
    expect(entry.at(-1)![2]).toBeGreaterThan(3.55)
  })
})

describe("the size of a hanging device's model", () => {
  const none = { width_mm: null, height_mm: null, depth_mm: null }
  it("is its own, whatever tile it is on, unless the type says", () => {
    expect(hungModelTargetM(none, [0.2, 0.2, 0.04])).toBeNull()
    expect(
      hungModelTargetM({ ...none, width_mm: 300 }, [0.2, 0.2, 0.04])
    ).toEqual({ w: 0.3 })
    // Drawn in millimetres: not a room-sized access point.
    expect(hungModelTargetM(none, [206, 206, 46])).toMatchObject({ w: 0.2 })
  })
})

describe("the body of a hanging device without a model", () => {
  const dev = (over: object = {}) =>
    ({
      u_height: 1,
      rack_width: "full",
      is_full_depth: true,
      width_mm: null,
      height_mm: null,
      depth_mm: null,
      ...over,
    }) as unknown as NonNullable<SceneTile["device"]>

  it("is small without a recorded size, a camera's too", () => {
    expect(mountBody({ device: dev({ u_height: 0 }) })).toEqual(DEFAULT_BODY)
    expect(mountBody({ device: null })).toEqual(DEFAULT_BODY)
    expect(mountBody({ device: dev(), has_fov: true })).toEqual(CAMERA_BODY)
  })
  it("keeps what is recorded", () => {
    const size = { width_mm: 300, height_mm: 90, depth_mm: 60 }
    expect(mountBody({ device: dev(size), has_fov: true })).toEqual({
      w: 0.3,
      h: 0.09,
      d: 0.06,
    })
    expect(
      mountBody({ device: dev({ u_height: 0, width_mm: 300 }) })
    ).toMatchObject({ w: 0.3, d: DEFAULT_BODY.d })
    // Rack equipment hung up is as big as its units.
    expect(mountBody({ device: dev() }).w).toBeCloseTo(0.4826)
  })
  it("fills its box as a dome", () => {
    const { solid } = cameraDome()
    solid.computeBoundingBox()
    const s = solid.boundingBox!.getSize(new THREE.Vector3())
    expect(s.x).toBeCloseTo(CAMERA_BODY.w, 2)
    expect(s.z).toBeCloseTo(CAMERA_BODY.d, 3)
  })
})
