// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import {
  CAMERA_MODE_KEY,
  DRAG_MOVES_KEY,
  readCameraMode,
  readDragMoves,
  resetCameraMode,
  setCameraMode,
  setDragMoves,
} from "./camera-mode"

beforeEach(() => {
  window.localStorage.clear()
  resetCameraMode()
})
afterEach(() => {
  vi.restoreAllMocks()
})

describe("camera mode", () => {
  it("selects by default and keeps a choice in this browser", () => {
    expect(readCameraMode()).toBe("select")
    setCameraMode("look")
    resetCameraMode()
    expect(readCameraMode()).toBe("look")
  })

  it("keeps a saved Pan as what a drag does", () => {
    window.localStorage.setItem(CAMERA_MODE_KEY, "pan")
    expect(readDragMoves()).toBe(true)
    expect(readCameraMode()).toBe("select")
    // Kept over the next mode change and the next visit.
    setCameraMode("look")
    resetCameraMode()
    expect(readDragMoves()).toBe(true)
    setDragMoves(false)
    resetCameraMode()
    expect(readDragMoves()).toBe(false)
  })

  it("offers it to nobody who never had it", () => {
    window.localStorage.setItem(CAMERA_MODE_KEY, "orbit")
    expect(readCameraMode()).toBe("select")
    expect(readDragMoves()).toBeNull()
    expect(window.localStorage.getItem(DRAG_MOVES_KEY)).toBeNull()
  })

  it("still switches when storage is blocked", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked")
    })
    setCameraMode("look")
    expect(readCameraMode()).toBe("look")
  })
})
