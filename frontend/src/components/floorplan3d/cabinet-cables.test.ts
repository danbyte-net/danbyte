import { describe, expect, it } from "vitest"

import type {
  CabinetDuct,
  CabinetHole,
  Device,
  FloorPlanCablePath,
} from "@/lib/api"

import { portOnPlate, stretchesOf } from "./cabinet-cables-3d"
import { plateFrameM } from "./cabinet-geometry"
import type { PlacedDevice } from "./cabinet-geometry"
import { ductBoxes } from "./cabinet-ducts-3d"
import { cableRun, roomCabinetEntries } from "./cable-trace-3d"
import { cabinetBoxM, tileWorldPose } from "./world"
import type { SceneCabinet, ScenePayload, SceneTile } from "./world"

const sizes = {
  inner_width_mm: 500,
  inner_height_mm: 700,
  outer_width_mm: 600,
  outer_height_mm: 800,
  outer_depth_mm: 300,
}
const box = cabinetBoxM(sizes as never)
const frame = plateFrameM(box, { width_mm: 500, height_mm: 700 })

const end = (
  which: "A" | "B",
  device: string | null,
  port = "1",
  inside = true
) => ({ end: which, inside, device, device_name: device ?? "", port })
const cable = (id: string, ends: ReturnType<typeof end>[]) => ({
  id,
  label: id,
  type: "cat6",
  color: "",
  outer_diameter_mm: null,
  min_bend_mm: null,
  ends,
})

describe("what is drawn of a cable", () => {
  const drawn = (id: string) => id !== "loose"
  it("goes from port to port, or from a port to the way out", () => {
    const list = stretchesOf(
      [
        cable("in", [end("A", "x"), end("B", "y")]),
        cable("out", [end("A", "x"), end("B", "far", "1", false)]),
        cable("hid", [end("B", "y"), end("A", null, "", false)]),
      ],
      drawn
    )
    expect(list.map((s) => [s.cable.id, !!s.a, !!s.b, s.rank])).toEqual([
      ["in", true, true, 1],
      ["out", true, false, 0],
      ["hid", false, true, 2],
    ])
  })

  it("draws each branch of a split cable, and none without a place", () => {
    const split = stretchesOf(
      [cable("s", [end("A", "x"), end("B", "y", "1"), end("B", "y", "2")])],
      drawn
    )
    expect(split.map((s) => [s.a?.port, s.b?.port])).toEqual([
      ["1", "1"],
      ["1", "2"],
    ])
    expect(
      stretchesOf([cable("l", [end("A", "x"), end("B", "loose")])], drawn)
    ).toEqual([])
  })
})

describe("a port on the plate", () => {
  const placed = {
    device: { id: "x", device_type: null } as unknown as Device,
    rail: {},
    body: { x: 100, y: 200, width: 60, height: 100 },
    box: {
      center: [0, 0, frame.front - 0.06],
      size: [0.06, 0.1, 0.1],
    },
  } as unknown as PlacedDevice
  const none = {
    model: undefined,
    ports: undefined,
    facts: null,
    aspects: new Map(),
  }
  it("without a marker is near the lower edge, beside the others", () => {
    const at = [0, 1, 2].map(
      (i) => portOnPlate(placed, "P1", frame, none, [i, 3]).at
    )
    expect(at.map((p) => p[0])).toEqual([115, 130, 145])
    for (const p of at) {
      expect(p[1]).toBe(285)
      expect(p[2]).toBeCloseTo(110, 6)
    }
  })
})

