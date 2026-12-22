// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest"
import { act, cleanup, render, screen } from "@testing-library/react"

import { workIn } from "@/lib/change-set"
import { TooltipProvider } from "@/components/ui/tooltip"
import { OutsideSet } from "./outside-set"

const page = (
  <TooltipProvider>
    <OutsideSet what="Images">
      {(blocked) => <button disabled={blocked}>Add image</button>}
    </OutsideSet>
  </TooltipProvider>
)

afterEach(() => {
  cleanup()
  workIn(null)
})

describe("OutsideSet", () => {
  it("leaves the button alone while the tab works live", () => {
    render(page)
    const button = screen.getByRole<HTMLButtonElement>("button")
    expect(button.disabled).toBe(false)
  })

  it("turns it off when a change set is picked, and back on after", () => {
    render(page)
    act(() => workIn({ id: "s1", name: "Office" }))
    expect(screen.getByRole<HTMLButtonElement>("button").disabled).toBe(true)
    act(() => workIn(null))
    expect(screen.getByRole<HTMLButtonElement>("button").disabled).toBe(false)
  })
})
