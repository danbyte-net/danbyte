// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import { TooltipProvider } from "@/components/ui/tooltip"
import { ExpressionBuilder, fieldOptions } from "@/components/filter-expression"
import type { FieldSpec } from "@/components/filter-expression"
import { exprSummary } from "@/components/compliance/compliance-shared"
import { asksHosts, blankRule } from "@/lib/filter-expr"
import type { Expr } from "@/lib/filter-expr"

vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)
afterEach(cleanup)

const FIELD: FieldSpec = {
  key: "os_support",
  label: "OS support",
  kind: "choice",
  ops: ["in", "not_in"],
  choices: [{ value: "eol", label: "Ended" }],
  help: "Uses the dates on the platform.",
  types: ["device"],
}
const support = (...values: string[]): Expr => ({
  kind: "cmp",
  field: "os_support",
  cmp: "in",
  values,
})
const extended = (value: string, cmp: "=" | "!="): Expr => ({
  kind: "cmp",
  field: "extended_support",
  cmp,
  value,
})

it("reads in words", () => {
  expect(exprSummary(support("eol", "ending"))).toBe(
    "OS support is ended or ending soon"
  )
  expect(exprSummary(extended("true", "="))).toBe("extended support available")
  expect(exprSummary(extended("true", "!="))).toBe("no extended support")
  expect(exprSummary(extended("false", "="))).toBe("no extended support")
  // It may be unknown of a host, as what is installed.
  expect(asksHosts(support("eol"))).toBe(true)
})

it("explains itself beside the field", async () => {
  expect(fieldOptions([FIELD])[0].group).toBe("On the host")
  render(
    <TooltipProvider>
      <ExpressionBuilder
        fields={[FIELD]}
        value={{
          kind: "group",
          id: -1,
          op: "and",
          items: [
            { ...blankRule(), field: "os_support", cmp: "in", values: ["eol"] },
          ],
        }}
        onChange={() => undefined}
      />
    </TooltipProvider>
  )
  expect(screen.getByText("Ended")).toBeTruthy()
  fireEvent.focus(screen.getByLabelText("More information"))
  expect(
    (await screen.findAllByText("Uses the dates on the platform.")).length
  ).toBeGreaterThan(0)
})
