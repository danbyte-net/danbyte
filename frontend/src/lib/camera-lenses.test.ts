import { describe, expect, it } from "vitest"

import { NEW_LENS, lensDrafts, lensPayload, lensSummary } from "./camera-lenses"

const CAMERA = {
  lenses: [
    { name: "1", fov_h: 101, fov_v: 52 },
    { name: "Zoom", fov_h: 59.4, fov_v: 33, fov_h_tele: 2.3, fov_v_tele: 1.3 },
  ],
}

describe("a device type's lenses in its form", () => {
  it("come back as they were", () => {
    expect(lensPayload(lensDrafts(CAMERA))).toEqual(CAMERA)
    expect(lensDrafts(null)).toEqual([])
  })

  it("leaves an empty row out, and is null without any", () => {
    expect(lensPayload([NEW_LENS])).toBeNull()
    expect(lensPayload([{ ...NEW_LENS, fov_h: " 90 " }])).toEqual({
      lenses: [{ fov_h: 90 }],
    })
  })

  it("reads as one line", () => {
    expect(lensSummary(CAMERA)).toBe(
      "1: 101° × 52°, Zoom: 59.4° × 33° to 2.3° × 1.3°"
    )
    expect(lensSummary(null)).toBeNull()
  })
})
