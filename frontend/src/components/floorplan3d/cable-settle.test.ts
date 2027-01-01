// @vitest-environment jsdom
import { act, createElement } from "react"
import { createRoot } from "react-dom/client"
import type { Root } from "react-dom/client"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { LoopStore, bendLimit, placeLoops } from "./cable-loops"
import type { LoopInput, LoopPoints } from "./cable-loops"
import { nearest, settle } from "./cable-settle"
import { LOOP_SEGMENTS } from "./loop-mesh"
import type { LoopTube } from "./loop-mesh"
import { packLoops, solveLoops, unpackLoops } from "./loop-solve"
import type { PlacedLoop } from "./loop-solve"
import { useSettledLoops } from "./settled-loops"
import type { RackCord } from "./settled-loops"
import type { LoopAnswer, LoopJob } from "./settle-worker"
import type { Vec3 } from "./way-geometry"

const R = 0.00305
const FACE = -0.4
const BOUNDS = { side: 0.225, door: null }

const cord = (
  n: number,
  a: [number, number],
  b: [number, number]
): LoopInput => ({
  id: `c-${n}`,
  numid: n,
  kind: "copper",
  radius: R,
  a: { p: [...a, FACE], dir: [0, 0, -1] },
  b: { p: [...b, FACE], dir: [0, 0, -1] },
})

/** The loops as they are placed, before they settle. */
function placed(cords: LoopInput[]): PlacedLoop[] {
  const at = placeLoops(cords, LOOP_SEGMENTS)
  return cords.map((c) => ({
    id: c.id,
    numid: c.numid,
    points: at.get(c.id)!,
    radius: R,
    bend: bendLimit(c),
  }))
}

function settled(tubes: PlacedLoop[]): LoopPoints[] {
  const pack = packLoops(tubes, BOUNDS)
  const got = unpackLoops(pack, settle(pack.input)!)
  return tubes.map((t) => got.get(t.id) ?? t.points)
}

/** Pairs of cords as near as `within` (m) or nearer. */
function tooNear(cords: readonly LoopPoints[], within: number): number {
  const flat = cords.map((c) => c.flat())
  const all = flat.flat()
  const starts = flat.map((_, i) =>
    flat.slice(0, i).reduce((n, f) => n + f.length / 3, 0)
  )
  let n = 0
  cords.forEach((a, i) => {
    for (let j = i + 1; j < cords.length; j++) {
      let least = Infinity
      for (let p = 0; p + 1 < a.length; p++)
        for (let q = 0; q + 1 < cords[j].length; q++)
          least = Math.min(least, nearest(all, starts[i] + p, starts[j] + q).d)
      if (least < within) n++
    }
  })
  return n
}
/** Overlapping by more than a third of a radius. */
const THROUGH = 2 * R - R / 3

const lengthOf = (p: LoopPoints) =>
  p
    .slice(1)
    .reduce((n, q, i) => n + Math.hypot(...q.map((v, k) => v - p[i][k])), 0)

/** Two panels of 24 patched to the switch between them, not in order. */
const patch = (n = 48) =>
  Array.from({ length: n }, (_, i) => {
    const top = i % 48 < 24 ? 1 : -1
    return cord(
      i,
      [0.2 - (i % 24) * 0.0165, 1 + top * 0.0445],
      [0.2 - ((i * 7) % 24) * 0.0142, 1 + top * 0.0065]
    )
  })

const crossing = () => [
  cord(1, [-0.03, 1.044], [0.03, 1]),
  cord(2, [0.03, 1.044], [-0.03, 1]),
]

