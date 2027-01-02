import { describe, expect, it } from "vitest"

import {
  MOST_WORK,
  along,
  bent,
  drape,
  inManager,
  inVertical,
  layManagers,
  sweep,
} from "./manager-lay"
import type {
  LayCable,
  LayManager,
  LayPort,
  LayVertical,
  LaidCable,
  P3,
} from "./manager-lay"

/** CM-2U-FINGER as its model says, its bottom at `z`. */
const finger = (key: string, z = 0): LayManager => ({
  key,
  x0: -217.5,
  x1: 217.5,
  y0: -50,
  y1: 0,
  z0: z + 2.75,
  z1: z + 86.25,
  rings: [],
  slots: ([1, -1] as const).flatMap((side) =>
    Array.from({ length: 15 }, (_, i) => ({
      side,
      x0: -194.6 + i * 27.8 - 5.75,
      x1: -194.6 + i * 27.8 + 5.75,
      y0: -63.8,
      y1: -19.2,
      z: z + (side > 0 ? 87 : 2),
      wall: 1.5,
    }))
  ),
})

/** CM-1U-DRING, the same way. */
const rings = (key: string, z = 0): LayManager => ({
  key,
  x0: -213,
  x1: 213,
  y0: -80.5,
  y1: -15.5,
  z0: z + 8.2,
  z1: z + 36,
  slots: ([1, -1] as const).flatMap((side) =>
    [-150, -50, 50, 150].map((x) => ({
      side,
      x0: x - 46,
      x1: x + 46,
      y0: -80.5,
      y1: -15.5,
      z: z + (side > 0 ? 43 : 1.2),
      wall: 0,
    }))
  ),
  rings: [-200, -100, 0, 100, 200].map((x) => ({
    x,
    half: 4,
    y0: -80.5,
    y1: -15.4,
    z0: z + 8.2,
    z1: z + 36,
    corner: 7.5,
  })),
})

const way: LayVertical = {
  key: "v",
  x0: 302,
  x1: 456,
  y0: -58,
  y1: 202,
  z0: -1500,
  z1: 400,
  wall: 2,
  open: "front",
}

const port = (x: number, z: number, y = -22): LayPort => ({
  p: [x, y, z],
  dir: [0, -1, 0],
})
/** Port `i` of 24 in a row. */
const at = (i: number) => -205 + i * 17.8

const cable = (
  id: number,
  a: LayPort,
  b: LayPort | null,
  via: Partial<LayCable["via"]>,
  over: Partial<LayCable> = {}
): LayCable => ({
  id: `c${id}`,
  numid: id,
  r: 3.05,
  bend: 25,
  a,
  b,
  via: { a: null, up: null, b: null, ...via },
  ...over,
})

function radius(a: P3, b: P3, c: P3): number {
  const d = (p: P3, q: P3) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2])
  const [x, y, z] = [d(a, b), d(b, c), d(a, c)]
  const s = (x + y + z) / 2
  const area = Math.sqrt(Math.max(0, s * (s - x) * (s - y) * (s - z)))
  return area < 1e-6 ? Infinity : (x * y * z) / (4 * area)
}

