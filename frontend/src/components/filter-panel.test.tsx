// @vitest-environment jsdom
import { useState } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react"

import { FiltersButton, FilterPanelScope } from "./filter-panel"
import { FacetGroup, FilterRail, facetSets } from "./filter-rail"
import { forgetFilterPanel, setFilterPanel } from "@/lib/filter-panel"

const prefs = vi.hoisted((): { values: Record<string, unknown> } => ({
  values: {},
}))
vi.mock("@/lib/use-user-prefs", () => ({ useUserPrefs: () => prefs }))

beforeEach(() => {
  prefs.values = {}
  sessionStorage.clear()
  localStorage.clear()
  forgetFilterPanel()
})
afterEach(cleanup)

const OPTIONS = ["active", "planned"].map((v) => ({
  value: v,
  label: v,
  count: 1,
}))

/** A list with two facets, `status` starting out as a link would set it. */
function List({ status = [] as string[], scoped = true, startClosed = false }) {
  const [a, setA] = useState(new Set(status))
  const [b, setB] = useState(new Set<string>())
  const rail = (
    <FilterRail {...facetSets([a, setA], [b, setB])}>
      <FacetGroup
        label="Status"
        options={OPTIONS}
        selected={a}
        onToggle={(v) => setA(new Set([...a, v]))}
      />
      <FacetGroup
        label="Role"
        options={OPTIONS}
        selected={b}
        onToggle={(v) => setB(new Set([...b, v]))}
      />
    </FilterRail>
  )
  if (!scoped) return rail
  return (
    <FilterPanelScope rail={rail} startClosed={startClosed}>
      {rail}
      <FiltersButton />
      <input aria-label="Search" />
      <div role="menu" tabIndex={0} aria-label="Columns" />
      <output>{[...a, ...b].join(",") || "all"}</output>
    </FilterPanelScope>
  )
}

const panel = () => screen.getByLabelText("Filters", { selector: "aside" })
const isShown = () => panel().className.includes("lg:flex")
const button = () => screen.getByRole("button", { name: /^Filters/ })
const shiftF = (el: Element | Window = window) =>
  fireEvent.keyDown(el, { key: "F", shiftKey: true })

describe("the filter panel (#589)", () => {
  it("shows by default, and hides by the button or the panel's own", () => {
    render(<List />)
    expect(isShown()).toBe(true)
    fireEvent.click(button())
    expect(isShown()).toBe(false)
    fireEvent.click(button())
    expect(isShown()).toBe(true)
    fireEvent.click(screen.getByRole("button", { name: "Hide filters" }))
    expect(isShown()).toBe(false)
  })

  it("follows the preference until the button overrides it in this tab", () => {
    prefs.values = { show_filters: false }
    const { unmount } = render(<List />)
    expect(isShown()).toBe(false)
    fireEvent.click(button())
    expect(isShown()).toBe(true)
    // The next list in this tab.
    unmount()
    const next = render(<List />)
    expect(isShown()).toBe(true)
    // A new tab has no choice of its own.
    next.unmount()
    sessionStorage.clear()
    forgetFilterPanel()
    render(<List />)
    expect(isShown()).toBe(false)
  })

  it("does not show a panel to take it away while the preference loads", () => {
    localStorage.setItem(
      "danbyte-first-paint",
      JSON.stringify({ id: 1, show_filters: false })
    )
    render(<List />)
    expect(isShown()).toBe(false)
  })

  it("starts closed on a short table, and opens there only", () => {
    const { unmount } = render(<List startClosed />)
    expect(isShown()).toBe(false)
    fireEvent.click(button())
    expect(isShown()).toBe(true)
    fireEvent.click(button())
    expect(isShown()).toBe(false)
    // The other lists keep what they had.
    unmount()
    render(<List />)
    expect(isShown()).toBe(true)
  })

  it("goes back to the preference when that is saved", () => {
    prefs.values = { show_filters: true }
    render(<List />)
    fireEvent.click(button())
    expect(isShown()).toBe(false)
    act(() => setFilterPanel(null))
    expect(isShown()).toBe(true)
  })

  it("says how many filters are on while hidden, and clears them", () => {
    setFilterPanel(false)
    render(<List status={["active", "planned"]} />)
    expect(isShown()).toBe(false)
    expect(within(button()).getByLabelText("1 on")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }))
    expect(screen.getByRole("status").textContent).toBe("all")
    expect(within(button()).queryByLabelText(/on$/)).toBeNull()
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull()
  })

  it("counts what is ticked after it was hidden and shown again", () => {
    render(<List />)
    fireEvent.click(screen.getAllByRole("checkbox")[0])
    fireEvent.click(screen.getAllByRole("checkbox")[2])
    fireEvent.click(button())
    expect(within(button()).getByLabelText("2 on")).toBeTruthy()
  })

  it("answers Shift+F, but not while typing or in a menu", () => {
    render(<List />)
    shiftF()
    expect(isShown()).toBe(false)
    shiftF(screen.getByLabelText("Search"))
    shiftF(screen.getByRole("menu"))
    expect(isShown()).toBe(false)
    fireEvent.keyDown(window, { key: "f" })
    fireEvent.keyDown(window, { key: "F", shiftKey: true, ctrlKey: true })
    expect(isShown()).toBe(false)
    shiftF()
    expect(isShown()).toBe(true)
  })

  it("never hides a panel without a button beside it", () => {
    setFilterPanel(false)
    render(<List scoped={false} />)
    expect(isShown()).toBe(true)
    expect(screen.queryByRole("button", { name: "Hide filters" })).toBeNull()
  })

  describe("floating filters", () => {
    beforeEach(() => {
      prefs.values = { float_filters: true, show_filters: true }
      vi.stubGlobal(
        "ResizeObserver",
        class {
          observe() {}
          unobserve() {}
          disconnect() {}
        }
      )
    })
    afterEach(() => vi.unstubAllGlobals())
    const float = () => screen.queryByRole("dialog", { name: "Filters" })
    const docked = () =>
      document.querySelector<HTMLElement>("aside.w-64")!.className

    it("start closed, never beside the table, whatever the other setting", () => {
      render(<List />)
      expect(docked()).not.toContain("lg:flex")
      expect(float()).toBeNull()
    })

    it("filter live and stay open for several values", () => {
      render(<List />)
      fireEvent.click(button())
      const boxes = () => within(float()!).getAllByRole("checkbox")
      fireEvent.click(boxes()[0])
      fireEvent.click(boxes()[2])
      expect(float()).toBeTruthy()
      expect(screen.getByRole("status").textContent).toBe("active,active")
      expect(within(button()).getByLabelText("2 on")).toBeTruthy()
      fireEvent.click(screen.getByRole("button", { name: "Clear filters" }))
      expect(screen.getByRole("status").textContent).toBe("all")
      expect(float()).toBeTruthy()
    })

    it("close by the button, Shift+F, Escape and a click elsewhere", async () => {
      render(<List />)
      fireEvent.click(button())
      fireEvent.click(button())
      expect(float()).toBeNull()
      shiftF()
      expect(float()).toBeTruthy()
      shiftF(float()!)
      expect(float()).toBeNull()
      shiftF()
      fireEvent.keyDown(float()!, { key: "Escape" })
      expect(float()).toBeNull()
      shiftF()
      // The outside listener starts a tick after opening.
      await act(() => new Promise((r) => setTimeout(r, 5)))
      fireEvent.pointerDown(screen.getByRole("status"))
      expect(float()).toBeNull()
    })
  })
})
