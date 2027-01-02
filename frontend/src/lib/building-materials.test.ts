import { describe, expect, it } from "vitest"

import type { BuildingMaterialRef } from "@/lib/api"
import { drawnWalls, materialColor } from "./building-materials"

const mat = (over: Partial<BuildingMaterialRef> = {}): BuildingMaterialRef => ({
  id: "m",
  name: "Concrete",
  texture: "concrete",
  color: "",
  thickness_mm: 200,
  ...over,
})
type Wall = Parameters<typeof drawnWalls>[0][number]
const wall = (over: Partial<Wall> = {}): Wall => ({
  material: null,
  thickness_mm: null,
  ...over,
})

describe("drawnWalls", () => {
  it("leaves walls alone on a plan without a material", () => {
    const w = wall()
    expect(drawnWalls([w], { wall_material: null })[0]).toBe(w)
    expect(drawnWalls([w], undefined)[0]).toBe(w)
  })

  it("gives a blank wall the plan's material and its thickness", () => {
    const [w] = drawnWalls([wall()], { wall_material: mat() })
    expect(w.material?.name).toBe("Concrete")
    expect(w.thickness_mm).toBe(200)
  })

  it("keeps the wall's own material and thickness", () => {
    const glass = mat({ id: "g", texture: "glass", thickness_mm: 12 })
    const [a, b] = drawnWalls(
      [wall({ material: glass }), wall({ thickness_mm: 300 })],
      { wall_material: mat() }
    )
    expect([a.material?.id, a.thickness_mm]).toEqual(["g", 12])
    expect([b.material?.id, b.thickness_mm]).toEqual(["m", 300])
  })
})

describe("materialColor", () => {
  it("takes the wall's own, then the material's, then the texture's", () => {
    expect(materialColor("#111111", mat({ color: "#222222" }))).toBe("#111111")
    expect(materialColor("", mat({ color: "#222222" }))).toBe("#222222")
    expect(materialColor("", mat())).toBe("#a3a3a0")
    expect(materialColor("", null)).toBeNull()
  })
})
