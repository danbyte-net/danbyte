import { describe, expect, it } from "vitest"

import { readCableShape, readCableWaysMode } from "./cable-ways-pref"

describe("the stored cable choices", () => {
  it("fall back to their defaults", () => {
    expect(readCableShape(null)).toBe("natural")
    expect(readCableShape("curly")).toBe("natural")
    expect(readCableWaysMode(null)).toBe("show")
  })

  it("keep Straight for who chose it", () => {
    expect(readCableShape("straight")).toBe("straight")
  })
})
