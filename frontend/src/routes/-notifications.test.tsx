// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeAll, beforeEach, expect, test, vi } from "vitest"

import { NotificationBell } from "@/components/notification-bell"
import { TooltipProvider } from "@/components/ui/tooltip"
import { Route } from "./notifications"

const { api, me } = vi.hoisted(() => ({
  api: vi.fn(),
  me: { canManage: false, canDo: () => false },
}))
vi.mock("@/lib/api", async (real) => ({ ...(await real<object>()), api }))
vi.mock("@/lib/use-me", () => ({ useMe: () => me }))
vi.mock("@/components/cells/time-ago", () => ({ TimeCell: () => <i>now</i> }))
vi.mock("@/lib/change-set-waiting", () => ({
  useWaitingSets: () => ({ count: 0 }),
}))

const row = (id: string, more: object = {}) => ({
  id,
  kind: "x",
  title: id,
  body: "",
  url: `/planning?task=${id}`,
  actor_name: "",
  read_at: null as string | null,
  created_at: "2026-12-24T10:00:00Z",
  tenant: null as object | null,
  ...more,
})
let kept: ReturnType<typeof row>[]
let failing: boolean

// The page is a chunk of its own: loading it is no part of a test's time.
beforeAll(async () => {
  await (
    Route.options.component as { preload?: () => Promise<unknown> }
  ).preload?.()
}, 60_000)

beforeEach(() => {
  window.scrollTo = () => undefined
  me.canManage = false
  failing = false
  kept = [
    row("first"),
    row("second", { url: "" }),
    row("third", { url: "" }),
    row("lab", { tenant: { id: "t2", name: "Lab", reachable: true } }),
    row("old", { read_at: "2026-12-01T10:00:00Z" }),
  ]
  api.mockReset()
  api.mockImplementation((url: string, init?: { body?: string }) => {
    if (failing) return Promise.reject(new Error("No answer"))
    if (url.includes("/monitoring/"))
      return Promise.resolve({ subscriptions: [], available: [], results: [] })
    if (url.endsWith("/read/")) {
      const { ids, all } = JSON.parse(init?.body ?? "{}")
      kept = kept.map((n) =>
        all || ids?.includes(n.id) ? { ...n, read_at: "2026-12-25" } : n
      )
    }
    return Promise.resolve({
      unread: kept.filter((n) => !n.read_at).length,
      results: url.includes("limit=") ? kept : kept.slice(0, 1),
    })
  })
})
afterEach(cleanup)

function open(at: string) {
  const root = createRootRoute({
    component: () => (
      <TooltipProvider>
        <NotificationBell />
        <Outlet />
      </TooltipProvider>
    ),
  })
  const page = createRoute({
    getParentRoute: () => root,
    path: "/notifications",
    component: Route.options.component,
    validateSearch: Route.options.validateSearch as (s: object) => object,
  })
  const planning = createRoute({
    getParentRoute: () => root,
    path: "/planning",
    component: () => <p>Planning</p>,
  })
  const router = createRouter({
    routeTree: root.addChildren([page, planning]),
    history: createMemoryHistory({ initialEntries: [at] }),
  })
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
  return router
}

const active = () =>
  screen
    .getAllByRole("button")
    .filter((b) => b.getAttribute("aria-current") === "page")
    .map((b) => b.textContent)
const badge = () => screen.getByLabelText("Notifications").textContent

test("opens on the Inbox, with counts and all that is kept", async () => {
  open("/notifications")
  await screen.findByText("old", {}, { timeout: 5000 })
  expect(active()).toEqual(["Inbox", "All5"])
  expect(api).toHaveBeenCalledWith("/api/notifications/?limit=200")
  expect(screen.queryByText("All channels")).toBeNull()
  fireEvent.click(screen.getByText("Unread"))
  await waitFor(() => expect(screen.queryByText("old")).toBeNull())
  expect(active()).toEqual(["Inbox", "Unread4"])
})

test("older links land where they did", async () => {
  open("/notifications?tab=you")
  await screen.findByText("Subscribed")
  expect(active()).toEqual(["Subscriptions"])
  cleanup()
  open("/notifications?tab=admin")
  await screen.findByText("Subscribed")
  cleanup()
  me.canManage = true
  open("/notifications?tab=admin")
  await screen.findByText("No subscriptions yet.")
  expect(active()).toEqual(["All channels"])
})

test("a row opens its page, and going back finds the same list", async () => {
  const router = open("/notifications?show=unread")
  fireEvent.click(await screen.findByText("first"))
  await screen.findByText("Planning")
  expect(router.state.location.href).toBe("/planning?task=first")
  expect(badge()).toBe("3")
  router.history.back()
  await screen.findByText("second")
  expect(active()).toEqual(["Inbox", "Unread3"])
  expect(screen.queryByText("first")).toBeNull()
})

test("one without a page leaves the unread, the next has the focus", async () => {
  open("/notifications?show=unread")
  fireEvent.click(await screen.findByText("second"))
  await waitFor(() => expect(screen.queryByText("second")).toBeNull())
  expect(document.activeElement?.textContent).toContain("third")
})

test("one of another tenant asks first", async () => {
  open("/notifications")
  const lab = (await screen.findByText("lab")).closest("button")!
  lab.focus()
  fireEvent.click(lab)
  await screen.findByText("Switch to Lab?")
  expect(badge()).toBe("4")
  fireEvent.click(screen.getByText("Cancel"))
  await waitFor(() =>
    expect(document.activeElement?.textContent).toContain("lab")
  )
})

test("Mark all read counts in the bell before the server answers", async () => {
  open("/notifications?show=unread")
  await screen.findByText("first")
  await waitFor(() => expect(badge()).toBe("4"))
  api.mockImplementation(() => new Promise(() => undefined))
  fireEvent.click(screen.getByText("Mark all read"))
  await screen.findByText("Nothing unread.")
  expect(badge()).toBe("")
  expect(screen.getByText("Mark all read")).toHaveProperty("disabled", true)
})

test("a failed mark comes back as unread", async () => {
  open("/notifications")
  await screen.findByText("first")
  const answer = api.getMockImplementation()!
  let fail = () => {}
  api.mockImplementation((url: string) =>
    url.endsWith("/read/")
      ? new Promise((_, reject) => (fail = () => reject(new Error("no"))))
      : answer(url)
  )
  fireEvent.click(screen.getByText("Mark all read"))
  await waitFor(() => expect(badge()).toBe(""))
  fail()
  await waitFor(() => expect(badge()).toBe("4"))
})

test("nothing yet, and a list that can't be read", async () => {
  kept = []
  open("/notifications")
  await screen.findByText("No notifications yet.")
  cleanup()
  failing = true
  open("/notifications")
  await screen.findByText("Failed to load: No answer")
})
