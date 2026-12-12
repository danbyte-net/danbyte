import { describe, expect, it } from "vitest"

import {
  flooredRadius,
  startSweep,
  meanFace,
  SWEEP_MS,
  SweepClock,
  traceBox,
  traceChain,
  traceHops,
  traceTubeGeometry,
  TRACE_RADIAL,
} from "./trace-path"
import type { TraceLink, TracePart } from "./trace-path"
import type { Vec3 } from "./way-geometry"

const part = (
  key: string,
  cableId: string,
  points: Vec3[],
  rank = 1,
  radius = 0.003
): TracePart => ({ key, cableId, points, radius, rank })

describe("the trace tube", () => {
  it("merges every piece into one geometry with its place along the trace", () => {
    const chain = traceChain(
      [
        part(
          "way:a",
          "c1",
          [
            [0, 0, 0],
            [0, 1, 0],
          ],
          0
        ),
        part("run:c1", "c1", [
          [0, 1, 0],
          [1, 1, 0],
          [2, 1, 0],
        ]),
      ],
      null,
      "c1"
    )
    expect(chain.length).toBeCloseTo(3)
    const g = traceTubeGeometry(chain)!
    // One ring per point of both pieces, one index buffer: one draw call.
    expect(g.getAttribute("position").count).toBe(5 * TRACE_RADIAL)
    expect(g.index!.count / 3).toBe((1 + 2) * TRACE_RADIAL * 2)
    expect(g.groups).toHaveLength(0)
    const t = g.getAttribute("aT")
    expect(t.getX(0)).toBe(0)
    expect(t.getX(t.count - 1)).toBeCloseTo(1)
    // The vertices sit on the centre line; the shader pushes them out.
    const p = g.getAttribute("position")
    expect([p.getX(0), p.getY(0), p.getZ(0)]).toEqual([0, 0, 0])
    expect(g.getAttribute("aRadius").getX(0)).toBeCloseTo(0.003)
    const ring = g.getAttribute("aRing")
    expect(Math.hypot(ring.getX(0), ring.getY(0), ring.getZ(0))).toBeCloseTo(1)
  })

  it("is null with nothing drawn", () => {
    expect(traceTubeGeometry({ pieces: [], length: 0 })).toBeNull()
  })

  it("never draws thinner than the screen floor, nor the cable thinner", () => {
    const fov = (50 * Math.PI) / 180
    // Up close a 3 mm jacket is wider than 3 px: its real size.
    expect(flooredRadius(0.003, 3, 0.3, fov, 1000)).toBe(0.003)
    // Across the hall it would be sub-pixel: held at 3 px (6 px across).
    const far = flooredRadius(0.003, 3, 30, fov, 1000)
    const perPx = (2 * Math.tan(fov / 2) * 30) / 1000
    expect(far).toBeCloseTo(3 * perPx)
    expect(far).toBeGreaterThan(0.003)
  })
})

describe("the trace's order, ends and hops", () => {
  // switch:1 --c1--> panel F1/R1 --c2--> panel F2/R2 --c3--> server:eth0
  const link: TraceLink = {
    chips: [
      { device: "sw1", ports: ["1"] },
      { device: "pp1", ports: ["F1", "R1"] },
      { device: "pp2", ports: ["R2", "F2"] },
      { device: "srv", ports: ["eth0"] },
    ],
    cables: ["c1", "c2", "c3"],
  }
  // c2 is recorded B → A relative to the walk: it must be turned round.
  const parts = [
    part("run:c1", "c1", [
      [0, 0, 0],
      [1, 0, 0],
    ]),
    part("run:c2", "c2", [
      [3, 0, 0],
      [1.1, 0, 0],
    ]),
    part("run:c3", "c3", [
      [3.1, 0, 0],
      [5, 0, 0],
    ]),
  ]

  it("numbers the pass-through panels between the two ends", () => {
    const chain = traceChain(parts, link, "c1")
    expect(chain.stops.map((s) => s.name)).toEqual(["A", "1", "2", "B"])
    expect(chain.stops[0]).toMatchObject({
      kind: "end",
      device: "sw1",
      port: "1",
      at: [0, 0, 0],
    })
    expect(chain.stops[1]).toMatchObject({
      kind: "hop",
      device: "pp1",
      port: "F1 ⇄ R1",
    })
    // A hop sits between the cables that meet at its panel.
    expect(chain.stops[1].at![0]).toBeCloseTo(1.05)
    expect(chain.stops[2].at![0]).toBeCloseTo(3.05)
    expect(chain.stops[3]).toMatchObject({ device: "srv", at: [5, 0, 0] })
    // The turned cable runs on from the one before.
    expect(chain.pieces[1].points[0]).toEqual([1.1, 0, 0])
    expect(traceHops(chain.stops).map((s) => s.device)).toEqual(["pp1", "pp2"])
  })

  it("keeps the picked cable's A end as the trace's A", () => {
    // Picking c3, recorded srv → pp2: the trace turns to start at srv.
    const flipped = parts.map((p) =>
      p.cableId === "c3" ? { ...p, points: [...p.points].reverse() } : p
    )
    const chain = traceChain(flipped, link, "c3")
    expect(chain.stops[0]).toMatchObject({ name: "A", device: "srv" })
    expect(chain.stops.at(-1)).toMatchObject({ name: "B", device: "sw1" })
    expect(chain.pieces[0].points[0]).toEqual([5, 0, 0])
  })

  it("turns a walk that starts at the far end, by the devices' names", () => {
    // The walk starts at a panel's uncabled rear port: B side first.
    const walk: TraceLink = {
      chips: [
        { device: "pp9", ports: ["R2", "F2"] },
        { device: "sw1", ports: ["2"] },
      ],
      cables: ["c1"],
    }
    const one = {
      ...part("run:c1", "c1", [
        [0, 0, 0],
        [2, 0, 0],
      ]),
      aLabel: "sw1 · 2",
      bLabel: "pp9 · F2",
    }
    const chain = traceChain([one], walk, "c1")
    expect(chain.stops).toEqual([
      {
        kind: "end",
        name: "A",
        device: "sw1",
        port: "2",
        at: [0, 0, 0],
        face: null,
      },
      {
        kind: "end",
        name: "B",
        device: "pp9",
        port: "F2",
        at: [2, 0, 0],
        face: null,
      },
    ])
  })

  it("leaves a hop with no cable drawn here unplaced, and skips it", () => {
    const chain = traceChain(parts.slice(0, 1), link, "c1")
    expect(chain.stops[2].at).toBeNull()
    expect(traceHops(chain.stops).map((s) => s.name)).toEqual(["1"])
  })

  it("is the picked cable alone, A to B, without a trace", () => {
    const one = {
      ...part("run:c1", "c1", [
        [0, 0, 0],
        [2, 0, 0],
      ]),
      aLabel: "sw1 · 1",
      bLabel: "pp1 · F1",
    }
    const chain = traceChain([one], null, "c1")
    expect(chain.stops).toEqual([
      {
        kind: "end",
        name: "A",
        device: "sw1",
        port: "1",
        at: [0, 0, 0],
        face: null,
      },
      {
        kind: "end",
        name: "B",
        device: "pp1",
        port: "F1",
        at: [2, 0, 0],
        face: null,
      },
    ])
    expect(traceHops(chain.stops)).toEqual([])
    expect(traceBox(chain)).toEqual({ min: [0, 0, 0], max: [2, 0, 0] })
  })

  it("orders a cable's own stretches: A's way, the room's run, B's way", () => {
    const chain = traceChain(
      [
        part(
          "way:b",
          "c1",
          [
            [2, 0, 0],
            [2, -1, 0],
          ],
          2
        ),
        part(
          "run:c1",
          "c1",
          [
            [0, 0, 0],
            [2, 0, 0],
          ],
          1
        ),
        part(
          "way:a",
          "c1",
          [
            [0, -1, 0],
            [0, 0, 0],
          ],
          0
        ),
      ],
      null,
      "c1"
    )
    expect(chain.stops[0].at).toEqual([0, -1, 0])
    expect(chain.stops[1].at).toEqual([2, -1, 0])
  })
})

