import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { tightestBend } from "@/lib/cord-run"

import { cableRun, layRoom, softTurn } from "./cable-trace-3d"
import {
  BUNDLE_CABLES,
  bundleOffsets,
  flatColumns,
  roundColumns,
} from "./tray-drop"
import type { V3 } from "./tray-drop"
import type { ScenePayload, SceneTile } from "./world"

const DIA = 0.0061
const BEND = 4 * DIA
const ROOF = 0.1 + 42 * 0.04445 + 0.03

const entry = (key: string, y: number, surface = "top") => ({
  key,
  kind: "entry",
  surface,
  subkind: "brush",
  geo: { x: 0, y, z: surface === "top" ? 1997 : 0, w: 200, d: 80 },
})
const rack = (id: string, x: number, pathways: object[], frame?: string) =>
  ({
    id,
    x,
    y: 5,
    w: 1,
    h: 2,
    orientation: 0,
    rack: {
      id: `rack-${id}`,
      u_height: 42,
      starting_unit: 1,
      width: 19,
      outer_width_mm: 600,
      outer_depth_mm: 1200,
      pathways,
      look: frame ? { frame } : undefined,
      devices: [
        {
          id: `d-${id}`,
          position: 40,
          u_height: 1,
          face: "front",
          is_full_depth: true,
        },
      ],
    },
  }) as unknown as SceneTile

/** Two racks 1.2 m deep, front to -z, and a tray `gap` over (under) them,
 * `z` cells from the front. */
function room(
  gap: number,
  z: number,
  n: number,
  pathways: object[] = [
    entry("front", 180),
    entry("rear", 1020),
    entry("floor", 1020, "bottom"),
  ],
  type = "cat6",
  frame?: string
) {
  const under = gap < 0
  const scene = {
    plan: { grid_width: 20, grid_height: 20, cell_mm: 600, ceiling_mm: 5000 },
    tiles: [rack("a", 3, pathways, frame), rack("b", 12, pathways, frame)],
    walls: [],
    raised_floors: [],
    trays: [
      {
        id: "t",
        points: [
          [1, 5 + z],
          [16, 5 + z],
        ],
        level: under ? "underfloor" : "overhead",
        // Its middle; the gap is to its bottom.
        elevation_mm: Math.round(under ? gap * 1000 : (ROOF + gap) * 1000 + 50),
      },
    ],
  } as unknown as ScenePayload
  const cables = Array.from({ length: n }, (_, i) => ({
    id: `c${i}`,
    label: "",
    color: "",
    type,
    a_tiles: ["a"],
    b_tiles: ["b"],
    a_points: [{ device: "d-a", port: `p${i}` }],
    b_points: [{ device: "d-b", port: `p${i}` }],
    tray_ids: ["t"],
  })) as unknown as Parameters<typeof cableRun>[2][]
  const sites = new Map(
    scene.tiles.map((tile) => [tile.rack!.devices[0].id, { tile, devIndex: 0 }])
  )
  const lay = layRoom(scene, sites, cables)
  return {
    lay,
    runs: cables.map((c) => cableRun(scene, sites, c, null, null, lay)!.points),
    drops: cables.map((c) => lay.cables.get(c.id)!.exits[0]),
  }
}

/** The least distance between two lines, every 5 mm of the first. */
function apart(a: V3[], b: V3[]) {
  const line = b.map((p) => new THREE.Vector3(...p))
  const seg = new THREE.Line3()
  const on = new THREE.Vector3()
  let min = Infinity
  for (let i = 1; i < a.length; i++) {
    const [p, q] = [a[i - 1], a[i]].map((x) => new THREE.Vector3(...x))
    const n = Math.ceil(p.distanceTo(q) / 0.005) || 1
    for (let k = 0; k <= n; k++) {
      const x = p.clone().lerp(q, k / n)
      for (let j = 1; j < line.length; j++) {
        seg.set(line[j - 1], line[j]).closestPointToPoint(x, true, on)
        min = Math.min(min, on.distanceTo(x))
      }
    }
  }
  return min
}
const nearest = (lines: V3[][]) => {
  let min = Infinity
  for (let i = 0; i < lines.length; i++)
    for (let j = 0; j < i; j++) min = Math.min(min, apart(lines[i], lines[j]))
  return min
}
/** Metres of a line that go straight up or down, within 6 degrees. */
const upright = (line: V3[]) => {
  let sum = 0
  for (let i = 1; i < line.length; i++) {
    const [a, b] = [line[i - 1], line[i]]
    const l = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
    if (Math.abs(b[1] - a[1]) > l * 0.9945) sum += l
  }
  return sum
}

// Over the rear edge of a rack 2 cells deep, and its rear opening at 1.7.
const REAR = 1.85