describe("settling", () => {
  it("parts two cords that cross", () => {
    const a = placed(crossing())
    // Both in the very same depth: one through the other.
    a[1] = { ...a[1], points: a[0].points.map(([x, y, z]): Vec3 => [-x, y, z]) }
    const before = a.map((t) => t.points)
    expect(tooNear(before, THROUGH)).toBe(1)
    expect(tooNear(settled(a), THROUGH)).toBe(0)
  })

  it("leaves no cord of a mixed bundle going through another", () => {
    const tubes = placed(patch())
    expect(
      tooNear(
        tubes.map((t) => t.points),
        THROUGH
      )
    ).toBeGreaterThan(25)
    expect(tooNear(settled(tubes), THROUGH)).toBe(0)
  })

  it("keeps the ends, the length, the bend and the face", () => {
    const tubes = placed(patch())
    const { input } = packLoops(tubes, BOUNDS)
    const out = settle(input)!
    const { starts, points } = input
    const at = (p: Float32Array, i: number) =>
      [p[i * 3], p[i * 3 + 1], p[i * 3 + 2]] as Vec3
    for (let c = 0; c + 1 < starts.length; c++) {
      const [from, to] = [starts[c], starts[c + 1]]
      for (const i of [from, from + 1, to - 2, to - 1])
        expect(at(out, i)).toEqual(at(points, i))
      const cut = (p: Float32Array) =>
        Array.from({ length: to - from }, (_, i) => at(p, from + i))
      const now = cut(out)
      expect(Math.abs(lengthOf(now) / lengthOf(cut(points)) - 1)).toBeLessThan(
        0.025
      )
      for (let i = 1; i + 1 < now.length; i++) {
        const u = now[i].map((v, k) => v - now[i - 1][k])
        const w = now[i + 1].map((v, k) => v - now[i][k])
        const [lu, lw] = [Math.hypot(...u), Math.hypot(...w)]
        const cos = (u[0] * w[0] + u[1] * w[1] + u[2] * w[2]) / lu / lw
        const bend = (lu + lw) / 2 / Math.acos(Math.min(1, cos))
        // A squeezed cord may bend a little tighter.
        expect(bend).toBeGreaterThan(0.7 * input.bend[c])
      }
      for (const p of now) expect(p[2]).toBeLessThanOrEqual(FACE + 1e-6)
    }
  })

  it("keeps behind a closed door", () => {
    const tubes = placed(patch())
    const door =
      Math.min(...tubes.flatMap((t) => t.points.map((p) => p[2]))) - R
    const { input } = packLoops(tubes, { ...BOUNDS, door })
    const out = settle(input)!
    for (let i = 2; i < out.length; i += 3)
      expect(out[i]).toBeGreaterThanOrEqual(door + R - 1e-6)
  })

  it("gives the same picture every time, in any order", () => {
    const tubes = placed(patch())
    const first = settled(tubes)
    expect(settled(tubes)).toEqual(first)
    expect(settled([...tubes].reverse()).reverse()).toEqual(first)
  })

  it("moves nothing far from a new cord", () => {
    const old = patch(24)
    const far = patch(24).map((c) => ({
      ...c,
      id: `far-${c.id}`,
      a: { ...c.a, p: [c.a.p[0], c.a.p[1] + 0.3, FACE] as Vec3 },
      b: { ...c.b, p: [c.b.p[0], c.b.p[1] + 0.3, FACE] as Vec3 },
    }))
    const one = cord(99, [0.1, 1.02], [0.05, 0.98])
    const was = settled(placed([...old, ...far]))
    const now = settled(placed([...old, ...far, one]))
    expect(now.slice(24, 48)).toEqual(was.slice(24, 48))
    expect(now[0]).not.toBe(undefined)
  })

  it("leaves a cord nothing touches as it was", () => {
    const tubes = placed([
      cord(1, [-0.1, 1.044], [-0.1, 1]),
      cord(2, [0.1, 1.044], [0.1, 1]),
    ])
    expect(settled(tubes)[0]).toBe(tubes[0].points)
  })

  it("stops when it is out of time", () => {
    const { input } = packLoops(placed(patch()), BOUNDS)
    let asked = 0
    expect(settle(input, () => ++asked > 3)).toBeNull()
    expect(asked).toBe(4)
  })
})

