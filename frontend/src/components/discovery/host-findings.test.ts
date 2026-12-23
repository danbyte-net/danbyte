import { describe, expect, it } from "vitest"

import { countWithFound } from "./host-findings"

describe("a tab's count", () => {
  it("shows what waits apart from what is recorded", () => {
    expect(countWithFound(2, 5)).toBe("2 · 5 found")
    expect(countWithFound(0, 5)).toBe("5 found")
    expect(countWithFound(2, 0)).toBe(2)
    expect(countWithFound(0, 0)).toBeUndefined()
  })
})
