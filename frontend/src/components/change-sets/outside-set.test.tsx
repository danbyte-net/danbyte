// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest"
import { act, cleanup, render, screen } from "@testing-library/react"

import { setCollectable, workIn } from "@/lib/change-set"
import { TooltipProvider } from "@/components/ui/tooltip"
import { Button } from "@/components/ui/button"
import { OutsideGate, OutsideSet } from "./outside-set"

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

describe("OutsideGate and links to a form", () => {
  const shown = (
    <TooltipProvider>
      <OutsideGate type="monitoring.silence">
        <button>Add silence</button>
      </OutsideGate>
      <OutsideGate type="api.device">
        <button>Add device</button>
      </OutsideGate>
      <Button asChild>
        <FakeLink to="/silences/new">New silence</FakeLink>
      </Button>
      <Button asChild>
        <FakeLink to="/devices/new">New device</FakeLink>
      </Button>
    </TooltipProvider>
  )
  const off = (name: string) =>
    screen.getByText(name).closest("[inert]") !== null

  it("turns off only what the set can't take, and only while in one", () => {
    act(() => {
      workIn(null)
      setCollectable(["api.device"], { "monitoring.silence": "Not yet" })
    })
    render(shown)
    expect(off("Add silence")).toBe(false)
    act(() => workIn({ id: "s", name: "S" }))
    expect(
      ["Add silence", "Add device", "New silence", "New device"].map(off)
    ).toEqual([true, false, true, false])
    act(() => workIn(null))
    expect(off("New silence")).toBe(false)
  })
})

function FakeLink({ to, ...rest }: { to: string; children: string }) {
  return <a href={to} {...rest} />
}
