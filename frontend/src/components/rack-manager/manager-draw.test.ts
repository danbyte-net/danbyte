import { describe, expect, it } from "vitest"

import { drawingOf, pathOf, targetAt } from "./manager-draw"
import { draftOf, toOpening, toWayOut } from "./manager-edit"
import { manager } from "./manager-fixture"

const m = manager()
const start = draftOf(m)
const W = 1000
const draw = (d = start, of = m) => drawingOf(of, d, W)
const cable = (id: string, d = start) =>
  draw(d).cables.find((c) => c.id === id)!
const gap = (name: string) => draw().gaps.find((g) => g.name === name)!

describe("the drawing of a manager", () => {
  it("leads a cable from its port through its opening to its side", () => {
    const c = cable("c1")
    const port = draw().ports.find((p) => p.cable === "c1")!
    expect(c.points[0]).toEqual([port.x, port.y])
    expect(Math.abs(c.ins.A![0] - gap("top:1").x)).toBeLessThan(
      gap("top:1").w / 2
    )
    expect(c.out![0]).toBeLessThan(W / 4)
    expect(cable("c4").out![0]).toBeGreaterThan((3 * W) / 4)
  })

  it("follows what was chosen", () => {
    const d = toOpening(m, start, ["c1"], "top:3")
    expect(cable("c1", d).ins.A![0]).toBeCloseTo(gap("top:3").x)
    const over = toWayOut(m, start, ["c1"], "right", null)
    expect(cable("c1", over).out![0]).toBeGreaterThan((3 * W) / 4)
  })

  it("gives cables beside each other their own lane and port", () => {
    const d = draw()
    const lanes = d.cables.filter((c) => c.out![0] < 500).map((c) => c.out![1])
    expect(new Set(lanes).size).toBe(lanes.length)
    const ports = d.ports.map((p) => `${p.x} ${p.y}`)
    expect(new Set(ports).size).toBe(ports.length)
    for (const c of d.cables)
      for (const [x, y] of c.points) {
        expect(x).toBeGreaterThanOrEqual(0)
        expect(x).toBeLessThanOrEqual(W)
        expect(y).toBeGreaterThanOrEqual(0)
        expect(y).toBeLessThanOrEqual(d.height)
      }
  })

  it("straps what leaves together", () => {
    expect(draw().straps.map((s) => s.out)).toEqual(["left", "right"])
  })

  it("ends a cable to the rear in the brush, without its other port", () => {
    const end = m.cables[0].ends[0]
    const brush = manager({
      openings: [],
      ways_out: [
        {
          way_out: "rear",
          label: "Through to the rear",
          width_mm: 300,
          height_mm: 20,
          usable_mm2: 2400,
        },
      ],
      cables: [
        {
          ...m.cables[0],
          way_out: "rear",
          auto_way_out: "rear",
          ends: [
            { ...end, x_mm: -200, auto_opening: null },
            { ...end, end: "B", behind: true },
          ],
        },
      ],
    })
    const d = draw(draftOf(brush), brush)
    const zone = d.zones[0]
    const [x, y] = d.cables[0].out!
    expect(d.ports).toHaveLength(1)
    expect(x).toBeGreaterThan(zone.x)
    expect(y).toBeGreaterThan(zone.y)
    expect(y).toBeLessThan(zone.y + zone.h)
  })

  it("shows a cable coming back from the side to its other port", () => {
    const end = m.cables[0].ends[0]
    const two = manager({
      cables: [
        {
          ...m.cables[0],
          ends: [end, { ...end, end: "B", side: "bottom", x_mm: 100 }],
        },
      ],
    })
    const d = draw(draftOf(two), two)
    const port = d.ports[1]
    expect(d.cables[0].out![0]).toBeLessThan(W / 4)
    expect(d.cables[0].back[0][0]).toBeLessThan(W / 4)
    expect(d.cables[0].back.at(-1)).toEqual([port.x, port.y])
  })

  it("places ports whose place is not known", () => {
    const loose = manager({
      cables: m.cables.map((c) => ({
        ...c,
        ends: c.ends.map((e) => ({ ...e, x_mm: null })),
      })),
    })
    const xs = draw(draftOf(loose), loose).ports.map((p) => p.x)
    expect(new Set(xs).size).toBe(6)
  })
})

describe("what a dragged cable is over", () => {
  const all = {
    sides: new Set(["top", "bottom"] as const),
    outs: new Set(["left", "right"] as const),
  }
  const d = draw()
  const g = gap("top:2")

  const from = { x: 500, out: "left" } as const

  it("is the nearest opening it may use", () => {
    const hit = { kind: "opening", name: "top:2" }
    expect(targetAt(d, g.x + 10, g.y, all, from)).toEqual(hit)
    expect(
      targetAt(
        d,
        g.x,
        g.y,
        { ...all, sides: new Set(["bottom"] as const) },
        from
      )
    ).toBeNull()
  })

  it("is a side it may leave by", () => {
    const y = d.box.y + 20
    expect(targetAt(d, 20, y, all, from)).toEqual({ kind: "out", out: "left" })
    expect(targetAt(d, 20, y, { ...all, outs: new Set() }, from)).toBeNull()
    expect(targetAt(d, 20, d.height + 300, all, from)).toBeNull()
  })

  it("is the side it is pulled towards, a little is enough", () => {
    const y = d.box.y + d.box.h / 2
    const pulled = (by: number) => targetAt(d, from.x + by, y, all, from)
    expect(pulled(20)).toBeNull()
    expect(pulled(40)).toEqual({ kind: "out", out: "right" })
    expect(pulled(-40)).toEqual({ kind: "out", out: "left" })
  })
})

it("rounds the corners of a line", () => {
  expect(pathOf([])).toBe("")
  expect(
    pathOf([
      [0, 0],
      [0, 20],
      [20, 20],
    ])
  ).toBe("M0 0L0 11Q0 20 9 20L20 20")
})
