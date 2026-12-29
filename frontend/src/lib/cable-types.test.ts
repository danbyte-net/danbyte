import { describe, expect, it } from "vitest"

import {
  lengthText,
  newPart,
  parseLengths,
  pasteParts,
  severalParts,
} from "./cable-types"

describe("parseLengths", () => {
  it.each([
    ["0.5 1 2", ["0.5", "1", "2"]],
    ["0,5; 1, 2m 3m", ["0.5", "1", "2", "3"]],
    ["1 1.0 x 0", ["1"]],
  ])("%s", (text, want) => expect(parseLengths(text)).toEqual(want))
})

describe("severalParts", () => {
  it("makes every length in every color, less what is there", () => {
    const have = [newPart({ length: "1", color: "#2563EB" })]
    const rows = severalParts(["1", "2"], "m", ["#2563eb", "#dc2626"], have)
    expect(rows.map((r) => [r.length, r.color])).toEqual([
      ["2", "#2563eb"],
      ["1", "#dc2626"],
      ["2", "#dc2626"],
    ])
  })
  it("needs a length or a color", () => {
    expect(severalParts([], "m", [], [])).toEqual([])
    expect(severalParts(["3"], "m", [], [])).toHaveLength(1)
  })
})

it("pastes part numbers down the rows", () => {
  const rows = [newPart({ length: "1" }), newPart({ length: "2" })]
  const out = pasteParts(rows, 1, "B\r\nC\r\n")!
  expect(out.map((p) => [p.part_number, p.length])).toEqual([
    ["", "1"],
    ["B", "2"],
    ["C", ""],
  ])
  expect(pasteParts(rows, 0, "one")).toBeNull()
})

it("writes a length without the zeros", () => {
  expect(lengthText("2.00", "m")).toBe("2 m")
  expect(lengthText(null, "m")).toBe("")
})
