import { describe, expect, it } from "vitest"

import {
  defaultScope,
  localConflict,
  quickAddScope,
  scopedOptions,
  usableAt,
  usableByScope,
} from "@/lib/locality"

const A = { id: "a", name: "Aarhus" }
const B = { id: "b", name: "Berlin" }
const rows = [
  { id: "g", name: "Core", owning_site: null },
  { id: "la", name: "Core (Aarhus)", owning_site: A },
  { id: "lb", name: "Core (Berlin)", owning_site: B },
]

describe("locality", () => {
  it("offers global rows plus the object's site under separation", () => {
    expect(usableAt(rows, "a", true).map((r) => r.id)).toEqual(["g", "la"])
    expect(usableAt(rows, "a", false)).toHaveLength(3)
    expect(usableAt(rows, null, true)).toHaveLength(3)
  })

  it("lets a global entry name only global ones", () => {
    expect(usableByScope(rows, null, true).map((r) => r.id)).toEqual(["g"])
    expect(usableByScope(rows, "b", true).map((r) => r.id)).toEqual(["g", "lb"])
    expect(usableByScope(rows, null, false)).toHaveLength(3)
  })

  it("groups local options first under their site", () => {
    const opts = scopedOptions(rows, "a", true)
    expect(opts.map((o) => [o.value, o.group])).toEqual([
      ["la", "Local - Aarhus"],
      ["g", "Global"],
    ])
    // No headings while every option is global.
    expect(scopedOptions(rows, "x", true)).toEqual([
      { value: "g", label: "Core", group: undefined },
    ])
  })

  it("keeps another site's entry listed while it is the value", () => {
    const opts = scopedOptions(rows, "a", true, undefined, "lb")
    expect(opts.at(-1)).toEqual({
      value: "lb",
      label: "Core (Berlin)",
      group: undefined,
      note: "Local to Berlin",
    })
    expect(scopedOptions(rows, "a", true, undefined, "la")).toHaveLength(2)
  })

  it("asks for another entry once the site is changed", () => {
    const at = (id: string, was = "b") => ({ id, name: "Aarhus", was })
    expect(localConflict(rows, "lb", at("a"), true, "lb")).toBe(
      "Core (Berlin) is local to Berlin. Pick another for Aarhus."
    )
    expect(localConflict(rows, "g", at("a"), true, "lb")).toBeUndefined()
    expect(localConflict(rows, "lb", at("b"), true, "lb")).toBeUndefined()
    expect(localConflict(rows, "lb", at("a"), false, "lb")).toBeUndefined()
    // A value the object already had there may stay.
    expect(localConflict(rows, "lb", at("a", "a"), true, "lb")).toBeUndefined()
  })

  it("lands a site editor's quick-add at the object's site", () => {
    expect(quickAddScope("a", true, ["a"])).toEqual({ owning_site_id: "a" })
    expect(quickAddScope("a", true, "all")).toEqual({})
    expect(quickAddScope("a", false, ["a"])).toEqual({})
    expect(quickAddScope("b", true, ["a"])).toEqual({})
  })

  it("starts a site editor's new entry at their site", () => {
    expect(defaultScope(true, ["a", "b"])).toBe("a")
    expect(defaultScope(true, "all")).toBeNull()
    expect(defaultScope(false, ["a"])).toBeNull()
  })
})
