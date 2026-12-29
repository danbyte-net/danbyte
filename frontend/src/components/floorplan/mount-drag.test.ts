import { describe, expect, it } from "vitest"

import type { FloorPlanTile } from "@/lib/api"

import type { ScenePayload } from "../floorplan3d/world"

import { dragMounted, dragPole, heightOn, onLevel } from "./mount-drag"
import type { DragRoom } from "./mount-drag"
import type { FrameTile } from "./mount-frame"
import { sceneDrafter } from "./scene-draft"
import { sub, unit } from "./vec"
import type { Vec3 } from "./vec"

// Dragging what hangs, in the 3D editor, and the draft drawn in the room.

const room = (over: Partial<DragRoom["plan"]> = {}): DragRoom => ({
  plan: {
    cell_mm: 1000,
    ceiling_mm: 3000,
    grid_width: 20,
    grid_height: 20,
    ...over,
  },
  walls: [{ points: [[0, 5], [10, 5]], thickness_mm: 200 }], // prettier-ignore
  trays: [
    { id: "t", points: [[0, 10], [10, 10]], level: "overhead", elevation_mm: 2500 }, // prettier-ignore
    { id: "u", points: [[0, 14], [10, 14]], level: "overhead", elevation_mm: 2500 }, // prettier-ignore
  ],
})
const tile = (over: Partial<FrameTile>): FrameTile => ({
  x: 3,
  y: 3,
  w: 1,
  h: 1,
  orientation: 0,
  ...over,
})
const EYE: Vec3 = [6, 1.6, 18]
const at = (p: Vec3) => ({ o: EYE, d: unit(sub(p, EYE)) })

describe("a device dragged where it hangs", () => {
  it("moves over the ceiling, on the grid", () => {
    const to = dragMounted(room(), tile({ mount: "ceiling" }), at([7.6, 3, 8.4])) // prettier-ignore
    expect(to).toEqual({ x: 7, y: 8 })
  })

  it("stops on the half cells of a free plan, Alt moves freely", () => {
    const free = room({ layout_mode: "free" })
    const t = tile({ mount: "ceiling" })
    const ray = at([7.62, 3, 8.41])
    expect(dragMounted(free, t, ray)).toEqual({ x: 7, y: 8 })
    const loose = dragMounted(free, t, ray, { free: true })!
    expect(loose.x).toBeCloseTo(7.12)
    expect(loose.y).toBeCloseTo(7.91)
  })

  it("keeps where it was taken hold of", () => {
    const to = dragMounted(room(), tile({ mount: "ceiling" }), at([7.6, 3, 8.4]), { offset: [1, 0, 0] }) // prettier-ignore
    expect(to).toEqual({ x: 6, y: 8 })
  })

  it("moves along a wall and up it, and stops at the wall's end", () => {
    const t = tile({ mount: "wall", y: 5, orientation: 180 })
    const on = dragMounted(room(), t, at([6.5, 2.2, 5.1]))!
    expect(on).toMatchObject({ x: 6, mount_height_mm: 2200 })
    const past = dragMounted(room(), t, at([14, 1, 5.1]))!
    expect(past.x).toBeLessThanOrEqual(10)
  })

  it("runs along its tray and jumps to another one", () => {
    const t = tile({ mount: "tray", mount_tray: "t", y: 9.5 })
    const along = dragMounted(room(), t, at([6.2, 2.45, 10.3]))!
    expect(along).not.toHaveProperty("mount_tray")
    const other = dragMounted(room(), t, at([6.2, 2.45, 13.8]))!
    expect(other.mount_tray).toBe("u")
  })

  it("sets a pole's length, in steps, and none at the ceiling", () => {
    const t = tile({ mount: "ceiling" })
    expect(dragPole(room(), t, at([3.5, 2.004, 3.5]))).toEqual({
      mount_drop_mm: 1000,
    })
    expect(dragPole(room(), t, at([3.5, 3.4, 3.5]))).toEqual({
      mount_drop_mm: null,
    })
  })

  it("has no answer behind the eye", () => {
    expect(onLevel({ o: [0, 1, 0], d: [0, -1, 0] }, 3)).toBeNull()
    expect(heightOn({ o: [0, 1, 0], d: [0, -1, 0] }, [1, 1, 1])).toBeNull()
  })
})

describe("the draft in the room", () => {
  const saved = {
    plan: { cell_mm: 1000, ceiling_mm: 3000 },
    tiles: [
      { id: "a", x: 1, y: 1, w: 1, h: 1, orientation: 0, status: "active", label: "", kind: "device", color: "", is_zone: false, has_fov: false, type_name: "", device: { id: "d1", name: "cam" }, device_name: "cam", rack: null, mount: "ceiling", mount_side: "under", mount_tilt: 0 }, // prettier-ignore
      { id: "b", x: 5, y: 1, w: 1, h: 1, orientation: 0, status: "active", label: "", kind: "other", color: "", is_zone: false, has_fov: false, type_name: "", rack: null, mount: "floor", mount_side: "under", mount_tilt: 0 }, // prettier-ignore
    ],
    walls: [],
    trays: [],
    raised_floors: [],
  } as unknown as ScenePayload
  const row = (id: string, over: Partial<FloorPlanTile> = {}) =>
    ({
      id,
      x: id === "a" ? 1 : 5,
      y: 1,
      width: 1,
      height: 1,
      orientation: 0,
      status: "active",
      label: "",
      color: "",
      tile_type: null,
      role_type: null,
      link_kind: "",
      linked: id === "a" ? { id: "d1", kind: "device", name: "cam" } : null,
      mount: id === "a" ? "ceiling" : "floor",
      ...over,
    }) as unknown as FloorPlanTile

  it("is the saved room itself while nothing changed", () => {
    const lay = sceneDrafter()
    const out = lay(saved, [row("a"), row("b")], [])
    expect(out.tiles[0]).toBe(saved.tiles[0])
    expect(out.tiles[1]).toBe(saved.tiles[1])
  })

  it("makes only the changed tile new, its device kept", () => {
    const lay = sceneDrafter()
    const b = row("b")
    lay(saved, [row("a"), b], [])
    const out = lay(saved, [row("a", { x: 3, aim_pan: 20 }), b], [])
    expect(out.tiles[0]).toMatchObject({ x: 3, aim_pan: 20 })
    expect(out.tiles[0].device).toBe(saved.tiles[0].device)
    expect(out.tiles[1]).toBe(saved.tiles[1])
  })

  it("leaves a deleted tile out and draws a new one", () => {
    const lay = sceneDrafter()
    const out = lay(saved, [row("b"), row("n", { x: 9 })], [])
    expect(out.tiles.map((t) => t.id)).toEqual(["b", "n"])
  })
})
