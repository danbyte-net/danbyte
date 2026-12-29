import * as THREE from "three"
import { describe, expect, it } from "vitest"

import {
  isManagerId,
  managerLoads,
  managerPlaceM,
  rackManagers,
  shareManagers,
} from "./rack-managers"
import type { ManagerPart } from "./rack-managers"
import { fittedModel } from "./device-model"
import { slotMatrix } from "./rack-model-draw"
import { managerPose, partModel } from "./rack-managers-3d"
import { blankingSlots } from "./rack-kit-math"
import { innerSize, pathwayFills } from "./way-geometry"
import type { ManagerGeo, ScenePathway, SceneWay } from "./way-geometry"
import { rackBaseM, rackRailPlanesM } from "./world"
import type { ScenePayload, SceneRack } from "./world"

const part: ManagerPart = {
  name: "CM-2U-FINGER",
  u_height: 2,
  model_url: "/api/accessory-types/a/model/?v=1",
  run: { at: [0, -25, 44.5], s: [435, 50, 83.5] },
  passes: [],
}

const pathway = (over: Partial<ScenePathway> = {}): ScenePathway => ({
  key: "row:1",
  id: "1",
  source: "manual",
  kind: "horizontal",
  subkind: "finger",
  side: "",
  face: "front",
  surface: "",
  u_from: 10,
  u_to: 11,
  inner_w_mm: null,
  inner_d_mm: null,
  fill_limit_pct: 40,
  label: "CM-2U-FINGER",
  addon: false,
  geo: {
    x0: -217.5,
    x1: 217.5,
    y0: 48,
    y1: 98,
    z0: 500,
    z1: 583.5,
    cx: 0,
    cy: 73,
    wall: 0,
    open: "front",
    pitch_mm: null,
  },
  part: "a",
  device: null,
  ...over,
})

const rack = (over: Partial<SceneRack> = {}): SceneRack => ({
  id: "r1",
  name: "R1",
  u_height: 42,
  starting_unit: 1,
  desc_units: false,
  width: 19,
  outer_width_mm: 600,
  outer_depth_mm: 1000,
  devices: [],
  pathways: [pathway()],
  managers: { a: part },
  ...over,
})

const way = (id: string, state: "recorded" | "proposed" = "recorded") =>
  ({
    cable_id: id,
    state,
    type: "cat6",
    outer_diameter_mm: 6,
    hops: [{ key: "row:1" }],
    ends: [],
  }) as unknown as SceneWay

describe("rackManagers", () => {
  it("finds the horizontal ones and their parts", () => {
    const [m] = rackManagers(rack())
    expect(m).toMatchObject({ u: 9, h: 2, rear: false, part })
    expect(isManagerId(m.id)).toBe(true)
  })

  it("leaves out what a device draws, other kinds and units off the rack", () => {
    const pathways = [
      pathway({ device: "d1" }),
      pathway({ kind: "vertical" }),
      pathway({ u_from: 42, u_to: 43 }),
      pathway({ u_from: null }),
    ]
    expect(rackManagers(rack({ pathways }))).toEqual([])
  })

  it("counts down in a rack numbered from the top", () => {
    const [m] = rackManagers(rack({ desc_units: true }))
    expect(m.u).toBe(42 - 9 - 2)
  })

  it("has no part for a reader who gets none, or an older payload", () => {
    expect(rackManagers(rack({ managers: {} }))[0].part).toBeNull()
    expect(rackManagers(rack({ managers: undefined }))[0].part).toBeNull()
  })
})

describe("the mounting plane", () => {
  const r = rack()
  const rails = rackRailPlanesM(1, undefined)
  // A point of the part through its fit and its pose, as it is drawn.
  const place = (rear: boolean, p: [number, number, number]) => {
    const box = new THREE.Box3(
      new THREE.Vector3(-0.24, -0.001, -0.002),
      new THREE.Vector3(0.25, 0.088, 0.064)
    )
    const fit = fittedModel(box, partModel("x"), {})
    const [x, y, z] = fit.position
    const at = managerPlaceM(r, { u: 9, h: 2, rear }, 1)
    return new THREE.Vector3(...p).applyMatrix4(
      slotMatrix(managerPose(at, rear, { x, y, z }), fit)
    )
  }

  it("puts the back of the ears on the front rail, the bottom on its unit", () => {
    // 2 mm behind the front of the ears is the rail.
    const v = place(false, [0, 0, -0.002])
    expect(v.z).toBeCloseTo(rails.front, 6)
    expect(v.y).toBeCloseTo(rackBaseM(r) + 9 * 0.04445, 6)
    expect(v.x).toBeCloseTo(0, 6)
    // Forward of the ears is out of the rack.
    expect(place(false, [0, 0, 0.05]).z).toBeLessThan(rails.front)
    // Its right, seen from its front, is the rack's -X.
    expect(place(false, [0.1, 0, 0]).x).toBeCloseTo(-0.1, 6)
  })

  it("turns it round on the rear rail", () => {
    expect(place(true, [0, 0, -0.002]).z).toBeCloseTo(rails.rear, 6)
    expect(place(true, [0, 0, 0.05]).z).toBeGreaterThan(rails.rear)
  })
})

describe("how full", () => {
  it("counts the recorded cables only", () => {
    const r = rack({ ways: [way("a"), way("b"), way("c", "proposed")] })
    const [m] = rackManagers(r)
    const load = managerLoads(r, [m]).get(m.id)!
    expect(load.ways.map((w) => w.cable_id)).toEqual(["a", "b"])
    // 2 x 28.3 mm2 of 40 % of 83.5 x 50.
    expect(load.share).toBeCloseTo((2 * Math.PI * 9) / (0.4 * 83.5 * 50), 4)
  })

  it("measures a horizontal channel by its height, not its length", () => {
    const p = pathway() as ScenePathway & { geo: ManagerGeo }
    expect(innerSize(p)).toEqual({ w: 83.5, d: 50 })
    expect(pathwayFills(new Map([[p.key, p]]), [way("a")]).get(p.key)).toBe(
      "#16a34a"
    )
  })
})

it("leaves a manager's units out of the blanking fill", () => {
  const taken = [
    { position: 1, u_height: 2, face: "front" as const, is_full_depth: false },
  ]
  const slots = blankingSlots(
    { u_height: 4, starting_unit: 1, desc_units: false },
    taken
  )
  expect(slots).toEqual([{ u: 2, h: 2 }])
})

it("hands a room's parts to each of its racks", () => {
  const scene = {
    managers: { a: part },
    tiles: [{ id: "t", rack: rack({ managers: undefined }) }, { id: "u" }],
  } as unknown as ScenePayload
  const out = shareManagers(scene)
  expect(out.tiles[0].rack!.managers).toBe(scene.managers)
  expect(out.tiles[1]).toBe(scene.tiles[1])
})
