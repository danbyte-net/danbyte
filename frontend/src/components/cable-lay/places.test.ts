import { describe, expect, it } from "vitest"

import { bundleTarget, cableTarget } from "./places"
import type { Section } from "./places"

const ring = (number: number, x: number) => ({
  number,
  id: null,
  name: "",
  x,
  y: 10,
  r: 10,
})
const section = (over: Partial<Section>): Section => ({
  id: "a",
  name: "a",
  x: 0,
  width: 100,
  full: 0,
  tooFull: false,
  bundled: false,
  divider: false,
  cables: [],
  rings: [],
  ...over,
})
const two = [
  section({ id: "flat" }),
  section({
    id: "round",
    x: 100,
    bundled: true,
    rings: [ring(1, 110), ring(2, 132), ring(4, 154)],
  }),
]

describe("cables dropped", () => {
  it("go into the section, or the bundle, under the pointer", () => {
    expect(cableTarget(two, 30, 10)).toEqual({ section: "flat", bundle: null })
    expect(cableTarget(two, 132, 12)).toEqual({ section: "round", bundle: 2 })
  })
  it("make a new bundle on free space", () => {
    expect(cableTarget(two, 185, 10)?.bundle).toBe("new")
    expect(cableTarget(two, 110, 50)?.bundle).toBe("new")
  })
  it("beside the drawing go to the nearest section", () => {
    expect(cableTarget(two, -5, 10)?.section).toBe("flat")
    expect(cableTarget(two, 205, 10)?.section).toBe("round")
  })
})

describe("a bundle dropped", () => {
  const from = (bundle: number) => ({ section: "round", bundle })
  it("stands in front of the one it is left of", () => {
    expect(bundleTarget(two, from(4), 105, 10)?.before).toBe(1)
    expect(bundleTarget(two, from(1), 136, 10)?.before).toBe(4)
    expect(bundleTarget(two, from(1), 170, 10)?.before).toBeNull()
  })
  it("stays where it is next to its own place", () => {
    expect(bundleTarget(two, from(2), 132, 10)).toBeNull()
    expect(bundleTarget(two, from(2), 115, 10)).toBeNull()
    expect(bundleTarget(two, from(2), 150, 10)).toBeNull()
  })
  it("goes into another section", () => {
    expect(bundleTarget(two, from(2), 20, 10)).toEqual({
      section: "flat",
      before: null,
    })
  })
})
