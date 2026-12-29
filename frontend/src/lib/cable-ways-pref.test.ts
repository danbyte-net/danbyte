import { describe, expect, it } from "vitest"

import { readCableShape, readCableWaysMode } from "./cable-ways-pref"

describe("the stored cable choices", () => {
  it("fall back to their defaults", () => {
    expect(readCableShape("natural")).toBe("natural")
    expect(readCableShape(null)).toBe("straight")
    expect(readCableShape("curly")).toBe("straight")
    expect(readCableWaysMode(null)).toBe("show")
  })
})
