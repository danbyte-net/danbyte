import { describe, expect, it } from "vitest"
import * as THREE from "three"

import { CordFadeStore, fadedMaterialOf } from "./cord-fade"
import { loopLook } from "./loop-mesh"

const NONE = {
  all: false,
  covering: new Set<string>(),
  stay: [] as string[],
  followed: null as string | null,
}

describe("a loop's look", () => {
  const covering = new Set(["a", "b"])

  it("fades in front of a device, but for the cable that is pointed at", () => {
    const f = { ...NONE, covering, stay: ["b"] }
    expect(["a", "b", "c"].map((id) => loopLook(id, f))).toEqual([1, 0, 0])
  })

  it("fades with every other one while a cable is lit", () => {
    const f = { ...NONE, all: true, covering, stay: ["b"] }
    expect(["a", "b", "c"].map((id) => loopLook(id, f))).toEqual([1, 1, 1])
  })

  it("fades less at the selected port while the ports come first", () => {
    const f = { ...NONE, all: true, covering, followed: "a" }
    expect(["a", "b"].map((id) => loopLook(id, f))).toEqual([2, 1])
  })
})

describe("the plugs of faded cables", () => {
  it("are told per device, and only on a change", () => {
    const s = new CordFadeStore()
    let told = 0
    s.subscribe(() => told++)
    s.set("loops", new Set(["d1|2", "d1|1", "d2|1"]))
    s.set("loops", new Set(["d1|1", "d1|2", "d2|1"]))
    expect(told).toBe(1)
    expect(s.ports("d1")).toBe("1\u00002")
    s.set("ways", new Set(["d1|3"]))
    expect(s.ports("d1")).toBe("1\u00002\u00003")
    s.set("loops", new Set())
    expect(s.ports("d2")).toBe("")
  })

  it("keep their colour and write no depth", () => {
    const m = new THREE.MeshStandardMaterial({ color: "#2563eb" })
    const f = fadedMaterialOf(m) as THREE.MeshStandardMaterial
    expect(f).toBe(fadedMaterialOf(m))
    expect([f.transparent, f.depthWrite, m.transparent]).toEqual([
      true,
      false,
      false,
    ])
    expect(f.color.getHexString()).toBe("2563eb")
  })
})