describe("the flow sweep", () => {
  it("runs once from before A to past B, then never asks for a frame", () => {
    const clock = new SweepClock()
    expect(clock.tick(0)).toEqual({ at: -1, active: false })
    clock.start(1000)
    const first = clock.tick(1000)
    expect(first.active).toBe(true)
    expect(first.at).toBeLessThan(0)
    const mid = clock.tick(1000 + SWEEP_MS / 2)
    expect(mid.active).toBe(true)
    expect(mid.at).toBeGreaterThan(first.at)
    const end = clock.tick(1000 + SWEEP_MS)
    expect(end).toEqual({ at: -1, active: false })
    // Ended: no more frames, however long the trace stays up.
    for (const t of [SWEEP_MS * 2, SWEEP_MS * 10, 1e9])
      expect(clock.tick(1000 + t).active).toBe(false)
    expect(clock.running).toBe(false)
  })

  it("does not sweep under reduced motion", () => {
    const clock = new SweepClock()
    expect(startSweep(clock, 0, true)).toBe(false)
    expect(clock.tick(10).active).toBe(false)
    expect(startSweep(clock, 0, false)).toBe(true)
    expect(clock.tick(10).active).toBe(true)
  })
})

describe("which way a stop faces", () => {
  it("carries each port's face to its stop, and a panel's two cancel", () => {
    const front: [number, number] = [0, -1]
    const rear: [number, number] = [0, 1]
    const link: TraceLink = {
      chips: [
        { device: "sw1", ports: ["1"] },
        { device: "pp1", ports: ["F1", "R1"] },
        { device: "srv", ports: ["eth0"] },
      ],
      cables: ["c1", "c2"],
    }
    const chain = traceChain(
      [
        {
          ...part("run:c1", "c1", [
            [0, 0, 0],
            [1, 0, 0],
          ]),
          aFace: front,
          bFace: front,
        },
        {
          ...part("run:c2", "c2", [
            [1.05, 0, 0],
            [3, 0, 0],
          ]),
          aFace: rear,
          bFace: rear,
        },
      ],
      link,
      "c1"
    )
    expect(chain.stops.map((s) => s.face)).toEqual([front, null, rear])
    // A cable turned round swaps its faces with its ends.
    const turned = traceChain(
      [
        {
          ...part("run:c1", "c1", [
            [1, 0, 0],
            [0, 0, 0],
          ]),
          aLabel: "pp1 · F1",
          bLabel: "sw1 · 1",
          aFace: rear,
          bFace: front,
        },
      ],
      { chips: link.chips.slice(0, 2), cables: ["c1"] },
      "c1"
    )
    expect(turned.stops[0]).toMatchObject({ device: "pp1", face: rear })
  })

  it("averages faces that agree and drops ones that cancel", () => {
    expect(meanFace([[1, 0], null, [1, 0]])).toEqual([1, 0])
    expect(
      meanFace([
        [0, 1],
        [0, -1],
      ])
    ).toBeNull()
    expect(meanFace([])).toBeNull()
  })
})
