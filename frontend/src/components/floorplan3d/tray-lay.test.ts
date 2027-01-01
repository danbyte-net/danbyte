import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { placeLane } from "@/components/floorplan/tray-lanes"
import {
  GAP_M,
  layCables,
  layDiameterM,
  layTrays,
  mediumOf,
  slotOrder,
  spreadBlocks,
} from "./tray-lay"
import type { LayCable, Medium, TrayCable } from "./tray-lay"

const W = 0.192
const H = 0.072
const SIZE = { width: W, height: H, rim: H, half: 0.106 }
const DIA: Record<Medium, number> = {
  fibre: 0.004,
  copper: 0.0061,
  power: 0.008,
}

const cable = (i: number, over: Partial<LayCable> = {}): LayCable => {
  const medium = over.medium ?? "copper"
  return {
    id: `cable-${i * 7919}`,
    dia: DIA[medium],
    medium,
    side: 1,
    key: "a>b",
    ride: 3,
    ...over,
  }
}
const mixed = (n: number) =>
  Array.from({ length: n }, (_, i) =>
    cable(i, {
      medium: (["copper", "copper", "fibre", "power"] as const)[i % 4],
      side: ([1, 1, -1, 0, -1] as const)[i % 5],
      key: `k${i % 7}`,
      ride: 1 + (i % 7),
      ...(i % 11 === 0 ? { dia: 0.0125 } : {}),
    })
  )

/** The least air between any two cables of a section. */
function tightest(cables: LayCable[]) {
  const { places } = layCables(cables, W, H)
  let min = Infinity
  for (let i = 0; i < cables.length; i++)
    for (let j = 0; j < i; j++) {
      const [p, q] = [places.get(cables[i].id)!, places.get(cables[j].id)!]
      if (p.bundled || q.bundled) continue
      min = Math.min(
        min,
        Math.hypot(p.u - q.u, p.v - q.v) - (cables[i].dia + cables[j].dia) / 2
      )
    }
  return min
}