/** The rules every laid cable keeps, measured finer than they were laid by. */
function check(
  cables: LayCable[],
  got: Map<string, LaidCable>,
  managers: LayManager[],
  verticals: LayVertical[] = []
) {
  const lines = cables.flatMap((c) => {
    const l = got.get(c.id)
    return l && !l.crowded
      ? [{ c, pts: along(l.points, 1), raw: l.points, out: l.outside }]
      : []
  })
  for (const { c, pts, raw, out } of lines) {
    expect(raw[0]).toEqual(c.a.p)
    // A lid fits over the fingers of its own managers: in their height no
    // part of it is ahead of their tips, unless it found no room there.
    for (const m of out ? [] : managers) {
      if (!m.slots.some((o) => o.wall) || !Object.values(c.via).includes(m.key))
        continue
      const ahead = pts.filter(
        ([x, y, z]) =>
          x > m.x0 &&
          x < m.x1 &&
          z > m.slots[m.slots.length - 1].z &&
          z < m.slots[0].z &&
          y - c.r < m.slots[0].y0 - 0.02
      )
      if (ahead.length)
        throw new Error(`${c.id} past the lid at ${ahead[0].map(Math.round)}`)
    }
    // A hair less than the laid line kept: it is checked at more places.
    for (const p of pts) {
      if (managers.some((m) => inManager(m, p, c.r - 0.1)))
        throw new Error(`${c.id} in a manager at ${p.map(Math.round)}`)
      if (verticals.some((v) => inVertical(v, p, c.r - 0.1)))
        throw new Error(`${c.id} in the way at ${p.map(Math.round)}`)
    }
    for (let i = 2; i < raw.length; i++)
      expect(radius(raw[i - 2], raw[i - 1], raw[i])).toBeGreaterThan(
        c.bend * 0.99
      )
  }
  for (let i = 0; i < lines.length; i++)
    for (let j = i + 1; j < lines.length; j++) {
      const need = lines[i].c.r + lines[j].c.r - 0.05
      for (const p of lines[i].pts)
        for (const q of lines[j].pts) {
          if (Math.abs(p[0] - q[0]) > need) continue
          const d = Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2])
          if (d < need)
            throw new Error(
              `${lines[i].c.id} and ${lines[j].c.id} ${d.toFixed(1)} apart at ${p.map(Math.round)}`
            )
        }
    }
}
const crowded = (got: Map<string, LaidCable>) =>
  [...got.values()].filter((l) => l.crowded).length
const inside = (got: Map<string, LaidCable>) =>
  [...got.values()].filter((l) => !l.outside).length

/** How far a line goes to the sides in all. */
const sideways = (pts: P3[]) =>
  pts.reduce((n, p, i) => n + (i ? Math.abs(p[0] - pts[i - 1][0]) : 0), 0)

