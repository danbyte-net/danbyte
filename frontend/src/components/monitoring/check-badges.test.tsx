// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { CheckStatus, MonitoredAddress } from "@/lib/api"
import { CheckBadges, shownChecks } from "@/components/monitoring/check-badges"

vi.mock("@tanstack/react-router", async (real) => ({
  ...(await real<object>()),
  Link: ({
    children,
    params: _p,
    to: _t,
    ...rest
  }: Record<string, unknown>) => <a {...rest}>{children as React.ReactNode}</a>,
}))
afterEach(cleanup)

const checks = (...states: CheckStatus[]) =>
  states.map((status, n) => ({
    id: `c${n}`,
    template: { id: `t${n}`, name: `Check ${n}` },
    kind: "icmp",
    status,
    last_latency_ms: null,
    last_checked: null,
    since: null,
    last_detail: {},
  })) as MonitoredAddress["checks"]
const names = (list: { id: string }[]) => list.map((c) => c.id).join()

it("keeps the order and shows all that fit", () => {
  const [shown, rest] = shownChecks(checks("up", "down", "up"))
  expect([names(shown), names(rest)]).toEqual(["c0,c1,c2", ""])
})

it("shows the failing ones of many, in the same order, and counts the rest", () => {
  let [shown, rest] = shownChecks(checks("up", "down", "up", "degraded", "up"))
  expect([names(shown), names(rest)]).toEqual(["c1,c3", "c0,c2,c4"])
  ;[shown, rest] = shownChecks(checks("up", "up", "up", "up"))
  expect([names(shown), names(rest)]).toEqual(["c0,c1,c2", "c3"])
  ;[shown, rest] = shownChecks(checks("down", "down", "down", "down"))
  expect([names(shown), names(rest)]).toEqual(["c0,c1,c2", "c3"])
})

it("colours what is wrong and says it in words too", () => {
  render(<CheckBadges checks={checks("up", "down")} />)
  const [good, bad] = [/Check 0/, /Check 1/].map((n) =>
    screen.getByText(n).closest("a")!
  )
  expect(good.style.backgroundColor).toBe("")
  expect(bad.style.backgroundColor).not.toBe("")
  expect(bad.textContent).toBe("Check 1, Down")
  cleanup()
  render(<CheckBadges checks={checks("down")} excluded />)
  expect(screen.getByText(/Check 0/).closest("a")!.style.backgroundColor).toBe(
    ""
  )
})
