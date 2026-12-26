// @vitest-environment jsdom
import type { ReactNode } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { CompliancePackRule } from "@/lib/api"

import { RulePackStart, applyLabel, defaultPicks } from "./rule-pack"
import { exprSummary } from "./compliance-shared"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), api }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))

afterEach(() => {
  cleanup()
  api.mockReset()
})

const rule = (
  key: string,
  patch: Partial<CompliancePackRule> = {}
): CompliancePackRule => ({
  key,
  name: `Rule ${key}`,
  description: "",
  severity: "warning",
  object_types: ["device"],
  object_type_label: "Device",
  state: "new",
  rule_id: null,
  update: null,
  in_scope: 100,
  failing: 42,
  not_checked: null,
  error: null,
  ...patch,
})

const RULES = [
  rule("a"),
  rule("b", { not_checked: "End-of-life data is off", failing: 0 }),
  rule("c", { error: "No Active status", failing: null, in_scope: null }),
  rule("d", { state: "removed", failing: 7 }),
  rule("e", {
    state: "added",
    rule_id: "r1",
    update: { take: ["Name"], keep: ["Severity"] },
  }),
]

function show() {
  api.mockImplementation((_url: string, init?: { method?: string }) =>
    Promise.resolve(
      init?.method === "POST"
        ? { added: 2, updated: 1, kept: 1 }
        : { key: "data-quality", name: "Data quality", rules: RULES }
    )
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RulePackStart />
    </QueryClientProvider>
  )
}

const posted = () => {
  const call = api.mock.calls.find(
    ([, init]) => (init as { method?: string } | undefined)?.method === "POST"
  )
  return JSON.parse((call![1] as { body: string }).body) as unknown
}

describe("a rule pack", () => {
  it("ticks what is new, not what was deleted or cannot be added", () => {
    expect([...defaultPicks(RULES)]).toEqual(["a", "b"])
  })

  it("names what the button does", () => {
    expect(applyLabel(1, 0)).toBe("Add 1 rule")
    expect(applyLabel(14, 0)).toBe("Add 14 rules")
    expect(applyLabel(0, 2)).toBe("Update 2 rules")
    expect(applyLabel(1, 2)).toBe("Add 1, update 2")
  })

  it("shows what each rule would do", async () => {
    show()
    expect(await screen.findByText("42")).toBeTruthy()
    expect(screen.getByText("Not checked")).toBeTruthy()
    expect(screen.getByText("End-of-life data is off")).toBeTruthy()
    expect(screen.getByText("No Active status")).toBeTruthy()
    expect(screen.getByText("Changes Name · Keeps your Severity")).toBeTruthy()
  })

  it("sends the ticked rules and takes the updates", async () => {
    show()
    fireEvent.click(await screen.findByRole("checkbox", { name: "Rule b" }))
    fireEvent.click(screen.getByRole("button", { name: "Add 1, update 1" }))
    await waitFor(() => expect(posted()).toEqual({ add: ["a"], update: true }))
  })
})

it("reads a yes/no condition as words", () => {
  const cmp = (value: string) =>
    exprSummary({ kind: "cmp", field: "stack_member", cmp: "=", value })
  expect(cmp("true")).toBe("stack member")
  expect(cmp("false")).toBe("not stack member")
})