describe("layCables", () => {
  it("never lays two cables in one place, alike or mixed", () => {
    const alike = Array.from({ length: 100 }, (_, i) => cable(i))
    expect(tightest(alike)).toBeGreaterThan(GAP_M * 0.9)
    for (const n of [2, 24, 100, 160, 400])
      expect(tightest(mixed(n))).toBeGreaterThan(GAP_M * 0.9)
  })

  it("keeps every cable between the sides and under the rim", () => {
    const list = mixed(160)
    const { places, bundle } = layCables(list, W, H)
    expect(places.size).toBe(160)
    expect(bundle).toBeNull()
    for (const c of list) {
      const p = places.get(c.id)!
      expect(Math.abs(p.u) + c.dia / 2).toBeLessThanOrEqual(W / 2 + 1e-6)
      expect(p.v - c.dia / 2).toBeGreaterThanOrEqual(0)
      expect(p.v + c.dia / 2).toBeLessThanOrEqual(H + 1e-6)
    }
  })

  it("lies side by side first, a second layer when the first is full", () => {
    const heights = (n: number) =>
      layCables(
        Array.from({ length: n }, (_, i) => cable(i)),
        W,
        H
      ).height
    expect(heights(24)).toBeCloseTo(0.00635)
    expect(heights(30)).toBeCloseTo(0.00635)
    expect(heights(31)).toBeCloseTo(0.0127)
  })

  it("keeps fibre, copper and power together, power on the right", () => {
    const list = mixed(60)
    const { places } = layCables(list, W, H)
    const range = (m: Medium) => {
      const us = list
        .filter((c) => c.medium === m)
        .map((c) => places.get(c.id)!.u)
      return [Math.min(...us), Math.max(...us)]
    }
    expect(range("fibre")[0]).toBeGreaterThan(range("copper")[1])
    expect(range("copper")[0]).toBeGreaterThan(range("power")[1])
  })

  it("lays the shortest nearest the side it leaves over", () => {
    const list = [
      cable(1, { key: "far", ride: 9 }),
      cable(2, { key: "near", ride: 1 }),
      cable(3, { key: "r-near", ride: 1, side: -1 }),
      cable(4, { key: "r-far", ride: 9, side: -1 }),
    ]
    const { places } = layCables(list, W, H)
    const u = list.map((c) => places.get(c.id)!.u)
    expect(u[1]).toBeGreaterThan(u[0])
    expect(u[0]).toBeGreaterThan(u[3])
    expect(u[3]).toBeGreaterThan(u[2])
  })

  it("gives the same answer in any order of the cables", () => {
    const list = mixed(80)
    const a = layCables(list, W, H).places
    const b = layCables([...list].reverse(), W, H).places
    for (const c of list) expect(b.get(c.id)).toEqual(a.get(c.id))
  })

  it("moves few others when one is added", () => {
    const list = mixed(60)
    const before = layCables(list, W, H).places
    let moved = 0
    let tries = 0
    for (let i = 0; i < 40; i++) {
      const more = layCables(
        [...list, cable(1000 + i, { key: `k${i % 7}`, ride: 1 + (i % 7) })],
        W,
        H
      ).places
      tries++
      moved += list.filter((c) => {
        const [p, q] = [before.get(c.id)!, more.get(c.id)!]
        return Math.hypot(p.u - q.u, p.v - q.v) > 1e-6
      }).length
    }
    expect(moved / tries).toBeLessThan(list.length / 4)
  })

  it("piles what does not fit into one round bundle on top", () => {
    const list = Array.from({ length: 1000 }, (_, i) => cable(i))
    const { places, bundle, height } = layCables(list, W, H)
    const tidy = [...places.values()].filter((p) => !p.bundled).length
    // 30 side by side, 11 layers.
    expect(tidy).toBe(330)
    expect(bundle?.count).toBe(670)
    expect(height).toBeLessThanOrEqual(H)
    expect(layCables(list.slice(0, 330), W, H).bundle).toBeNull()
  })
})

describe("slotOrder", () => {
  it("fits a new cable in with a handful of moves", () => {
    const ids = Array.from({ length: 200 }, (_, i) => `id-${i}`)
    const before = slotOrder(ids)
    const moves = Array.from({ length: 20 }, (_, n) => {
      const after = slotOrder([...ids, `new-${n}`])
      return before.filter((id, i) => after[i] !== id).length
    })
    expect(moves.reduce((a, b) => a + b) / 20).toBeLessThan(12)
  })
})

describe("spreadBlocks", () => {
  it("keeps blocks apart, near their wish and inside the tray", () => {
    expect(
      spreadBlocks(
        [
          { want: 5, width: 1 },
          { want: 5, width: 1 },
        ],
        10
      )
    ).toEqual([4, 5])
    expect(spreadBlocks([{ want: 0, width: 1 }], 10)).toEqual([0])
    expect(spreadBlocks([{ want: 10, width: 1 }], 10)).toEqual([9])
  })
})

describe("mediumOf", () => {
  it("sorts the cable types", () => {
    expect(
      ["cat6a", "smf-os2", "aoc", "power", "", null].map(mediumOf)
    ).toEqual(["copper", "fibre", "fibre", "power", "copper", "copper"])
    expect(layDiameterM("cat6a", 7.2)).toBeCloseTo(0.0072)
    expect(layDiameterM("cat6a")).toBeCloseTo(0.0061)
  })
})

// ── through trays ──

const straight = {
  id: "t",
  points: [
    [0, 0],
    [10, 0],
  ] as [number, number][],
  floor: 2.5,
}
const corner = {
  id: "t",
  points: [
    [0, 0],
    [6, 0],
    [6, 5],
  ] as [number, number][],
  floor: 2.5,
}
const run = (
  i: number,
  way: [number, number][],
  ends: [[number, number], [number, number]],
  over: Partial<TrayCable> = {}
): TrayCable => ({
  id: `c${String(i).padStart(3, "0")}`,
  dia: 0.0061,
  medium: "copper",
  way,
  trayIds: ["t"],
  ends: [
    { at: ends[0], key: `r${ends[0]}` },
    { at: ends[1], key: `r${ends[1]}` },
  ],
  ...over,
})

