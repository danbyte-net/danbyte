// @vitest-environment jsdom
import { act, cleanup, render } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { SettingsGrid } from "./settings-card"

// A card is lower when it is wide. These suit three columns when there are two
// and two when there are three, so the grid must make up its mind.
const HEIGHTS: Record<number, number[]> = {
  1: [300, 300, 300, 300],
  2: [500, 250, 240, 500],
  3: [300, 260, 250, 1200],
}

let measure: () => void
const grid = () => document.querySelector<HTMLElement>("[data-settings-grid]")!
const count = () =>
  Number(/repeat\((\d)/.exec(grid().style.gridTemplateColumns)?.[1] ?? 1)

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(cb: () => void) {
        measure = cb
      }
      observe() {}
      disconnect() {}
    }
  )
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(2200)
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      const i = [...grid().children].indexOf(this.parentElement!)
      return { height: HEIGHTS[count()][i] } as DOMRect
    }
  )
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it("settles when each number of columns makes the other look better", () => {
  render(
    <SettingsGrid>
      <p key="a">a</p>
      <p key="b">b</p>
      <p key="c">c</p>
      <p key="d">d</p>
    </SettingsGrid>
  )
  const seen: number[] = []
  for (let frame = 0; frame < 20; frame++) {
    act(() => measure())
    seen.push(count())
  }
  expect(new Set(seen.slice(6))).toEqual(new Set([2]))
})
