// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, expect, test, vi } from "vitest"

import { TooltipProvider } from "@/components/ui/tooltip"
import { pagePath } from "@/lib/use-switch-tenant"
import { NotificationBell } from "./notification-bell"

const { nav, api } = vi.hoisted(() => ({ nav: vi.fn(), api: vi.fn() }))
vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => nav,
  Link: ({ to, ...rest }: { to: string }) => <a href={to} {...rest} />,
}))
vi.mock("@/lib/api", async (real) => ({ ...(await real<object>()), api }))
vi.mock("@/components/cells/time-ago", () => ({ TimeCell: () => <i>now</i> }))
vi.mock("@/lib/change-set-waiting", () => ({
  useWaitingSets: () => ({ count: 0 }),
}))

const row = (title: string, tenant: object | null) => ({
  id: title,
  kind: "x",
  title,
  body: "",
  url: `/devices/${title}`,
  actor_name: "",
  read_at: null,
  created_at: "2026-12-24T10:00:00Z",
  tenant,
})

afterEach(cleanup)

beforeEach(() => {
  nav.mockClear()
  api.mockReset()
  api.mockImplementation((url: string) =>
    Promise.resolve(
      String(url).includes("/switch/")
        ? { id: "t2", name: "Lab" }
        : {
            unread: 3,
            results: [
              row("here", null),
              row("there", { id: "t2", name: "Lab", reachable: true }),
              row("gone", { id: "t3", name: "", reachable: false }),
            ],
          }
    )
  )
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <NotificationBell />
      </TooltipProvider>
    </QueryClientProvider>
  )
  fireEvent.click(screen.getByLabelText("Notifications"))
})

const switched = () =>
  api.mock.calls.filter(([url]) => String(url).includes("/switch/"))

test("one of this tenant opens at once", async () => {
  fireEvent.click(await screen.findByText("here"))
  expect(nav).toHaveBeenCalledWith({ href: "/devices/here" })
  expect(screen.queryByRole("alertdialog")).toBeNull()
})

test("one of another tenant asks before it switches", async () => {
  const assign = vi.fn()
  vi.stubGlobal("location", { ...window.location, assign })
  fireEvent.click(await screen.findByText("there"))
  await screen.findByText("Switch to Lab?")
  expect(nav).not.toHaveBeenCalled()
  expect(switched()).toHaveLength(0)
  fireEvent.click(screen.getByText("Switch and open"))
  await waitFor(() => expect(assign).toHaveBeenCalledWith("/devices/there"))
  expect(switched()).toEqual([["/api/tenants/t2/switch/", { method: "POST" }]])
  vi.unstubAllGlobals()
})

test("one of a tenant you may not enter says so", async () => {
  fireEvent.click(await screen.findByText("gone"))
  await screen.findByText("You can't open this")
  expect(screen.getByText("Switch and open").closest("button")).toHaveProperty(
    "disabled",
    true
  )
})

test("See all opens the Inbox and closes the popup", async () => {
  await screen.findByText("here")
  // The popup asks for the short list only.
  expect(api.mock.calls.map(([url]) => url)).toEqual(["/api/notifications/"])
  const all = screen.getByText("See all")
  expect(all.getAttribute("href")).toBe("/notifications")
  all.addEventListener("click", (e) => e.preventDefault())
  fireEvent.click(all)
  await waitFor(() => expect(screen.queryByText("here")).toBeNull())
})

test("goes on only to a page of this app", () => {
  expect(pagePath("/ips/1?tab=x")).toBe("/ips/1?tab=x")
  for (const bad of ["//evil.test", "/\\evil.test", "https://evil.test", ""])
    expect(pagePath(bad)).toBe("/")
})
