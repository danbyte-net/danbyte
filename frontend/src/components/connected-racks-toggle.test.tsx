// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react"
import { expect, it, vi } from "vitest"

import { ConnectedRacksToggle } from "@/components/connected-racks-toggle"
import { TooltipProvider } from "@/components/ui/tooltip"

const show = (p: Partial<Parameters<typeof ConnectedRacksToggle>[0]>) =>
  render(
    <TooltipProvider>
      <ConnectedRacksToggle
        on={false}
        none={null}
        more={0}
        capped={false}
        onMore={() => {}}
        {...p}
      />
    </TooltipProvider>
  )

it("is greyed out when there is nothing to show", () => {
  show({ none: "No cables to other racks" })
  const button = screen.getByRole("button", { name: "Connected racks" })
  expect((button as HTMLButtonElement).disabled).toBe(true)
})

it("offers more racks only while there are more", () => {
  const onMore = vi.fn()
  show({ on: true, more: 3, onMore })
  fireEvent.click(screen.getByRole("button", { name: "Show 3 more" }))
  expect(onMore).toHaveBeenCalledOnce()
})