describe.each([0.2, 0.35, 1, 2])("the drop to a rack %s m below", (gap) => {
  it.each([1, 24, 60])("goes straight down in and keeps %s apart", (n) => {
    const { runs, drops } = room(gap, REAR, n)
    for (const d of drops) {
      const end = d[d.length - 1]
      // Upright into the opening at the back.
      expect(end[1]).toBeCloseTo(ROOF, 3)
      expect(Math.abs(end[2] - (5 * 0.6 + 1.02))).toBeLessThan(0.04)
      expect(Math.abs(end[0] - 3.5 * 0.6)).toBeLessThan(0.1)
      if (gap >= 1) expect(upright(d)).toBeGreaterThan(gap * 0.55)
      // The corner before the line is rounded on the way to the tray.
      expect(tightestBend(d.slice(1))).toBeGreaterThan(BEND * 0.95)
    }
    expect(nearest(drops.map((d) => d.slice(1)))).toBeGreaterThan(DIA * 0.93)
    // It goes on below the roof, and none ends on top of it.
    for (const r of runs) {
      expect(r[0][1]).toBeLessThan(ROOF - 0.05)
      expect(r[r.length - 1][1]).toBeLessThan(ROOF - 0.05)
    }
  })
})

describe("the way aside", () => {
  it("takes the opening nearest to the tray", () => {
    const front = room(0.35, 0.3, 4).drops
    for (const d of front)
      expect(Math.abs(d[d.length - 1][2] - (3 + 0.18))).toBeLessThan(0.04)
  })

  it("lies along the roof when the opening is not near, none crossing", () => {
    const { drops } = room(0.35, REAR, 24, [entry("front", 180)])
    expect(nearest(drops.map((d) => d.slice(1)))).toBeGreaterThan(DIA * 0.93)
    for (const d of drops) {
      expect(tightestBend(d.slice(1))).toBeGreaterThan(BEND * 0.95)
      expect(d[d.length - 1][1]).toBeCloseTo(ROOF, 3)
      // Between the tray and the opening it is just over the roof.
      const mid = d.filter((p) => p[2] > 3.35 && p[2] < 3.8)
      expect(mid.length).toBeGreaterThan(2)
      for (const p of mid) {
        expect(p[1]).toBeGreaterThan(ROOF + DIA / 2)
        expect(p[1]).toBeLessThan(ROOF + 0.1)
      }
    }
  })

  it("lies along the side of an open frame to the corner it goes down", () => {
    // The ports are at the back, the tray is over the front.
    const { drops } = room(1, 0.3, 12, [], "cat6", "4-post")
    expect(nearest(drops.map((d) => d.slice(1)))).toBeGreaterThan(DIA * 0.93)
    for (const d of drops) {
      const mid = d.filter((p) => p[2] > 3.5 && p[2] < 3.9)
      expect(mid.length).toBeGreaterThan(2)
      for (const p of mid) expect(p[1]).toBeLessThan(ROOF + 0.12)
      expect(d[d.length - 1][2]).toBeGreaterThan(3 + 1.1)
    }
  })

  it("goes in at the rear edge of a cabinet without an opening", () => {
    for (const d of room(1, REAR, 6, []).drops)
      expect(d[d.length - 1][2]).toBeCloseTo(3 + 1.16, 1)
  })

  it("comes up through the floor from a tray under it", () => {
    const { runs, drops } = room(-0.4, 1.2, 24)
    expect(nearest(drops)).toBeGreaterThan(DIA * 0.9)
    for (const d of drops) {
      expect(d[d.length - 1][1]).toBeCloseTo(0, 3)
      expect(tightestBend(d)).toBeGreaterThan(BEND * 0.95)
    }
    for (const r of runs) expect(r[0][1]).toBeGreaterThan(1)
  })
})

describe("the bundle", () => {
  it("is round, in whole stacks", () => {
    for (let n = 1; n <= BUNDLE_CABLES; n++)
      for (const rows of [1, 2, 3]) {
        const cols = roundColumns(n, rows)
        expect(cols.reduce((a, b) => a + b, 0)).toBe(n)
        const at = bundleOffsets(n * rows, rows, 1, cols)
        expect(at).toHaveLength(n * rows)
        let min = Infinity
        for (let i = 0; i < at.length; i++)
          for (let j = 0; j < i; j++)
            min = Math.min(
              min,
              Math.hypot(at[i][0] - at[j][0], at[i][1] - at[j][1])
            )
        expect(min).toBeGreaterThan(0.999)
      }
    const at = bundleOffsets(61, 1, 1, roundColumns(61, 1))
    const size = (k: 0 | 1) =>
      Math.max(...at.map((o) => o[k])) - Math.min(...at.map((o) => o[k]))
    expect(size(0) / size(1)).toBeGreaterThan(0.7)
    expect(size(0) / size(1)).toBeLessThan(1.4)
    expect(flatColumns(7, 3)).toEqual([3, 3, 1])
  })
})

describe("softTurn", () => {
  it("bends no tighter than asked, whichever way the port faces", () => {
    for (const u of [
      [1, 0, 0],
      [0, 0, -1],
      [0, -1, 0],
      [-0.7, 0.7, 0],
    ] as V3[]) {
      const line = softTurn([0, 0, 0], u, [0.02, 0.12, 0.01], [0, 1, 0], BEND)
      expect(tightestBend(line)).toBeGreaterThan(BEND * 0.75)
    }
  })
})
