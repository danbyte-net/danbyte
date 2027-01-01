import { describe, expect, it } from "vitest"

import { inTheWay, lineUp, moved, overlapsOf, rowOf } from "./rack-rows"
import type { RowItem, RowKeep, RowWall } from "./rack-rows"
import cases from "./rack-rows.cases.json"

interface Case {
  name: string
  cell: number
  grid: [number, number]
  items: RowItem[]
  anchor: string
  keep: RowKeep
  gap_mm: number
  others: RowItem[]
  walls: RowWall[]
  expect: {
    overlaps: unknown
    row: string[]
    places: RowItem[]
    in_the_way: unknown
  }
}

// The cases api/tests_rack_rows.py runs on the server's twin.
describe("rows of racks", () => {
  for (const c of cases.cases as unknown as Case[])
    it(c.name, () => {
      expect(overlapsOf(c.items, c.cell)).toEqual(c.expect.overlaps)
      const row = rowOf(
        c.items.find((t) => t.id === c.anchor)!,
        c.items,
        c.cell
      )
      expect(row.map((t) => t.id)).toEqual(c.expect.row)
      const after = lineUp(row, c.cell, c.keep, c.gap_mm)
      after.forEach((t, i) => {
        const want = c.expect.places[i]
        expect([t.id, t.deg]).toEqual([want.id, want.deg])
        for (const k of ["x", "y", "w", "h"] as const)
          expect(Math.abs(t[k] - want[k])).toBeLessThan(0.0011)
      })
      expect(overlapsOf(after, c.cell)).toEqual([])
      const mine = new Set(row.map((t) => t.id))
      expect(
        inTheWay(
          row,
          after,
          [...c.items.filter((t) => !mine.has(t.id)), ...c.others],
          c.walls,
          c.cell,
          c.grid
        )
      ).toEqual(c.expect.in_the_way)
      const again = lineUp(after, c.cell, c.keep, c.gap_mm)
      expect(after.some((t, i) => moved(t, again[i]))).toBe(false)
    })

  it("lists the overlaps of a big hall at once", () => {
    const items: RowItem[] = Array.from({ length: 4000 }, (_, i) => ({
      id: `r${i}`,
      x: i % 80,
      y: Math.floor(i / 80) * 4,
      w: 1,
      h: 2,
      deg: 0,
      size: [800, 1000],
    }))
    const t0 = performance.now()
    expect(overlapsOf(items, 600)).toHaveLength(79 * 50)
    expect(performance.now() - t0).toBeLessThan(500)
  })
})
