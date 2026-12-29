import { describe, expect, it } from "vitest"

import { arrange, lanesOn, layTray } from "./tray-lanes"
import type { Lane, LaneCable, LaneTray, Placed } from "./tray-lanes"
import cases from "./tray-lanes.cases.json"

interface Case {
  name: string
  lanes: Lane[]
  trays: (LaneTray & { width: number; height: number })[]
  cables: LaneCable[]
  placed: Placed[]
  want: {
    lane: string
    x: number
    width: number
    full: number
    too_full: boolean
    cables: [string, number, number][]
    rings: [number, string | null, number, number, number][]
  }[][]
}

// The same as api/tests_tray_lay.py, which also writes them.
describe("lanes laid out as the server does", () => {
  for (const c of cases as unknown as Case[])
    it(c.name, () => {
      const held = arrange(c.lanes, c.trays, c.cables, c.placed)
      const byId = new Map(c.cables.map((x) => [x.id, x]))
      c.trays.forEach((t, i) => {
        const got = layTray(
          t.width,
          t.height,
          lanesOn(c.lanes, t.lanes),
          held[t.id],
          byId
        )
        expect(got.map((l) => l.lane)).toEqual(c.want[i].map((l) => l.lane))
        got.forEach((l, k) => {
          const want = c.want[i][k]
          expect(l.x).toBeCloseTo(want.x, 3)
          expect(l.width).toBeCloseTo(want.width, 3)
          expect(l.full).toBeCloseTo(want.full, 3)
          expect(l.tooFull).toBe(want.too_full)
          expect(l.cables.map((x) => x.id)).toEqual(
            want.cables.map((x) => x[0])
          )
          l.cables.forEach((x, n) => {
            expect(x.x).toBeCloseTo(want.cables[n][1], 3)
            expect(x.y).toBeCloseTo(want.cables[n][2], 3)
          })
          expect(l.rings.map((r) => [r.number, r.id])).toEqual(
            want.rings.map((r) => [r[0], r[1]])
          )
          l.rings.forEach((r, n) =>
            expect(r.r).toBeCloseTo(want.rings[n][4], 3)
          )
        })
      })
    })
})
