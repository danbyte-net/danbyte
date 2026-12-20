import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { stageLight } from "./stage"

describe("stageLight", () => {
  it("compresses highlights with AgX where the renderer tone maps", () => {
    expect(stageLight("low").toneMapping).toBe(THREE.AgXToneMapping)
    expect(stageLight("medium").toneMapping).toBe(THREE.AgXToneMapping)
  })

  it("lowers the lights at High, whose composer turns tone mapping off", () => {
    const high = stageLight("high")
    const medium = stageLight("medium")
    expect(high.toneMapping).toBeNull()
    expect(high.ambient).toBeLessThan(medium.ambient)
    expect(high.key).toBeLessThan(medium.key)
    expect(high.environment).toBeLessThan(medium.environment)
  })
})
