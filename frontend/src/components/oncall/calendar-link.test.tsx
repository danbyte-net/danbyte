// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { TooltipProvider } from "@/components/ui/tooltip"
import { CalendarLinkButton, OnCallCalendarCard } from "./calendar-link"

const { calls, denied, copy, state } = vi.hoisted(() => ({
  calls: [] as string[],
  denied: new Set<string>(),
  copy: vi.fn(),
  state: { made: null as string | null, n: 0 },
}))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@/lib/clipboard", () => ({ copyWithToast: copy }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { username: "alice", datetime: null },
    canDo: (type: string) => !denied.has(type),
  }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET"
    if (method !== "GET") calls.push(`${method} ${path}`)
    if (method === "POST") {
      state.made = "2026-12-27T10:00:00Z"
      state.n += 1
      return Promise.resolve({
        made_at: state.made,
        path: `/api/oncall/calendar.ics?key=k${state.n}`,
      })
    }
    if (method === "DELETE") state.made = null
    return Promise.resolve({ made_at: state.made })
  },
}))

const show = (ui: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>{ui}</TooltipProvider>
    </QueryClientProvider>
  )
const press = async (name: string) =>
  fireEvent.click(await screen.findByRole("button", { name }))
const link = () =>
  screen.queryByLabelText<HTMLInputElement>("Calendar link")?.value

beforeEach(() => {
  calls.length = 0
  denied.clear()
  Object.assign(state, { made: null, n: 0 })
})
afterEach(cleanup)

it("makes a link, copies it, and asks before it ends one", async () => {
  show(<OnCallCalendarCard />)
  await screen.findByText("You have no link yet.")
  await press("Make link")
  const first = `${window.location.origin}/api/oncall/calendar.ics?key=k1`
  await waitFor(() => expect(link()).toBe(first))
  await press("Copy")
  expect(copy).toHaveBeenCalledWith(first, "Link copied")
  const file = screen.getByRole("link", { name: "Download" })
  expect(file.getAttribute("href")).toBe(first)
  expect(file.getAttribute("download")).toBe("on-call.ics")

  await press("Make a new link")
  await screen.findByText(/stops working/)
  expect(calls).toEqual(["POST /api/oncall/calendar-link/"])
  await press("Make a new link")
  await waitFor(() => expect(link()).toContain("key=k2"))

  await press("Remove")
  await screen.findByText("Remove the link?")
  await press("Remove")
  await screen.findByText("You have no link yet.")
  expect(link()).toBeUndefined()
  expect(calls).toHaveLength(3)
})

it("shows a link only once", async () => {
  state.made = "2026-12-01T10:00:00Z"
  show(<OnCallCalendarCard />)
  await screen.findByText(/You made a link on/)
  expect(link()).toBeUndefined()
  screen.getByRole("button", { name: "Remove" })
})

it("makes the link of the team on its page", async () => {
  show(<CalendarLinkButton team={{ id: "t1", name: "Network" }} />)
  await press("Calendar link")
  await screen.findByText(/who is on call for Network/)
  await press("Make link")
  await waitFor(() =>
    expect(calls).toEqual(["POST /api/oncall/teams/t1/calendar-link/"])
  )
})

it("is not in the preferences of who may not see on-call", () => {
  denied.add("oncallteam")
  expect(show(<OnCallCalendarCard />).container.textContent).toBe("")
})
