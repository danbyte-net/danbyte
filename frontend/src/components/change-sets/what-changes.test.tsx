// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { ChangeSetChange } from "@/lib/api"
import { plannedState } from "@/components/change-sets/approvals"
import { WhatChanges, groupText } from "@/components/change-sets/what-changes"

const nav = vi.fn()
vi.mock("@tanstack/react-router", () => ({
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
  useNavigate: () => nav,
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me: {} }) }))
afterEach(cleanup)

const change = (n: number, over: Partial<ChangeSetChange> = {}) =>
  ({
    id: `${n}`,
    kind: "create",
    object_type: "api.cable",
    type_label: "Cable",
    type_many: "cables",
    object_id: `${n}`,
    name: `cable ${n}`,
    display: [],
    facts: [],
    between: ["sw-01", "sw-06"],
    site: "Utrecht",
    also: [],
    kept: null,
    ...over,
  }) as unknown as ChangeSetChange

it("folds many of one type at one site into a line that opens", () => {
  const cables = Array.from({ length: 40 }, (_, n) => change(n))
  render(<WhatChanges set="s" changes={cables} hidden={0} looking={false} />)
  expect(screen.queryByText("cable 3")).toBeNull()
  fireEvent.click(
    screen.getByText("40 cables at Utrecht, between sw-01 and sw-06")
  )
  expect(screen.getByText("cable 3")).toBeTruthy()
})

it("names the first and last of more devices", () => {
  const some = [change(1), change(2, { between: ["sw-2", "sw-10"] })]
  expect(groupText({ key: "", changes: some })).toBe(
    "2 cables at Utrecht, between 4 devices: sw-01 to sw-10"
  )
})

it("shows an edit's values before and after, and what stays hidden", () => {
  const edit = change(1, {
    kind: "update",
    object_type: "api.device",
    name: "sw-01",
    display: [
      { field: "status_id", label: "Status", from: "Active", to: "Offline" },
    ] as ChangeSetChange["display"],
  })
  render(<WhatChanges set="s" changes={[edit]} hidden={2} looking={false} />)
  expect(screen.getByText("Active").className).toContain("line-through")
  expect(screen.getByText("Offline").className).toContain("emerald")
  expect(screen.getByText("And 2 more you can’t see")).toBeTruthy()
})

it("opens the first thing that will be there", () => {
  const look = vi.fn()
  const site = change(7, { object_type: "api.site", name: "Utrecht" })
  render(
    <WhatChanges
      set="s"
      changes={[site]}
      hidden={0}
      looking={false}
      onLook={look}
    />
  )
  fireEvent.click(screen.getByText("See it in Danbyte"))
  expect(look).toHaveBeenCalledWith(true)
  expect(nav).toHaveBeenCalledWith({
    to: "/sites/$id",
    params: { id: "7" },
  })
})

it("says how the planned time relates to now", () => {
  const at = (h: number) => new Date(2026, 11, 23, 12 + h).toISOString()
  const now = new Date(2026, 11, 23, 12).getTime()
  const label = (a: number, b: number) => plannedState(at(a), at(b), now).label
  expect(label(23, 24)).toBe("Starts in 23 h")
  expect(label(72, 73)).toBe("Starts in 3 days")
  expect(label(-1, 1)).toBe("Now")
  expect(label(-3, -2)).toBe("Was earlier today")
  expect(label(-20, -19)).toBe("Was yesterday")
})
