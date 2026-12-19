// @vitest-environment jsdom
import { render } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { KeepInView } from "./keep-in-view"

afterEach(() => vi.restoreAllMocks())

describe("KeepInView", () => {
  it("mounts outside a react-three-fiber canvas, as drei's Html renders it", () => {
    const { getByText } = render(
      <KeepInView>
        <span>card</span>
      </KeepInView>
    )
    expect(getByText("card")).toBeTruthy()
  })

  it("moves the card back inside its canvas", () => {
    const frames: FrameRequestCallback[] = []
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
      frames.push(cb)
      return frames.length
    })
    const host = document.createElement("div")
    const canvas = document.createElement("canvas")
    host.appendChild(canvas)
    const slot = document.createElement("div")
    host.appendChild(slot)
    document.body.appendChild(host)
    vi.spyOn(canvas, "getBoundingClientRect").mockReturnValue(
      DOMRect.fromRect({ x: 0, y: 0, width: 400, height: 300 })
    )
    const { getByText } = render(
      <KeepInView>
        <span>card</span>
      </KeepInView>,
      { container: slot }
    )
    const wrap = getByText("card").parentElement as HTMLElement
    vi.spyOn(wrap, "getBoundingClientRect").mockReturnValue(
      DOMRect.fromRect({ x: 350, y: 50, width: 100, height: 20 })
    )
    frames.shift()?.(0)
    expect(wrap.style.transform).toBe("translate(-58px, 0px)")
    host.remove()
  })
})
