import { describe, expect, it } from "vitest"

import { CableWayStore } from "./cable-way-store"

describe("which cable is lit", () => {
  it("is the selected port's, as if it were picked", () => {
    const s = new CableWayStore()
    s.setPort("a", false)
    expect([s.lit, s.followed, s.selected]).toEqual(["a", null, null])
    s.setPort(null, false)
    expect(s.lit).toBeNull()
  })

  it("is none while the ports come first; the port's cable is followed", () => {
    const s = new CableWayStore()
    s.setPort("a", true)
    expect([s.lit, s.followed]).toEqual([null, "a"])
  })

  it("is the last one chosen, a cable or a port", () => {
    const s = new CableWayStore()
    s.setPort("a", false)
    s.select("b")
    expect(s.lit).toBe("b")
    s.setPort("c", false)
    expect([s.lit, s.selected]).toEqual(["c", null])
    s.select("b")
    s.setPort("c", true)
    expect([s.lit, s.followed]).toEqual(["b", null])
  })
})
