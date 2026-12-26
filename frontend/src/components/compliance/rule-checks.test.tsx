// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { RuleCheckRow, RuleChecks } from "@/lib/api"

import { RuleCheckTable, hasRuleNews } from "./rule-checks"

vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))

afterEach(cleanup)

const row = (n: number, patch: Partial<RuleCheckRow> = {}): RuleCheckRow => ({
  rule_id: "r",
  rule: "Two uplinks",
  severity: "warning",
  blocks: false,
  object_type: "device",
  object_id: `d${n}`,
  object: `sw-${n}`,
  live: true,
  detail: "1 uplink (d1), needs 2",
  ...patch,
})
const checks = (patch: Partial<RuleChecks> = {}): RuleChecks => ({
  failing: [],
  unsure: [],
  fixed: [],
  blocked: 0,
  hidden: 0,
  skipped: [],
  partial: false,
  ...patch,
})

it("has news only when something moves", () => {
  expect(hasRuleNews(null)).toBe(false)
  expect(hasRuleNews(checks())).toBe(false)
  expect(hasRuleNews(checks({ fixed: [row(1)] }))).toBe(true)
  expect(hasRuleNews(checks({ hidden: 2 }))).toBe(true)
})

it("tells a block, a warning and an unknown apart", () => {
  render(
    <RuleCheckTable
      checks={checks({
        failing: [row(1, { blocks: true }), row(2)],
        unsure: [row(3)],
        blocked: 1,
      })}
    />
  )
  expect(screen.getByText("Blocks")).toBeTruthy()
  expect(screen.getByText("Would fail")).toBeTruthy()
  expect(screen.getByText("Would be unknown")).toBeTruthy()
})

it("folds a long list and keeps what passes behind the button", () => {
  render(
    <RuleCheckTable
      checks={checks({
        failing: Array.from({ length: 7 }, (_, i) => row(i)),
        fixed: [row(9)],
      })}
    />
  )
  expect(screen.getAllByText("Would fail")).toHaveLength(5)
  expect(screen.getByText("1 would pass")).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "Show all 8" }))
  expect(screen.getAllByText("Would fail")).toHaveLength(7)
  expect(screen.getByText("Would pass")).toBeTruthy()
})
