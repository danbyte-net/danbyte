import { describe, expect, it } from "vitest"

import { cssColorToHex, oklchToSrgb } from "./css-color"

describe("css colours for canvas code", () => {
  it("turns the tokens' oklch into hex", () => {
    // white, black and Tailwind's violet-400 (oklch 0.702 0.183 293.541).
    expect(cssColorToHex("oklch(1 0 0)")).toBe("#ffffff")
    expect(cssColorToHex("oklch(0 0 0)")).toBe("#000000")
    expect(cssColorToHex("oklch(0.702 0.183 293.541)")).toBe("#a684ff")
    expect(cssColorToHex("oklch(70.2% 0.183 293.541)")).toBe("#a684ff")
  })

  it("passes hex and rgb on, and refuses the rest", () => {
    expect(cssColorToHex("#ABC")).toBe("#aabbcc")
    expect(cssColorToHex(" #a1b2c3 ")).toBe("#a1b2c3")
    expect(cssColorToHex("rgb(255, 0, 128)")).toBe("#ff0080")
    expect(cssColorToHex("var(--x)")).toBeNull()
    expect(cssColorToHex("")).toBeNull()
  })

  it("clamps out-of-gamut colours", () => {
    for (const v of oklchToSrgb(0.7, 0.4, 150)) {
      expect(v).toBeGreaterThanOrEqual(0)
      expect(v).toBeLessThanOrEqual(1)
    }
  })
})
