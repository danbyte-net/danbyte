// @vitest-environment jsdom
import { act, cleanup, fireEvent, renderHook } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { setLidsShown, useLidsShown, useViewKey } from "./lids-pref"
import { lidShown } from "./rack-pathways"

afterEach(() => {
  cleanup()
  setLidsShown(null)
  document.body.innerHTML = ""
})

describe("a cable manager's lid", () => {
  it("follows the cables until the viewer chose", () => {
    expect(lidShown("", "show")).toBe(false)
    expect(lidShown("auto", "hide")).toBe(true)
    expect(lidShown("on", "show")).toBe(true)
    expect(lidShown("off", "hide")).toBe(false)
  })

  it("then is as chosen, but for a manager without one", () => {
    expect(lidShown("", "show", true)).toBe(true)
    expect(lidShown("on", "hide", false)).toBe(false)
    expect(lidShown("off", "show", true)).toBe(false)
  })

  it("keeps the choice in the browser", () => {
    const { result } = renderHook(() => useLidsShown("show"))
    expect(result.current).toBe(false)
    act(() => setLidsShown(true))
    expect(result.current).toBe(true)
    expect(window.localStorage.getItem("danbyte.lids.shown")).toBe("on")
    act(() => setLidsShown(null))
    expect(window.localStorage.getItem("danbyte.lids.shown")).toBeNull()
  })
})

describe("a view's key", () => {
  it("acts only when the view has the keys and nothing is typed in", () => {
    const act_ = vi.fn()
    let over = true
    renderHook(() => useViewKey("l", act_, () => over))
    fireEvent.keyDown(window, { key: "l" })
    expect(act_).toHaveBeenCalledTimes(1)
    fireEvent.keyDown(window, { key: "l", ctrlKey: true })
    fireEvent.keyDown(window, { key: "l", repeat: true })
    fireEvent.keyDown(window, { key: "k" })
    const field = document.body.appendChild(document.createElement("input"))
    fireEvent.keyDown(field, { key: "l" })
    over = false
    fireEvent.keyDown(window, { key: "l" })
    expect(act_).toHaveBeenCalledTimes(1)
  })
})
