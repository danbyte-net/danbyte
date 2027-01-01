// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { act } from "react"
import { afterEach, describe, expect, it } from "vitest"

import { ViewHint } from "./view-hint"
import { WALK_CONTROLS, WalkControls } from "./walk-legend"
import { showWalk, toggleWalkLegend, useWalkLegend } from "./walk-store"

afterEach(() => {
  cleanup()
  showWalk({ on: false, zoom: null })
})

function Open() {
  return <p>{useWalkLegend() ? "open" : "folded"}</p>
}

describe("the legend of Walk", () => {
  it("lists every control with its keys", () => {
    render(<WalkControls />)
    for (const c of WALK_CONTROLS) {
      expect(screen.getByText(c.does)).toBeTruthy()
      for (const k of c.keys) expect(screen.getByText(k)).toBeTruthy()
    }
  })
  it("folds and opens by its key, and is remembered", () => {
    render(<Open />)
    expect(screen.getByText("open")).toBeTruthy()
    act(() => toggleWalkLegend())
    expect(screen.getByText("folded")).toBeTruthy()
    expect(localStorage.getItem("floorplan:3d-walk-legend")).toBe("closed")
    act(() => toggleWalkLegend())
    expect(screen.getByText("open")).toBeTruthy()
  })
  it("takes the place of the hint line", () => {
    const { container } = render(<ViewHint onDismiss={() => undefined} />)
    expect(container.textContent).toContain("Scroll zooms")
    act(() => showWalk({ on: true, zoom: null }))
    expect(container.textContent).toBe("")
  })
})