describe("the settled loops of a view", () => {
  const jobs: { job: LoopJob; answer: () => void; fail: () => void }[] = []
  let started = 0
  let ended = 0
  class FakeWorker {
    onmessage: ((e: { data: LoopAnswer }) => void) | null = null
    onerror: (() => void) | null = null
    constructor() {
      started++
    }
    postMessage(job: LoopJob) {
      jobs.push({
        job,
        fail: () => this.onerror?.(),
        answer: () => {
          const got = solveLoops(job.cords, job.segments, job.bounds)
          this.onmessage?.({
            data: {
              id: job.id,
              points: Float32Array.from(
                job.cords.flatMap((c) => got.get(c.id)!.flat())
              ),
            },
          })
        },
      })
    }
    terminate() {
      ended++
    }
  }
  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal("Worker", FakeWorker)
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true)
  })
  const roots: Root[] = []
  afterEach(async () => {
    for (const root of roots.splice(0)) await act(async () => root.unmount())
    vi.unstubAllGlobals()
    vi.useRealTimers()
    jobs.length = started = ended = 0
  })

  const hang = (cords: LoopInput[]): RackCord[] =>
    cords.map((input) => ({
      input,
      tube: {
        cableId: input.id,
        cord: { label: input.id, ends: [] },
        color: "#fff",
        radius: R,
        bend: bendLimit(input),
        apart: [0, 0],
      } as unknown as RackCord["tube"],
    }))

  async function view(
    first: RackCord[],
    {
      store = new LoopStore(),
      rack = "r",
    }: { store?: LoopStore; rack?: string } = {}
  ) {
    let now: readonly LoopTube[] = []
    const View = ({ cords }: { cords: RackCord[] }) => {
      now = useSettledLoops(rack, cords, BOUNDS, store)
      return null
    }
    const root = createRoot(document.createElement("div"))
    roots.push(root)
    const show = (cords: RackCord[]) =>
      act(async () => root.render(createElement(View, { cords })))
    await show(first)
    return { show, now: () => now, points: () => now.map((t) => t.points) }
  }
  /** The ports have stopped arriving: now it asks. */
  const quiet = () => act(async () => void vi.advanceTimersByTime(200))
  const answer = (n: number) => act(async () => jobs[n].answer())
  const asPlaced = (cords: LoopInput[]) => placed(cords).map((t) => t.points)
  const near = (a: LoopPoints[], b: LoopPoints[]) => {
    expect(a).toHaveLength(b.length)
    a.forEach((pts, i) =>
      pts.forEach((p, j) =>
        p.forEach((v, k) => expect(v).toBeCloseTo(b[i][j][k], 5))
      )
    )
  }

  it("shows nothing, then the settled loops once", async () => {
    const v = await view(hang(patch()))
    await quiet()
    expect(v.now()).toHaveLength(0)
    await answer(0)
    near(v.points(), settled(placed(patch())))
    const was = v.now()
    // The same cords, fetched again: nothing is worked out or drawn anew.
    await v.show(hang(patch()))
    expect(jobs).toHaveLength(1)
    expect(v.now()).toBe(was)
  })

  it("shows the loops as placed when no worker answers", async () => {
    const v = await view(hang(patch()))
    await quiet()
    await act(async () => jobs[0].fail())
    expect(v.points()).toEqual(asPlaced(patch()))
  })

  it("keeps the others where they were while a new cord settles", async () => {
    const v = await view(hang(patch(30)))
    await quiet()
    await answer(0)
    const was = v.points()
    await v.show(hang(patch(31)))
    expect(v.points()).toEqual(was)
    await quiet()
    await answer(1)
    expect(v.points()).toHaveLength(31)
  })

  it("asks once, when the ports are in", async () => {
    const v = await view(hang(patch(10)))
    await v.show(hang(patch(30)))
    expect([v.now().length, jobs.length]).toEqual([0, 0])
    await quiet()
    expect(jobs.map((j) => j.job.cords.length)).toEqual([30])
    await answer(0)
    expect(v.now()).toHaveLength(30)
  })

  it("works out a rack after another in one worker", async () => {
    const store = new LoopStore()
    const a = await view(hang(patch(5)), { store, rack: "a" })
    const b = await view(hang(patch(6)), { store, rack: "b" })
    await quiet()
    expect([started, jobs.length]).toEqual([1, 1])
    await answer(0)
    await answer(1)
    expect([started, a.now().length, b.now().length]).toEqual([1, 5, 6])
  })

  it("remembers a rack until it is far away", async () => {
    const store = new LoopStore()
    const v = await view(hang(patch(5)), { store })
    await quiet()
    await answer(0)
    const was = v.points()
    await v.show([])
    expect(v.now()).toHaveLength(0)
    await v.show(hang(patch(5)))
    expect(v.points()).toEqual(was)
    await v.show([])
    store.forget("r")
    const again = await view(hang(patch(5)), { store })
    expect(again.now()).toHaveLength(0)
  })
})
