import { describe, expect, it } from "vitest"

import { addressInRange } from "./prefix-tree"

describe("addressInRange", () => {
  it("is inclusive at both ends", () => {
    expect(addressInRange("203.0.113.61", "203.0.113.61", "203.0.113.67")).toBe(
      true
    )
    expect(addressInRange("203.0.113.67", "203.0.113.61", "203.0.113.67")).toBe(
      true
    )
    expect(addressInRange("203.0.113.60", "203.0.113.61", "203.0.113.67")).toBe(
      false
    )
    expect(addressInRange("203.0.113.68", "203.0.113.61", "203.0.113.67")).toBe(
      false
    )
  })
  it("rejects junk and mixed families", () => {
    expect(addressInRange("203.0.113.", "203.0.113.61", "203.0.113.67")).toBe(
      false
    )
    expect(addressInRange("203.0.113.", "203.0.113.0", "203.0.113.9")).toBe(
      false
    )
    expect(addressInRange("2001:db8::5", "203.0.113.61", "203.0.113.67")).toBe(
      false
    )
    expect(addressInRange("2001:db8::5", "2001:db8::1", "2001:db8::9")).toBe(
      true
    )
  })
})
