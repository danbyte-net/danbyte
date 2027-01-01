import { describe, expect, it } from "vitest"

import type { CabinetSizes } from "@/lib/api"
import { cabinetOuterMm, cabinetState } from "./cabinet-tile"

// A tile linked to a DIN-rail cabinet reads the cabinet's box: its outer
// size, else what the server draws in its place.

const box = (patch: Partial<CabinetSizes> = {}): CabinetSizes => ({
  inner_width_mm: 500,
  inner_height_mm: 600,
  outer_width_mm: 550,
  outer_height_mm: 650,
  outer_depth_mm: 200,
  ...patch,
})

describe("cabinetOuterMm", () => {
  it("reads the outer size", () => {
    expect(cabinetOuterMm(box())).toEqual({
      width: 550,
      height: 650,
      depth: 200,
    })
  })

  it("falls back as the server does: the plate plus 50, 200 deep", () => {
    const c = box({
      outer_width_mm: null,
      outer_height_mm: null,
      outer_depth_mm: null,
    })
    expect(cabinetOuterMm(c)).toEqual({ width: 550, height: 650, depth: 200 })
  })
})

describe("cabinetState", () => {
  it("is the live state of a cabinet's tile only", () => {
    const cab = {
      kind: "cabinet" as const,
      device_count: 5,
      rail_count: 2,
      check: "down" as const,
    }
    expect(cabinetState(cab)).toBe(cab)
    expect(
      cabinetState({ kind: "device", status: null, check: "up" })
    ).toBeNull()
    expect(cabinetState(undefined)).toBeNull()
  })
})
