// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { ComplianceRule } from "@/lib/api"
import { RuleResult } from "@/components/columns/compliance-columns"

import { ruleSummary } from "./compliance-shared"
import { ConnectionResults } from "./connection-results"
import { suits } from "./rule-form"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), api }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
  useSearch: () => ({ tab: "results", state: "unknown" }),
  useNavigate: () => () => undefined,
}))

afterEach(() => {
  cleanup()
  api.mockReset()
})

const result = {
  id: "r",
  severity: "warning" as const,
  object_type: "device",
  violations: 0,
  open: 0,
}

describe("a connection rule's result", () => {
  it("never reads unknown as OK", () => {
    render(<RuleResult rule={{ ...result, unknown: 12 }} />)
    expect(screen.getByText("12 unknown")).toBeTruthy()
    expect(screen.queryByText("OK")).toBeNull()
  })

  it("keeps failed and unknown apart", () => {
    render(
      <RuleResult rule={{ ...result, violations: 3, open: 3, unknown: 1 }} />
    )
    expect(screen.getByText("3 devices")).toBeTruthy()
    expect(screen.getByText("1 unknown")).toBeTruthy()
  })
})

it("puts an uplink check in words", () => {
  expect(
    ruleSummary({
      check_type: "uplinks",
      field: "",
      pattern: "",
      tag: "",
      cf_key: "",
      min_count: 2,
      uplink_roles: ["a", "b"],
      refs: { a: { name: "Core" }, b: { name: "Distribution" } },
    })
  ).toBe("at least 2 uplinks to different Core or Distribution")
})

it("ties each connection check to its one type", () => {
  expect(suits("uplinks", ["device"])).toBe(true)
  expect(suits("uplinks", ["device", "virtualmachine"])).toBe(false)
  expect(suits("single_point", ["site"])).toBe(true)
})

it("lists one state, with the counts of all three", async () => {
  api.mockImplementation((url: string) =>
    Promise.resolve(
      url.includes("/run/")
        ? { run: { status: "running", finished_at: null, error: "" } }
        : {
            count: 1,
            counts: { failed: 4, unknown: 1, passed: 90 },
            checked_at: null,
            results: [
              {
                object_type: "device",
                object_id: "d",
                object_repr: "sw-1",
                site_id: null,
                site_name: "",
                state: "unknown",
                detail: "No network cables recorded",
                link: "/topology/map?device=d",
              },
            ],
          }
    )
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ConnectionResults
        rule={
          { id: "r", enabled: true, object_types: ["device"] } as ComplianceRule
        }
      />
    </QueryClientProvider>
  )
  expect(await screen.findByText("No network cables recorded")).toBeTruthy()
  expect(screen.getByText("90")).toBeTruthy()
  expect(await screen.findByText("Checking…")).toBeTruthy()
  expect(
    api.mock.calls.some(([u]) => String(u).includes("state=unknown"))
  ).toBe(true)
})
