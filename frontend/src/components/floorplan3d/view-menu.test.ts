// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ViewControl } from "./view-control"
import type { MenuSpot } from "./view-control"
import { viewMenuGroups } from "./view-menu"

const room = { walk: true, plan: true, marked: false, jumps: 0 }
const floor = { kind: "floor", normal: [0, 1, 0] } as const

describe("what the menu at the mouse offers", () => {
  it("everything on a surface in a room with something marked", () => {
    expect(
      viewMenuGroups({ ...room, spot: floor, marked: true, jumps: 2 })
    ).toEqual([
      ["select", "look", "walk"],
      ["centre", "go", "straight", "deselect"],
      ["top", "front", "fit", "back"],
    ])
  })

  it("no way to go to nothing", () => {
    const spot = { kind: "free", normal: null } as const
    expect(viewMenuGroups({ ...room, spot })).toEqual([
      ["select", "look", "walk"],
      ["top", "front", "fit"],
    ])
  })

  it("no walk and no plan sides for a lone object", () => {
    const o = { ...room, walk: false, plan: false, spot: floor }
    expect(viewMenuGroups(o)).toEqual([
      ["select", "look"],
      ["centre", "go", "straight"],
      ["fit"],
    ])
  })
})

describe("one menu for a press", () => {
  const at = { x: 1, y: 2 } as MenuSpot
  beforeEach(() => void vi.useFakeTimers())
  afterEach(() => void vi.useRealTimers())

  const view = () => {
    const v = new ViewControl()
    v.openMenu = vi.fn()
    return v
  }

  it("the view's own where the object has none", async () => {
    const v = view()
    v.askMenu(at)
    await vi.runAllTimersAsync()
    expect(v.openMenu).toHaveBeenCalledExactlyOnceWith(at)
  })

  it("the object's instead", async () => {
    const v = view()
    v.askMenu(at)
    v.claim(Promise.resolve(true))
    await vi.runAllTimersAsync()
    expect(v.openMenu).not.toHaveBeenCalled()
  })

  it("the view's after all when the object's has nothing in it", async () => {
    const v = view()
    v.askMenu(at)
    v.claim(Promise.resolve(false))
    await vi.runAllTimersAsync()
    expect(v.openMenu).toHaveBeenCalledOnce()
  })
})
