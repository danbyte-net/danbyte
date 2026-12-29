// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { FloorPlanCablePath } from "@/lib/api"

import { UnroutedChip, unroutedCount } from "./unrouted-chip"

const cable = (a: string[], b: string[], routed = false) =>
  ({
    a_tiles: a,
    b_tiles: b,
    path: routed ? { legs: [] } : null,
  }) as unknown as FloorPlanCablePath

const CABLES = [cable(["r1"], ["r2"]), cable(["r1"], ["r3"])]

beforeEach(() => sessionStorage.clear())
afterEach(cleanup)

describe("the cables without a route", () => {
  it("are those between two tiles with none stored", () => {
    expect(
      unroutedCount([
        ...CABLES,
        cable(["r1"], ["r2"], true),
        cable(["r1"], ["r1"]),
        cable(["r1"], []),
      ])
    ).toBe(2)
  })

  it("lead to Document routes for who may route them", () => {
    const onDocument = vi.fn()
    render(<UnroutedChip planId="p" cables={CABLES} onDocument={onDocument} />)
    expect(screen.getByText(/cables without a route/).textContent).toBe(
      "2 cables without a route"
    )
    fireEvent.click(screen.getByRole("button", { name: "Document routes…" }))
    expect(onDocument).toHaveBeenCalledOnce()
  })

  it("are only told to others, and nothing is once all are routed", () => {
    const { rerender, container } = render(
      <UnroutedChip planId="p" cables={CABLES.slice(1)} />
    )
    expect(container.textContent).toBe("1 cable without a route")
    expect(screen.queryByRole("button", { name: /Document/ })).toBeNull()
    rerender(<UnroutedChip planId="p" cables={[cable(["r1"], ["r2"], true)]} />)
    expect(container.textContent).toBe("")
  })

  it("stay closed on this plan for the visit", () => {
    const first = render(<UnroutedChip planId="p" cables={CABLES} />)
    fireEvent.click(screen.getByRole("button", { name: "Close" }))
    expect(first.container.textContent).toBe("")
    first.unmount()
    const { container, rerender } = render(
      <UnroutedChip planId="p" cables={CABLES} />
    )
    expect(container.textContent).toBe("")
    rerender(<UnroutedChip planId="q" cables={CABLES} />)
    expect(container.textContent).toBe("2 cables without a route")
  })
})
