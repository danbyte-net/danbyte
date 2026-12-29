import { describe, expect, it } from "vitest"

import { along, inManager, inVertical, layManagers } from "./manager-lay"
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
      ? [{ c, pts: along(l.points, 1), raw: l.points }]
      : []
  })
  for (const { c, pts, raw } of lines) {
    expect(raw[0]).toEqual(c.a.p)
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

describe("layManagers", () => {
  it("lays 24 cables from a panel above to a switch below", () => {
    const m = finger("m")
    // Every third goes far, the others to about the same place.
    const cables = Array.from({ length: 24 }, (_, i) =>
      cable(i, port(at(i), 115), port(at(i % 3 ? i : 21 - i), -40), { a: "m" })
    )
    const got = layManagers({ managers: [m], verticals: [], cables })
    expect(crowded(got)).toBeLessThanOrEqual(1)
    expect(got.size).toBe(24)
    expect(inside(got)).toBeGreaterThanOrEqual(20)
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
    expect(crowded(got)).toBeLessThanOrEqual(4)
    expect(got.size).toBe(24)
    expect(inside(got)).toBeGreaterThanOrEqual(14)
    check(cables, got, [m, n], [way])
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

  it("goes through a brush to a port on the rear", () => {
    const m: LayManager = {
      ...finger("m"),
      slots: [],
      y0: 19,
      y1: 74.5,
      brush: { x0: -191.5, x1: 191.5, z0: 8, z1: 30.6, deep: 16.5 },
    }
    const cables = Array.from({ length: 24 }, (_, i) =>
      cable(
        i,
        port(at(i), 66),
        { p: [at((i * 5) % 24), 740, -20], dir: [0, 1, 0] },
        { through: "m" }
      )
    )
    const got = layManagers({ managers: [m], verticals: [], cables })
    expect(got.size).toBe(24)
    check(cables, got, [m])
    for (const l of got.values())
      for (const [x, y, z] of along(l.points, 1))
        if (y > 0 && y < 16) {
          expect(Math.abs(x)).toBeLessThan(191.5 - 3)
          expect(z).toBeGreaterThan(8 + 3)
          expect(z).toBeLessThan(30.6 - 3)
        }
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
