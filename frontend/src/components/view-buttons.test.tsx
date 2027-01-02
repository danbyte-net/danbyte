// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { PortsToggle } from "@/components/ports-toggle"
import { RackDisplayMenu } from "@/components/rack-display-menu"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ViewButtons } from "@/components/view-buttons"
import { setPluggablesMode } from "@/lib/pluggables-pref"
import { setPortsOutlined, useDrawnPluggables } from "@/lib/ports-outlined"

vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ faceplatePortLabels: "name" }),
}))

beforeEach(() => {
  setPortsOutlined(false)
  setPluggablesMode("show")
})
afterEach(cleanup)

const show = (node: React.ReactNode) =>
  render(<TooltipProvider>{node}</TooltipProvider>)

describe("the buttons over a view", () => {
  it("has the mouse modes and Reset view", () => {
    const reset = vi.fn()
    show(<ViewButtons onReset={reset} />)
    for (const name of ["Select", "Look around"])
      expect(screen.getByRole("button", { name })).toBeTruthy()
    // No room to walk in.
    expect(screen.queryByRole("button", { name: "Walk" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Reset view" }))
    expect(reset).toHaveBeenCalledOnce()
  })

  it("leaves Reset view out where there is nothing to go back to", () => {
    show(<ViewButtons />)
    expect(screen.queryByRole("button", { name: "Reset view" })).toBeNull()
  })
})

describe("Ports", () => {
  it("ghosts what sits in the ports while it is on", () => {
    const { result } = renderHook(() => useDrawnPluggables())
    expect(result.current).toBe("show")
    show(<PortsToggle />)
    const button = screen.getByRole("button", { name: "Ports" })
    fireEvent.click(button)
    expect(button.getAttribute("aria-pressed")).toBe("true")
    expect(result.current).toBe("ghost")
    // Hidden stays hidden.
    act(() => setPluggablesMode("hide"))
    expect(result.current).toBe("hide")
    act(() => setPluggablesMode("show"))
    fireEvent.click(button)
    expect(result.current).toBe("show")
  })
})

describe("the rack's Display menu", () => {
  it("holds every choice, and says why the shape can't change", () => {
    show(<RackDisplayMenu quality="low" cables onCables={() => {}} />)
    fireEvent.click(screen.getByRole("button", { name: "Display" }))
    for (const label of [
      "Pluggables",
      "Port labels",
      "Blank panels",
      "Cables in racks",
      "Cable shape",
      "Stack cables",
      "Lids",
      "Cable manager fill",
    ])
      expect(screen.getAllByLabelText(label).length).toBeGreaterThan(0)
    expect(
      screen.getByRole("combobox", { name: "Cable shape" })
    ).toHaveProperty("disabled", true)
  })
})
