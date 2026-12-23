// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import { useFitTable } from "@/lib/fit-table"

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function Box({ rows }: { rows: number }) {
  const ref = useFitTable(rows)
  return (
    <div ref={ref} data-testid="box">
      <div>
        <table>
          <thead>
            <tr />
          </thead>
        </table>
      </div>
    </div>
  )
}

/** A table that needs `other` beside its name column, in a frame of 1000. */
const needs = (other: number) => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1000)
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockImplementation(
    function (this: HTMLElement) {
      const box = this.closest<HTMLElement>("[data-testid=box]")
      const name = box?.style.getPropertyValue("--fit-name") ?? "0rem"
      return Math.max(1000, other + parseFloat(name) * 16)
    }
  )
}
const name = (el: HTMLElement) => el.style.getPropertyValue("--fit-name")

it("gives the names as much as fits, and more again when it can", () => {
  needs(600)
  const { getByTestId, rerender } = render(<Box rows={1} />)
  const box = getByTestId("box")
  expect(name(box)).toBe("18rem")
  needs(830)
  rerender(<Box rows={2} />)
  expect(name(box)).toBe("9rem")
  expect(box.hasAttribute("data-tight")).toBe(false)
  needs(900)
  rerender(<Box rows={3} />)
  expect([name(box), box.hasAttribute("data-tight")]).toEqual(["6rem", true])
  needs(2000)
  rerender(<Box rows={4} />)
  expect(name(box)).toBe("5rem")
  needs(100)
  rerender(<Box rows={5} />)
  expect([name(box), box.hasAttribute("data-tight")]).toEqual(["18rem", false])
})
