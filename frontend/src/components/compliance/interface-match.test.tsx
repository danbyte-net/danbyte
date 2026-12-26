// @vitest-environment jsdom
import { useState } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { Expr, HasMatch, TreeGroup } from "@/lib/filter-expr"
import { fromTree, hasText, interfaceSentence, toTree } from "@/lib/filter-expr"
import { ExpressionBuilder } from "@/components/filter-expression"
import type { FieldSpec } from "@/components/filter-expression"

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: () => Promise.resolve({ results: [] }),
}))
afterEach(cleanup)

const part = (key: string, label: string, kind: string, choices = [""]) => ({
  key,
  label,
  kind,
  ref: null,
  choices: choices.filter(Boolean).map((v) => ({ value: v, label: v })),
})
const INTERFACE = {
  key: "interface",
  label: "Interface",
  kind: "has",
  many: true,
  ops: ["has", "has_none"],
  op_labels: { has: "has one", has_none: "has none" },
  parts: [
    part("names", "Name", "names"),
    part("link", "Link", "choice", ["up", "down"]),
    part("cable", "Cable", "bool"),
    part("vlans", "VLAN", "vlans"),
    part("vlan_as", "Tagging", "choice", ["untagged", "tagged"]),
  ],
} as FieldSpec

const has = (match: HasMatch, negated = false): Expr => ({
  kind: "has",
  field: "interface",
  negated,
  match,
})

function show(start: Expr) {
  const seen = vi.fn()
  function Form() {
    const [tree, setTree] = useState<TreeGroup>(() => toTree(start)!)
    return (
      <QueryClientProvider client={new QueryClient()}>
        <ExpressionBuilder
          fields={[INTERFACE]}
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
  render(<Form />)
  return seen
}

it("keeps every way to ask through the builder", () => {
  for (const [e, op] of [
    [has({ names: ["Gi1"] }), "has"],
    [has({ link: "up", at_least: 2 }), "has_least"],
    [has({ link: "up", at_least: 2 }, true), "has_fewer"],
    [has({ link: "down" }, true), "has_none"],
    [has({ names: ["Gi1"], must: { cable: true } }), "every"],
  ] as [Expr, string][]) {
    const tree = toTree(e)!
    expect((tree.items[0] as { cmp: string }).cmp).toBe(op)
    expect(fromTree(tree)).toEqual(e)
  }
})

it("reads a condition out", () => {
  const says = (match: HasMatch, negated = false) =>
    interfaceSentence({ match, negated }, { v: { name: "Users" } })
  expect(says({ names: ["Gi1/0/1"], link: "up", vlans: [10] })).toBe(
    "Has an interface named Gi1/0/1 with link up, in VLAN 10"
  )
  expect(says({ link: "up", at_least: 2 })).toBe(
    "Has at least 2 interfaces with link up"
  )
  expect(says({ enabled: true, at_least: 3 }, true)).toBe(
    "Has fewer than 3 interfaces that are enabled"
  )
  expect(
    says({ names: ["Gi1/0/4*"], must: { cable: true, vlan_refs: ["v"] } })
  ).toBe("Every interface named Gi1/0/4* has a cable and is in Users")
  expect(says({ must: { cable: false } })).toBe("Every interface has no cable")
  expect(says({ addresses: ["10.0.10.0/24"], address_state: "up" })).toBe(
    "Has an interface with an address in 10.0.10.0/24 that is up in monitoring"
  )
  expect(
    hasText({ field: "interface", negated: true, match: { lag: true } })
  ).toBe("Has no interface in a LAG")
})

it("starts with name and link, and asks about a VLAN", () => {
  const seen = show(has({}))
  expect(screen.getByLabelText("Name")).toBeTruthy()
  // The first part has no x of its own.
  expect(screen.queryByLabelText("Remove Name")).toBeNull()
  expect(screen.getByLabelText("Remove Link")).toBeTruthy()
  fireEvent.change(screen.getByLabelText("Name"), {
    target: { value: "Gi1/0/1" },
  })
  expect(seen).toHaveBeenLastCalledWith(has({ names: ["Gi1/0/1"] }))
  expect(screen.getByText("Has an interface named Gi1/0/1.")).toBeTruthy()
})

it("drops the tagging with its VLAN", () => {
  const seen = show(has({ names: ["a"], vlans: [10], vlan_as: "tagged" }))
  expect(screen.getByLabelText("Tagging")).toBeTruthy()
  fireEvent.click(screen.getByLabelText("Remove VLAN"))
  expect(seen).toHaveBeenLastCalledWith(has({ names: ["a"] }))
})

it("shows which ones and what they must have", () => {
  show(has({ names: ["Gi1/0/4*"], must: { cable: true } }))
  expect(screen.getByText("Every interface with")).toBeTruthy()
  expect(screen.getByText("must have")).toBeTruthy()
  expect(
    screen.getByText("Every interface named Gi1/0/4* has a cable.")
  ).toBeTruthy()
})