type V3 = [number, number, number]
/** The least distance between two lines: every 5 mm of one to the other. */
function apart(a: V3[], b: V3[]) {
  const line = b.map((p) => new THREE.Vector3(...p))
  const seg = new THREE.Line3()
  const on = new THREE.Vector3()
  let min = Infinity
  for (let i = 1; i < a.length; i++) {
    const p = new THREE.Vector3(...a[i - 1])
    const q = new THREE.Vector3(...a[i])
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
const whole = (l: { ride: V3[]; exits: [V3[], V3[]] }): V3[] => [
  ...[...l.exits[0]].reverse(),
  ...l.ride,
  ...l.exits[1],
]

describe("layTrays", () => {
  const rackful = Array.from({ length: 24 }, (_, i) =>
    run(
      i,
      [
        [2, 0],
        [2 + 1.5 * (1 + (i % 3)), 0],
      ],
      [
        [2, 0.3],
        [2 + 1.5 * (1 + (i % 3)), 0.3],
      ]
    )
  )

  it("fans the cables out over the side, one beside the other", () => {
    const { cables } = layTrays([straight], rackful, SIZE)
    const over = rackful
      .map((c) => cables.get(c.id)!.exits[0][1][0])
      .sort((a, b) => a - b)
    for (let i = 1; i < over.length; i++)
      expect(over[i] - over[i - 1]).toBeGreaterThan(0.0061)
  })

  it("goes over the side as wide as the cable may bend", () => {
    const beside = (over: Partial<TrayCable>) => {
      const c = run(
        0,
        [
          [2, 0],
          [6, 0],
        ],
        [
          [2, 0.3],
          [6, 0.3],
        ],
        over
      )
      const [, side, down] = layTrays([straight], [c], SIZE).cables.get(c.id)!
        .exits[0]
      return [Math.abs(side[2]), side[1] - down[1]]
    }
    const usual = beside({})
    const wide = beside({ bend: 0.1 })
    expect(wide[0]).toBeGreaterThan(usual[0])
    expect(wide[1]).toBeGreaterThan(usual[1])
    expect(beside({ bend: 4 * 0.0061 })).toEqual(usual)
  })

  it("lets no two touch, in the tray or on the way out", () => {
    const { cables } = layTrays([straight], rackful, SIZE)
    const lines = rackful.map((c) => whole(cables.get(c.id)!))
    for (let i = 0; i < lines.length; i++)
      for (let j = 0; j < i; j++)
        expect(apart(lines[i], lines[j])).toBeGreaterThan(0.0061)
  })

  it("lets the one nearest the side out first", () => {
    const { cables } = layTrays([straight], rackful, SIZE)
    // All ride on to larger x, so the first out lies at the largest x and
    // nearest the side.
    const list = rackful
      .map((c) => cables.get(c.id)!)
      .sort((a, b) => b.exits[0][0][0] - a.exits[0][0][0])
    for (let i = 1; i < list.length; i++)
      expect(list[i].ride[0][2]).toBeLessThanOrEqual(
        list[i - 1].ride[0][2] + 1e-9
      )
  })

  it("keeps its place and its distance round a corner", () => {
    const list = Array.from({ length: 40 }, (_, i) =>
      run(
        i,
        [
          [1, 0],
          [6, 0],
          [6, 4],
        ],
        [
          [1, 0.3],
          [6.3, 4],
        ]
      )
    )
    const { cables } = layTrays([corner], list, SIZE)
    const lines = list.map((c) => cables.get(c.id)!.ride)
    for (const l of lines) {
      expect(l).toHaveLength(3)
      // As far from the middle after the corner as before it.
      expect(Math.abs(l[0][2])).toBeCloseTo(Math.abs(l[2][0] - 6))
    }
    for (let i = 0; i < 12; i++)
      for (let j = 0; j < i; j++)
        expect(apart(lines[i], lines[j])).toBeGreaterThan(0.0061)
  })

  it("keeps its place into the next tray, drawn either way round", () => {
    for (const next of [
      [
        [6, 0],
        [6, 5],
      ],
      [
        [6, 5],
        [6, 0],
      ],
    ] as [number, number][][]) {
      const list = Array.from({ length: 6 }, (_, i) =>
        run(
          i,
          [
            [1, 0],
            [6, 0],
            [6, 4],
          ],
          [
            [1, 0.3],
            [6.3, 4],
          ],
          { trayIds: ["t", "n"] }
        )
      )
      const { cables } = layTrays(
        [
          {
            id: "t",
            points: [
              [0, 0],
              [6, 0],
            ],
            floor: 2.5,
          },
          { id: "n", points: next, floor: 2.5 },
        ],
        list,
        SIZE
      )
      for (const c of list) {
        const { ride } = cables.get(c.id)!
        expect(ride).toHaveLength(3)
        expect(ride[0][2]).toBeCloseTo(-(ride[2][0] - 6))
      }
    }
  })

  it("gives a full tray one bundle, as long as its cables ride", () => {
    const list = Array.from({ length: 400 }, (_, i) =>
      run(
        i,
        [
          [2, 0],
          [7, 0],
        ],
        [
          [2, 0.3],
          [7, 0.3],
        ]
      )
    )
    const { bundles } = layTrays([straight], list, SIZE)
    expect(bundles).toHaveLength(1)
    expect(bundles[0].count).toBe(70)
    expect(bundles[0].points.map((p) => p[0])).toEqual([2, 7])
  })
})

describe("a tray with lanes", () => {
  const list = ["a", "b", "c"].map((id, i) =>
    run(
      i,
      [
        [0.5, 0],
        [4.5, 0],
      ],
      [
        [0.5, 0.4],
        [4.5, 0.4],
      ],
      { id }
    )
  )
  const laid = (reversed: boolean) => ({
    reversed,
    places: new Map<string, [number, number]>([
      ["a", [0.01, 0.003]],
      ["b", [0.017, 0.003]],
    ]),
    rings: [[0.0135, 0.003, 0.008]] as [number, number, number][],
  })
  const size = { ...SIZE, width: 0.3 }

  it.each([false, true])("lies as the server says, reversed: %s", (back) => {
    const { cables, straps } = layTrays(
      [{ ...straight, size, laid: laid(back) }],
      list,
      SIZE
    )
    // Along +x the left is at -z; the tray is 300 mm wide.
    const z = (back ? 1 : -1) * (0.15 - 0.01)
    for (const p of cables.get("a")!.ride) {
      expect(p[2]).toBeCloseTo(z, 5)
      expect(p[1]).toBeCloseTo(straight.floor + 0.003, 5)
    }
    // One the server did not know yet lies on top.
    expect(cables.get("c")!.ride[0][1]).toBeGreaterThan(straight.floor + 0.006)
    expect(straps.length).toBeGreaterThan(3)
    for (const s of straps) {
      expect(s.at[2]).toBeCloseTo((back ? 1 : -1) * (0.15 - 0.0135), 5)
      // Both cables, each on its own side of the middle.
      const across = s.cables.map((q) => q[0])
      expect(Math.min(...across)).toBeCloseTo(-0.0035, 5)
      expect(Math.max(...across)).toBeCloseTo(0.0035, 5)
      expect(Math.sign(s.cables[0][0])).toBe(back ? 1 : -1)
      expect(s.cables[0][2]).toBeCloseTo(0.00305, 5)
    }
  })
})

describe("a bundle in a tray with lanes", () => {
  const size = { ...SIZE, width: 0.3 }
  /** Nineteen in one round bundle; all but four of the outer ones leave at
   * 3 m. */
  const stays = (i: number) => [7, 8, 17, 18].includes(i)
  const many = (over: (i: number) => Partial<TrayCable> = () => ({})) =>
    Array.from({ length: 19 }, (_, i) => {
      const to = stays(i) ? 9 : 3
      return run(
        i,
        [
          [0.5, 0],
          [to, 0],
        ],
        [
          [0.5, 0.4],
          [to, 0.4],
        ],
        over(i)
      )
    })
  const big = (list: TrayCable[], back = false) => {
    const { cables, rings } = placeLane(300, "round", [
      list.map((c) => [c.id, 6.1]),
    ])
    return {
      reversed: back,
      places: new Map(
        cables.map((c) => [c.id, [c.x / 1000, c.y / 1000] as [number, number]])
      ),
      rings: rings.map(
        (r) => [r.x / 1000, r.y / 1000, r.r / 1000] as [number, number, number]
      ),
    }
  }
  /** Across and up where a ride passes `x`. */
  const at = (ride: V3[], x: number) => {
    const i = ride.findIndex(
      (p, k) => k > 0 && (p[0] - x) * (ride[k - 1][0] - x) <= 0
    )
    const [p, q] = [ride[i - 1], ride[i]]
    const t = (x - p[0]) / (q[0] - p[0] || 1)
    return [p[2] + (q[2] - p[2]) * t, p[1] + (q[1] - p[1]) * t]
  }

  it.each([false, true])(
    "closes up where cables have left, reversed: %s",
    (back) => {
      const list = many()
      const laid = big(list, back)
      const { cables, straps } = layTrays(
        [{ ...straight, size, laid }],
        list,
        SIZE
      )
      const stay = list.filter((_, i) => stays(i))
      const wide = (x: number) => {
        const on = stay.map((c) => at(cables.get(c.id)!.ride, x))
        return Math.max(
          ...on.flatMap((p) =>
            on.map((q) => Math.hypot(p[0] - q[0], p[1] - q[1]))
          )
        )
      }
      // Two by two, no further apart than two cables and a little.
      expect(wide(2)).toBeGreaterThan(0.02)
      expect(wide(6)).toBeLessThan(0.0111)
      // On the tray again, and never in each other.
      const low = Math.min(...stay.map((c) => at(cables.get(c.id)!.ride, 6)[1]))
      expect(low - straight.floor).toBeLessThan(0.004)
      for (const a of stay)
        for (const b of stay)
          if (a.id < b.id) {
            const [p, q] = [a, b].map((c) => at(cables.get(c.id)!.ride, 6))
            expect(Math.hypot(p[0] - q[0], p[1] - q[1])).toBeGreaterThan(0.0061)
          }
      // The straps hold what is there, as it lies there.
      for (const s of straps) {
        expect(s.cables).toHaveLength(s.at[0] < 3 ? 19 : 4)
        const xs = s.cables.map((c) => c[0])
        if (s.at[0] > 3)
          expect(Math.max(...xs) - Math.min(...xs)).toBeLessThan(0.0111)
      }
    }
  )

  it("closes up round a corner, and moves none that has left", () => {
    const list = many().map((c, i) =>
      !stays(i)
        ? c
        : {
            ...c,
            way: [
              [0.5, 0],
              [6, 0],
              [6, 4],
            ] as [number, number][],
            ends: [c.ends[0], { at: [6.4, 4], key: "z" }] as TrayCable["ends"],
          }
    )
    const laid = big(list)
    const { cables } = layTrays([{ ...corner, size, laid }], list, SIZE)
    for (const c of list) {
      const { ride } = cables.get(c.id)!
      expect(ride[0][1] - corner.floor).toBeCloseTo(laid.places.get(c.id)![1])
      if (c.way.length === 2) expect(ride).toHaveLength(2)
      // One height from the corner on.
      else expect(ride.at(-1)![1]).toBeCloseTo(ride.at(-2)![1])
    }
  })
})