describe("the boxes of a duct", () => {
  const duct = (patch: Partial<CabinetDuct>): CabinetDuct => ({
    id: "d",
    label: "D1",
    orientation: "horizontal",
    x_mm: 0,
    y_mm: 100,
    length_mm: 500,
    width_mm: 40,
    depth_mm: 60,
    slotted: true,
    lid: true,
    ...patch,
  })
  it("has a finger between the slots near by, and whole walls far off", () => {
    const { near, far, lids } = ductBoxes(frame, [duct({})])
    expect(far).toHaveLength(3)
    expect(near.length).toBeGreaterThan(2 * 38)
    expect(lids).toHaveLength(1)
    expect(lids[0].center[2] - lids[0].size[2] / 2).toBeCloseTo(
      frame.front - 0.06,
      6
    )
  })
  it("solid, without a lid, is the same near and far", () => {
    const { near, far, lids } = ductBoxes(frame, [
      duct({ slotted: false, lid: false }),
    ])
    expect(near).toHaveLength(far.length)
    expect(lids).toEqual([])
  })
  it("is open where another one crosses it", () => {
    const { far } = ductBoxes(frame, [
      duct({}),
      duct({ id: "v", orientation: "vertical", x_mm: 200, y_mm: 0 }),
    ])
    // A base and both walls in two parts, for each of them.
    expect(far).toHaveLength(2 * 5)
  })
})

describe("the cables of the room", () => {
  const plan = {
    id: "p",
    name: "Hall",
    grid_width: 24,
    grid_height: 16,
    cell_mm: 600,
    ceiling_mm: 3000,
    background_image: null,
    background_opacity: 60,
  } as ScenePayload["plan"]
  const hole = (patch: Partial<CabinetHole>): CabinetHole => ({
    id: "h",
    label: "H1",
    side: "top",
    shape: "round",
    along_mm: 100,
    across_mm: 150,
    width_mm: 60,
    height_mm: null,
    ...patch,
  })
  const tile = (id: string, x: number, holes: CabinetHole[] = []) =>
    ({
      id,
      x,
      y: 4,
      w: 1,
      h: 1,
      orientation: 0,
      kind: "cabinet",
      cabinet: {
        id: `c${id}`,
        name: id,
        device_count: 1,
        outer_width_mm: 600,
        outer_height_mm: 800,
        outer_depth_mm: 300,
        ...sizes,
        holes,
      } as unknown as SceneCabinet,
    }) as unknown as SceneTile
  const run = (holes: CabinetHole[]) => {
    const scene = {
      plan,
      tiles: [tile("a", 4, holes), tile("b", 9)],
      trays: [],
      raised_floors: [],
    } as unknown as ScenePayload
    const cp = {
      id: "c1",
      label: "",
      color: "",
      type: "cat6",
      a_tiles: ["a"],
      b_tiles: ["b"],
      a_points: [{ device: "x", port: "1" }],
      b_points: [{ device: "y", port: "1" }],
      tray_ids: [],
    } as unknown as FloorPlanCablePath
    const entries = roomCabinetEntries(scene, [cp])
    const pts = cableRun(
      scene,
      new Map(),
      cp,
      null,
      null,
      null,
      entries
    )!.points
    return { entry: entries.get("a")!.get("c1")!, pts, scene }
  }

  it("start in the hole of the cabinet", () => {
    const { entry, pts, scene } = run([hole({})])
    expect(entry.hole).toBe("h")
    expect(entry.from).toBe("over")
    const { centre } = tileWorldPose(plan, scene.tiles[0])
    // 100 mm from the left is 200 from the middle.
    expect(Math.abs(pts[0][0] - centre[0])).toBeCloseTo(0.2, 2)
    expect(pts[0][1]).toBeCloseTo(0.8, 1)
  })

  it("go straight out of a hole in the rear before they turn up", () => {
    const { entry, pts, scene } = run([
      hole({ side: "rear", along_mm: 300, across_mm: 400 }),
    ])
    expect(entry.side).toBe("rear")
    const { centre } = tileWorldPose(plan, scene.tiles[0])
    expect(Math.abs(pts[0][2] - centre[1])).toBeCloseTo(0.15, 1)
    expect(pts[0][1]).toBeCloseTo(0.4, 2)
    expect(pts[1][1]).toBeCloseTo(0.4, 1)
  })

  it("use the top of a cabinet with no holes", () => {
    const { entry, pts } = run([])
    expect(entry.hole).toBeNull()
    expect(entry.side).toBe("top")
    expect(pts[0][1]).toBeCloseTo(0.8, 1)
  })
})
