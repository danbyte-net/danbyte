import { describe, expect, it } from "vitest"

import { cableRun, layRoom } from "./cable-trace-3d"
import { mountedLead } from "./mount-cable"
import type { ScenePayload, SceneTile } from "./world"

const tile = (id: string, x: number, drop: number) =>
  ({
    id,
    x,
    y: 9.5,
    w: 1,
    h: 1,
    orientation: 0,
    mount: "tray",
    mount_tray: "t",
    mount_drop_mm: drop,
  }) as SceneTile
const scene = {
  plan: { grid_width: 20, grid_height: 20, cell_mm: 1000, ceiling_mm: 3000 },
  tiles: [tile("a", 1, 500), tile("b", 7, 0)],
  walls: [],
  raised_floors: [],
  trays: [
    { id: "t", points: [[0, 10], [10, 10]], level: "overhead", elevation_mm: 2500 }, // prettier-ignore
  ],
} as unknown as ScenePayload
const cables = ["1", "2", "3", "4", "5"].map((id) => ({
  id,
  label: "",
  color: "",
  type: "cat6",
  a_tiles: ["a"],
  b_tiles: ["b"],
  a_points: [],
  b_points: [],
  tray_ids: ["t"],
}))

describe("a hanging device's cable in a tray", () => {
  const lay = layRoom(scene, new Map(), cables)
  const runs = cables.map((c) =>
    cableRun(scene, new Map(), c, null, null, lay)!
  )

  it("has a place of its own", () => {
    expect(lay.cables.size).toBe(5)
    for (const r of runs) expect(r.laid).toBeGreaterThan(0)
    const across = runs.map((r) => {
      const p = r.points.reduce((a, q) =>
        Math.abs(q[0] - 4.5) < Math.abs(a[0] - 4.5) ? q : a
      )
      return p[2]
    })
    across.sort((a, b) => a - b)
    for (let i = 1; i < 5; i++)
      expect(across[i] - across[i - 1]).toBeGreaterThan(0.006)
  })

  it("climbs along the pole to under the tray, and only then goes aside", () => {
    const { rail } = mountedLead(scene, scene.tiles[0], null)!
    for (const r of runs) {
      expect(r.points[0][1]).toBeCloseTo(2, 0)
      for (const p of r.points)
        if (p[1] < 2.3)
          expect(Math.hypot(p[0] - rail.x, p[2] - rail.z)).toBeLessThan(0.03)
      // Never through the tray's bottom.
      for (const p of r.points)
        if (Math.abs(p[2] - 10) < 0.09)
          expect(p[1] < 2.455 || p[1] > 2.46).toBe(true)
    }
  })
})