describe("layManagers", () => {
  it("lays 24 cables from a panel above to a switch below", () => {
    const m = finger("m")
    // Every third goes far, the others to about the same place.
    const cables = Array.from({ length: 24 }, (_, i) =>
      cable(i, port(at(i), 115), port(at(i % 3 ? i : 21 - i), -40), { a: "m" })
    )
    const got = layManagers({ managers: [m], verticals: [], cables })
    expect(crowded(got)).toBe(0)
    expect(got.size).toBe(24)
    // A few have no room among those that cross them.
    expect(inside(got)).toBeGreaterThanOrEqual(18)
    check(cables, got, [m])
  })

  it("lays a switch's cables out at the end, down and in again below", () => {
    const [m, n] = [finger("m"), finger("n", -178)]
    const cables = Array.from({ length: 24 }, (_, i) =>
      cable(i, port(at(i), 115), port(at(i), -210), {
        a: "m",
        up: "v",
        b: "n",
      })
    )
    const got = layManagers({ managers: [m, n], verticals: [way], cables })
    expect(crowded(got)).toBe(0)
    expect(got.size).toBe(24)
    expect(inside(got)).toBeGreaterThanOrEqual(18)
    check(cables, got, [m, n], [way])
  })

  it("holds 24 patch cables side by side behind the lid", () => {
    const m = finger("m")
    const cables = Array.from({ length: 24 }, (_, i) =>
      cable(i, port(at(i), 115, -29), port(at(i) * 0.79 + 30, -40, -29), {
        a: "m",
      })
    )
    const got = layManagers({ managers: [m], verticals: [], cables })
    expect(got.size).toBe(24)
    expect(crowded(got)).toBe(0)
    expect(inside(got)).toBe(24)
    check(cables, got, [m])
  })

  const left: LayVertical = { ...way, key: "w", x0: -456, x1: -302 }

  it("lays a switch's cables out at the ends, down and in again below", () => {
    const [m, n] = [finger("m"), finger("n", -178)]
    const cables = Array.from({ length: 24 }, (_, i) =>
      cable(i, port(at(i), 115), port(at(i), -210), {
        a: "m",
        up: i < 12 ? "w" : "v",
        b: "n",
      })
    )
    const verticals = [way, left]
    const got = layManagers({ managers: [m, n], verticals, cables })
    expect(got.size).toBe(24)
    expect(crowded(got)).toBe(0)
    expect(inside(got)).toBe(24)
    check(cables, got, [m, n], verticals)
  })

  // Trunks from a panel, up either side and over the top of the rack, from a
  // manager far below it and from one that lies higher than where the cable
  // should stay in its lane.
  it.each([
    ["low in the rack", 3.75, 1431],
    ["right under the top", 3.05, 276],
  ])("keeps a bundle's cables apart from a manager %s", (_, r, height) => {
    const m = finger("m")
    const from = [183, -167, 119, -29, -61, -135, 45, -199, 13, 151, 77, -93]
    const to = [
      430, -312, 391, -391, -375, -446, 312, -383, 375, 343, 415, -383,
    ]
    const cables = from.map((x, i) =>
      cable(
        i,
        port(x, 110.8, -29),
        null,
        { a: "m", up: x > 0 ? "v" : "w" },
        {
          r,
          tail: [[to[i], i === 11 ? 187.6 : 195.5, height]],
          level: height - 250,
        }
      )
    )
    const verticals = [way, left].map((v) => ({ ...v, z1: height - 98 }))
    const got = layManagers({ managers: [m], verticals, cables })
    expect(got.size).toBe(12)
    expect(crowded(got)).toBe(0)
    check(cables, got, [m], verticals)
  })

  it("lays patch cables and runs to the sides through the same manager", () => {
    // The lower manager holds fibres straight through it, and copper that
    // comes in from the upper one by way of both sides.
    const [m, n] = [finger("m", 178), finger("n")]
    const copper = [-204, -188, -170, -153, -136, -119, -96, -79, -62, -45]
      .concat([-28, -11, 12, 29, 46, 63])
      .map((x, i) => {
        const to = [-133, -119, -105, -91, -39, -25, -10, 4][i >> 1]
        return cable(i, port(x, 329, -31), port(to, i % 2 ? 147 : 159, -29), {
          a: "m",
          up: x < 0 ? "w" : "v",
          b: "n",
        })
      })
    const fibre = [56, 56, 70, 70, 84, 84, 98, 98].map((x, i) =>
      cable(
        16 + i,
        port(x, i % 2 ? 145 : 160, -48),
        port([-194, -180, -166, -152, -138, -124, -82, -68][i], -23, -45),
        { a: "n" },
        { r: 1.82, bend: 15 }
      )
    )
    const cables = [...copper, ...fibre]
    const verticals = [way, left]
    const got = layManagers({ managers: [m, n], verticals, cables })
    expect(got.size).toBe(24)
    expect(crowded(got)).toBe(0)
    // The duct is full: the rest pass in front, beside each other.
    expect(inside(got)).toBeGreaterThanOrEqual(10)
    check(cables, got, [m, n], verticals)
  })

  it("finds the places of each manager on its own, though cables share a way", () => {
    const top = finger("m", 1819)
    const low = finger("n", 663)
    const span = { z0: 130, z1: 1997 }
    const verticals = [
      { ...way, ...span },
      { ...way, ...span, key: "w", x0: -456, x1: -302 },
    ]
    const cables = [
      // From a panel to a switch through the upper one, three of them past
      // its sides.
      ...[
        [-199, -28],
        [-167, -13],
        [-135, 1],
        [-93, 15],
        [-61, 29],
        [-29, 43],
        [13, 63],
        [45, 77],
        [77, 91],
        [119, 105],
        [151, 119],
        [183, 133],
      ].map(([x, to], i) =>
        cable(
          i,
          port(x, 1930, -29),
          port(to, 1757, -27),
          i < 2 || i > 10 ? { a: "m", up: i < 2 ? "w" : "v" } : { a: "m" }
        )
      ),
      // Out of the rack at the top through the lower one.
      ...[
        [-199, -399, 196],
        [-167, -391, 196],
        [-135, -415, 190],
        [-93, -351, 196],
        [-61, -375, 196],
        [-29, -383, 196],
        [13, 422, 196],
        [45, 375, 196],
        [77, 367, 196],
        [119, 422, 188],
        [151, 351, 196],
        [183, 351, 188],
      ].map(([x, to, y], i) =>
        cable(
          12 + i,
          port(x, 774, -29),
          null,
          { a: "n", up: to < 0 ? "w" : "v" },
          { tail: [[to, y, 2095]], level: 1845 }
        )
      ),
    ]
    const got = layManagers({ managers: [low, top], verticals, cables })
    expect(inside(got)).toBe(24)
    check(cables, got, [low, top], verticals)
  })

  it("does no more work than it may, and the same each time", () => {
    const m = finger("m")
    const run = (to: (i: number) => number) => {
      const spent = { work: 0 }
      const cables = Array.from({ length: 24 }, (_, i) =>
        cable(i, port(at(i), 115, -29), port(to(i), -40, -29), { a: "m" })
      )
      layManagers({ managers: [m], verticals: [], cables }, spent)
      return spent.work
    }
    // With room for all it is soon done; with too many that cross it stops.
    const easy = run((i) => at(i) * 0.79 + 30)
    expect(easy).toBeLessThan(0.5 * MOST_WORK)
    expect(run((i) => at(i) * 0.79 + 30)).toBe(easy)
    expect(run((i) => at(23 - i))).toBeLessThan(2 * MOST_WORK)
  })

  describe("patch cables in the same order at both ends", () => {
    /** CM-1U-HOOK: four hooks, wide open between them. */
    const hooks: LayManager = {
      ...rings("h"),
      x0: -216,
      x1: 216,
      y0: -54.1,
      y1: -1.5,
      z0: 2.4,
      z1: 42,
      slots: ([1, -1] as const).flatMap((side) =>
        [-119, 0, 119].map((x) => ({
          side,
          x0: x - 53,
          x1: x + 53,
          y0: -54.1,
          y1: -1.5,
          z: side > 0 ? 43 : 1.4,
          wall: 0,
        }))
      ),
      rings: [-178, -59.3, 59.3, 178].map((x) => ({
        x,
        half: 6.5,
        y0: -54.1,
        y1: -1.5,
        z0: 2.4,
        z1: 42,
        corner: 0,
      })),
    }
    // A panel's odd ports over a switch whose ports stand closer together.
    const top = [-199, -167, -135, -93, -61, -29, 13, 45, 77, 119, 151, 183]
    const low = [-28, -13, 1, 15, 29, 43, 63, 77, 91, 105, 119, 133]
    /** The most a cable may go back to reach a slot; how high it all is. */
    const kinds: [string, LayManager, number, number, number][] = [
      ["fingers", finger("m"), 14, 110, -64],
      ["D-rings", rings("m"), 1, 65, -64],
      ["hooks", { ...hooks, key: "m" }, 1, 66, -62],
    ]
    it.each(kinds)("run calm through %s", (_, m, back, up, down) => {
      const cables = top.map((x, i) =>
        cable(i, port(x, up, -29), port(low[i], down, -27), { a: "m" })
      )
      const got = layManagers({ managers: [m], verticals: [], cables })
      expect(got.size).toBe(12)
      expect(crowded(got)).toBe(0)
      expect(inside(got)).toBeGreaterThanOrEqual(back > 1 ? 12 : 6)
      check(cables, got, [m])
      const lines = cables.map((c) => along(got.get(c.id)!.points, 1))
      cables.forEach((c, i) => {
        const [a, b] = [c.a.p[0], c.b!.p[0]]
        for (const [x] of lines[i]) {
          expect(x).toBeGreaterThan(Math.min(a, b) - back)
          expect(x).toBeLessThan(Math.max(a, b) + back)
        }
        expect(sideways(lines[i])).toBeLessThan(Math.abs(a - b) + 2 * back)
      })
      // No two change places, seen from the front: at every height the one
      // to the right reaches at least as far right, and starts no sooner.
      const reach = (pts: P3[], z: number) => {
        const xs = pts.filter((p) => Math.abs(p[2] - z) < 1.5).map((p) => p[0])
        return xs.length ? [Math.min(...xs), Math.max(...xs)] : null
      }
      for (let z = down; z < up; z += 3)
        for (let i = 0; i < 12; i++)
          for (let j = i + 1; j < 12; j++) {
            const [p, q] = [reach(lines[i], z), reach(lines[j], z)]
            if (!p || !q) continue
            expect(p[0]).toBeLessThan(q[0] + 6)
            expect(p[1]).toBeLessThan(q[1] + 6)
          }
    })
  })

  it("goes from ring to ring", () => {
    const m = rings("m")
    const cables = Array.from({ length: 24 }, (_, i) =>
      cable(i, port(at(i), 72), port(at((i * 7) % 24), -28), { a: "m" })
    )
    const got = layManagers({ managers: [m], verticals: [], cables })
    expect(crowded(got)).toBeLessThanOrEqual(0)
    expect(got.size).toBe(24)
    expect(inside(got)).toBeGreaterThanOrEqual(20)
    check(cables, got, [m])
  })

  it("keeps every cable off metal and the others when the channel is full", () => {
    const [m, n] = [finger("m"), finger("n", -178)]
    const cables = [0, 1].flatMap((row) =>
      Array.from({ length: 24 }, (_, i) =>
        cable(
          row * 24 + i,
          port(at(i), 125 + row * 14),
          port(at(i), -215 - row * 14),
          { a: "m", up: "v", b: "n" }
        )
      )
    )
    const got = layManagers({ managers: [m, n], verticals: [way], cables })
    expect(got.size).toBe(48)
    check(cables, got, [m, n], [way])
  }, 60_000)

  describe("through a brush", () => {
    const m: LayManager = {
      ...finger("m"),
      slots: [],
      y0: 19,
      y1: 74.5,
      brush: { x0: -191.5, x1: 191.5, z0: 8, z1: 30.6, deep: 16.5 },
    }
    const rear = (x: number, z = -62): LayPort => ({
      p: [x, 740, z],
      dir: [0, 1, 0],
    })
    // Rear ports of a device on the rear are mirrored seen from the front.
    const far = (i: number) => -130 + i * 14
    const pairings: [string, (i: number) => number][] = [
      ["in the same order", (i) => i],
      ["all crossing", (i) => 11 - i],
      ["mixed", (i) => (i * 5) % 12],
    ]
    it.each(pairings)("goes in at its own place, %s", (_, to) => {
      const cables = Array.from({ length: 12 }, (_unused, i) =>
        cable(i, port(at(i * 2), 66), rear(far(to(i))), { through: "m" })
      )
      const got = layManagers({ managers: [m], verticals: [], cables })
      expect(got.size).toBe(12)
      expect(crowded(got)).toBe(0)
      check(cables, got, [m])
      for (const c of cables) {
        const pts = along(got.get(c.id)!.points, 1)
        const [a, b] = [c.a.p[0], c.b!.p[0]]
        for (const [x, y, z] of pts) {
          if (y < 16) {
            // No sideways travel before the plate, and no loop below the
            // opening. The first port sits beside it.
            expect(Math.abs(x - a)).toBeLessThan(Math.abs(a) > 188 ? 18 : 0.1)
            expect(z - c.r).toBeGreaterThan(8)
          }
          expect(x).toBeGreaterThan(Math.min(a, b) - 0.1)
          expect(x).toBeLessThan(Math.max(a, b) + 0.1)
        }
        expect(sideways(pts)).toBeLessThan(Math.abs(a - b) + 1)
      }
    })
  })

  it("lays the same cables the same way whatever order they come in", () => {
    const m = finger("m")
    const cables = Array.from({ length: 12 }, (_, i) =>
      cable(i, port(at(i * 2), 115), port(at(23 - i), -40), { a: "m" })
    )
    const run = (list: LayCable[]) =>
      layManagers({ managers: [m], verticals: [], cables: list })
    const [p, q] = [run(cables), run([...cables].reverse())]
    for (const c of cables) expect(q.get(c.id)).toEqual(p.get(c.id))
  })
})

