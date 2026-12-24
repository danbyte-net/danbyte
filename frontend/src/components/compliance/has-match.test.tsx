// @vitest-environment jsdom
import { useState } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { Expr, HasMatch, TreeGroup } from "@/lib/filter-expr"
import { asksHosts, format, fromTree, hasText, toTree } from "@/lib/filter-expr"
import { ExpressionBuilder } from "@/components/filter-expression"
import type { FieldSpec } from "@/components/filter-expression"
import { versionHint } from "./has-match"

const apiMock = vi.hoisted(() =>
  vi.fn<(p: string, i?: RequestInit) => unknown>()
)
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: async (p: string, i?: RequestInit) => apiMock(p, i),
}))
afterEach(cleanup)

const PACKAGE: FieldSpec = {
  key: "package",
  label: "Package or program",
  kind: "has",
  ops: ["has", "has_none"],
  op_labels: { has: "is installed", has_none: "is not installed" },
  parts: [
    { key: "names", label: "Name", kind: "names", ref: null, choices: [] },
    {
      key: "version",
      label: "Version",
      kind: "version",
      ref: null,
      choices: [
        { value: "lte", label: "or older" },
        { value: "between", label: "between" },
      ],
    },
    {
      key: "publisher",
      label: "Publisher contains",
      kind: "text",
      ref: null,
      choices: [],
    },
  ],
}
const IGSS: Expr = {
  kind: "has",
  field: "package",
  negated: true,
  match: { names: ["IGSS"], version: { cmp: "lte", value: "11" } },
}

function Form({
  start,
  seen,
}: {
  start: Expr
  seen: (e: Expr | null) => void
}) {
  const [tree, setTree] = useState<TreeGroup>(() => toTree(start)!)
  return (
    <QueryClientProvider client={new QueryClient()}>
      <ExpressionBuilder
        fields={[PACKAGE]}
        value={tree}
        types={["device"]}
        onChange={(t) => {
          setTree(t)
          seen(fromTree(t))
        }}
      />
    </QueryClientProvider>
  )
}

it("keeps what a condition looks for through the builder", () => {
  expect(fromTree(toTree(IGSS)!)).toEqual(IGSS)
  expect(asksHosts({ kind: "group", op: "and", terms: [IGSS] })).toBe(true)
  expect(format(IGSS)).toBe("no package IGSS 11 or older")
})

it("puts an antivirus and a .NET in words", () => {
  const has = (field: string, match: HasMatch) => hasText({ field, match })
  expect(has("antivirus", {})).toBe("antivirus")
  expect(has("antivirus", { on: true })).toBe("antivirus on")
  expect(has("antivirus", { names: ["ESET"], signatures: 7 })).toBe(
    "antivirus ESET with signatures older than 7 days"
  )
  expect(
    has("dotnet", { kind: "runtime", version: { cmp: "lt", value: "8" } })
  ).toBe(".NET Runtime older than 8")
})

it("says how far a version reaches", () => {
  expect(versionHint({ cmp: "lte", value: "11" })).toBe(
    "Matches 11.4, not 12.0."
  )
  expect(versionHint({ cmp: "lt", value: "3.2" })).toBe(
    "Matches 3.1.4, not 3.2.0."
  )
  expect(versionHint({ cmp: "gt", value: "11" })).toBe(
    "Matches 12.0, not 11.4."
  )
  expect(versionHint({ cmp: "between", value: "12", to: "14" })).toBe(
    "Matches 14.4, not 15.0."
  )
  expect(versionHint({ cmp: "lte", value: "3.0.2-1" })).toBe("")
  expect(versionHint({ cmp: "lte" })).toBe("")
})

it("offers what is installed, with its hosts", async () => {
  apiMock.mockReturnValue({ results: [{ value: "TeamViewer", hosts: 14 }] })
  const seen = vi.fn()
  render(<Form start={{ ...IGSS, match: {} } as Expr} seen={seen} />)
  const name = screen.getByLabelText("Name")
  fireEvent.focus(name)
  fireEvent.change(name, { target: { value: "IGSS, team" } })
  fireEvent.click(await screen.findByText("14 hosts"))
  expect(seen).toHaveBeenLastCalledWith({
    ...IGSS,
    match: { names: ["IGSS", "TeamViewer"] },
  })
})

it("shows the hint of a saved version and one operator per answer", () => {
  render(<Form start={IGSS} seen={() => undefined} />)
  expect(screen.getByText("Matches 11.4, not 12.0.")).toBeTruthy()
  expect(screen.getByLabelText("Operator").textContent).toBe("is not installed")
})
