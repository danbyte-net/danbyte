import { describe, expect, it } from "vitest"

import { comb } from "./comb-lay"
import { along, layManagers } from "./manager-lay"
import type { LayCable, LayManager, LayVertical, P3 } from "./manager-lay"

/** CM-1U-DRING as its model says, its bottom at `z`. */
const rings = (key: string, z: number): LayManager => ({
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

const side: LayVertical = {
  key: "v",
  x0: 244,
  x1: 298,
  y0: 47,
  y1: 138,
  z0: -1000,
  z1: 1000,
  wall: 2,
  open: "front",
}

/** A panel's ports over the one manager, a switch's under the other. */
const patch = (count: number, top: number, low: number): LayCable[] =>
  Array.from({ length: count }, (_, i) => ({
    id: `${top}:${i}`,
    numid: top + i,
    r: 3.05,
    bend: 25,
    a: { p: [-150 + i * 16, -29, top + 80] as P3, dir: [0, -1, 0] as P3 },
    b: { p: [-150 + i * 14, -27, low - 40] as P3, dir: [0, -1, 0] as P3 },
    via: { a: `m${top}`, up: "v", b: `m${low}` },
  }))

const gap = { cable: 0.25, metal: 0.35 }
const combed = (cables: LayCable[], managers: LayManager[]) =>
  comb(
    cables.map((c, i) => ({ c, i })),
    new Map(managers.map((m) => [m.key, m])),
    new Map([[side.key, side]]),
    -100,
    gap
  )

/** How near two lines come. */
function nearest(p: readonly P3[], q: readonly P3[]): number {
  const b = along(q, 2)
  let least = Infinity
  for (const u of along(p, 2))
    for (const v of b)
      least = Math.min(least, Math.hypot(u[0] - v[0], u[1] - v[1], u[2] - v[2]))
  return least
}

describe("comb", () => {
  const managers = [rings("m0", 0), rings("m-200", -200), rings("m-400", -400)]

  it("keeps the cables of a bundle apart along the side", () => {
    const [bundle, ...rest] = combed(patch(12, 0, -200), managers)
    expect(rest).toEqual([])
    expect(bundle).toHaveLength(12)
    bundle.forEach((p, n) => {
      for (const q of bundle.slice(n + 1))
        expect(nearest(p.side, q.side)).toBeGreaterThan(6.1)
    })
  })

  it("lays the one from the furthest port deepest", () => {
    const [bundle] = combed(patch(12, 0, -200), managers)
    expect(bundle[0].i).toBe(0)
    const depths = bundle.map((l) => l.side[0][1])
    expect(depths).toEqual([...depths].sort((p, q) => q - p))
  })

  it("gives two bundles through one manager depths of their own", () => {
    const [p, q, ...rest] = combed(
      [...patch(12, 0, -200), ...patch(12, -200, -400)],
      managers
    )
    expect(rest).toEqual([])
    const depths = (b: typeof p) => b.map((l) => l.side[0][1])
    const [a, b] = [depths(p), depths(q)]
    expect(
      Math.min(...a) > Math.max(...b) + 6.1 ||
        Math.min(...b) > Math.max(...a) + 6.1
    ).toBe(true)
  })

  it("leaves cables through a manager with fingers alone", () => {
    const fingers = managers.map((m) => ({
      ...m,
      slots: m.slots.map((s) => ({ ...s, wall: 1.5 })),
    }))
    expect(combed(patch(12, 0, -200), fingers)).toEqual([])
  })

  it("lays every cable, and the bundle stays inside the rings", () => {
    const cables = patch(12, 0, -200)
    const got = layManagers({
      cables,
      managers,
      verticals: [side],
      front: -100,
    })
    expect(got.size).toBe(12)
    for (const { outside } of got.values()) expect(outside).toBe(false)
  })
})