describe("the way up to the room", () => {
  const upright = (line: P3[]) => {
    const [a, b] = line.slice(-2)
    return Math.hypot(b[0] - a[0], b[1] - a[1]) / Math.abs(b[2] - a[2])
  }

  it("hangs: off level, then up in one curve", () => {
    const line = drape([0, 0, 0], [0, 400, 300], 25, 0.6, 0.55)!
    expect(line[0][2]).toBe(0)
    expect(line[4][2]).toBeLessThan(60)
    const [x, y, z] = line.at(-1)!
    expect([x, y, Math.round(z)]).toEqual([0, 400, 300])
    expect(upright(line)).toBeLessThan(0.15)
    const whole: P3[] = [[-200, 0, 0], [0, 0, 0], ...line, [0, 400, 400]]
    expect(bent(whole, 25)).not.toBe(null)
    expect(drape([0, 0, 0], [0, 40, 300], 25, 0.6, 0.55)).toBeNull()
  })

  it("sweeps over in an S where it is near", () => {
    const line = sweep([0, 0, 0], [0, 40, 200], 25)!
    expect(
      bent([[0, 0, -50], [0, 0, 0], ...line, [0, 40, 200], [0, 40, 260]], 25)
    ).not.toBe(null)
    expect(sweep([0, 0, 0], [0, 400, 100], 25)).toBeNull()
  })
})
