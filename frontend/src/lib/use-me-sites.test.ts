import { describe, expect, it } from "vitest"

import { writesOnlyElsewhere } from "./use-me"

describe("writesOnlyElsewhere", () => {
  it("is true only when every write grant is at other sites", () => {
    expect(writesOnlyElsewhere(["north"], "hq")).toBe(true)
    expect(writesOnlyElsewhere(["north"], "north")).toBe(false)
  })
  it("leaves people without a site limit to their grants", () => {
    expect(writesOnlyElsewhere("all", "hq")).toBe(false)
    expect(writesOnlyElsewhere([], "hq")).toBe(false)
    expect(writesOnlyElsewhere(undefined, "hq")).toBe(false)
  })
})
