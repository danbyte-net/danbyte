// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { openWorkText } from "@/lib/oncall"
import type { OnCallWork } from "@/lib/oncall"
import { TooltipProvider } from "@/components/ui/tooltip"
import { Route as Moved } from "@/routes/monitoring_.problems.$"
import { Route } from "@/routes/on-call.index"
import { OnCallBadge } from "./on-call-badge"

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as unknown as Record<string, unknown>).ResizeObserver ??=
  ResizeObserverStub

const { apiMock, denied } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  denied: new Set<string>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  useMe: () => ({
    me: { username: "alice", perms: [], permissions: {}, datetime: null },
    canDo: (type: string, action: string) => !denied.has(`${type}.${action}`),
    humanIds: false,
  }),
}))
vi.mock("@/components/oncall/on-call-schedule", () => ({
  OnCallScheduleView: () => <p>The schedule</p>,
}))

const NET = { id: "t1", name: "Network", color: "#2563eb" }
const SRV = { id: "t2", name: "Servers", color: "#16a34a" }
const list = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
})
const problem = (over = {}) => ({
  id: "p1",
  number: "P-12",
  object: { object_type: "device", id: "d1", name: "srv-mail-01", site: null },
  rule: null,
  team: NET,
  status: "new",
  affected: "everybody",
  text: "Mail doesn't open.",
  reports: 1,
  created_at: "2026-12-27T08:12:00Z",
  taken_by: null,
  taken_at: null,
  solved_at: null,
  solved_text: "",
  public_message: "",
  looked_at: null,
  can: { take: true },
  ...over,
})
const alert = (over = {}) => ({
  id: "a1",
  target_ip: { id: "i1", ip_address: "10.0.0.5" },
  watched_endpoint: null,
  where: "10.0.0.5",
  template: { id: "c1", name: "HTTPS", kind: "http" },
  kind: "http",
  severity: "critical",
  status: "firing",
  check_status: "down",
  opened_at: "2026-12-27T08:00:00Z",
  resolved_at: null,
  detail: {},
  acknowledged: false,
  acknowledged_by_name: null,
  ack_note: "",
  silenced: false,
  flapping: false,
  escalated: false,
  notify_state: "sent",
  notify_after: null,
  root_cause: null,
  teams: [NET],
  object: { object_type: "device", id: "d1", name: "srv-mail-01" },
  ...over,
})

let work: OnCallWork
let problems: unknown[]
let alerts: unknown[]
let sent: string[]

beforeEach(() => {
  denied.clear()
  sent = []
  problems = [problem()]
  alerts = [alert()]
  work = {
    sees: { problems: true, alerts: true },
    teams: [
      { ...NET, mine: true },
      { ...SRV, mine: false },
    ],
    problems: 1,
    alerts: 1,
  }
  apiMock.mockImplementation((path, init) => {
    if (init?.method === "POST") {
      sent.push(path)
      return Promise.resolve({})
    }
    if (path.startsWith("/api/oncall/work/alerts/"))
      return Promise.resolve(list(alerts))
    if (path.startsWith("/api/oncall/work/")) return Promise.resolve(work)
    if (path.startsWith("/api/problems/"))
      return Promise.resolve(list(problems))
    if (path === "/api/oncall/current/")
      return Promise.resolve({
        enabled: true,
        hide_when_empty: false,
        active: true,
        open_work: { problems: 2, alerts: 0 },
        teams: [{ ...NET, state: "on", contact: null, fallback: null }],
      })
    if (path.startsWith("/api/oncall/teams/"))
      return Promise.resolve(list([NET, SRV]))
    if (path === "/api/oncall/hand-overs/") return Promise.resolve([])
    return Promise.resolve(list([]))
  })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const asked = () => apiMock.mock.calls.map(([path]) => path)

function show(ui: ReactNode, at = "/") {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/",
        component: () => <TooltipProvider>{ui}</TooltipProvider>,
      }),
    ]),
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

const page = (at?: string) => {
  const Page = Route.options.component!
  return show(<Page />, at)
}

describe("the on-call page", () => {
  it("opens with the work of the reader's teams", async () => {
    page()
    const tab = await screen.findByRole(
      "button",
      { name: /Work/ },
      // The first page of the file takes a while on a busy machine.
      { timeout: 10_000 }
    )
    expect(tab.textContent).toContain("2")
    await screen.findByText("P-12")
    await screen.findByText("10.0.0.5")
    const listed = asked().find((p) => p.startsWith("/api/problems/?"))!
    expect(listed).toContain("team=t1")
    expect(listed).toContain("ordering=status%2Ccreated_at")
    expect(screen.getByRole("combobox").textContent).toContain("My teams")
  }, 15_000)

  it("takes a problem and acknowledges an alert in the row", async () => {
    page()
    fireEvent.click(await screen.findByRole("button", { name: "Take" }))
    fireEvent.click(await screen.findByRole("button", { name: "Acknowledge" }))
    await vi.waitFor(() =>
      expect(sent).toEqual([
        "/api/problems/p1/take/",
        "/api/monitoring/alerts/a1/ack/",
      ])
    )
  })

  it("has no Take for a reader, or once somebody has it", async () => {
    problems = [
      problem({ can: { take: false } }),
      problem({ id: "p2", number: "P-13", status: "taken" }),
    ]
    page()
    await screen.findByText("P-13")
    expect(screen.queryByRole("button", { name: "Take" })).toBeNull()
  })

  it("shows all teams when the address says so", async () => {
    page("/?team=all")
    await screen.findByText("P-12")
    expect(asked()).toContain("/api/oncall/work/?team=all")
    expect(asked().find((p) => p.startsWith("/api/problems/?"))).not.toContain(
      "team="
    )
  })

  it("shows the reader's teams after Only me on the schedule", async () => {
    page("/?tab=work&team=me")
    await screen.findByText("Open problems")
    expect(asked().some((p) => p.includes("team=me"))).toBe(false)
  })

  it("says so when nothing is open", async () => {
    work = { ...work, problems: 0, alerts: 0 }
    page()
    await screen.findByText("No open work.")
  })

  it("starts with the schedule for who sees no work", async () => {
    work = { ...work, sees: { problems: false, alerts: false } }
    page("/?tab=work")
    await screen.findByText("The schedule")
    expect(screen.queryByRole("button", { name: /Work/ })).toBeNull()
  })

  it("opens the schedule for a link to a day", async () => {
    page("/?day=2027-01-04")
    await screen.findByText("The schedule")
  })
})

describe("the badge", () => {
  it("leads to the open work of the reader's teams", async () => {
    show(<OnCallBadge />)
    fireEvent.click(await screen.findByRole("button", { name: /On-call/ }))
    const link = await screen.findByRole("link", { name: "2 open problems" })
    expect(link.getAttribute("href")).toBe("/on-call?tab=work")
  })

  it.each([
    [{ problems: 1, alerts: 3 }, "1 open problem, 3 open alerts"],
    [{ problems: 100, alerts: 0 }, "99+ open problems"],
    [{ problems: 0, alerts: 0 }, ""],
    [null, ""],
  ])("counts %o", (open, text) => {
    expect(openWorkText(open)).toBe(text)
  })
})

describe("the old address of Problems", () => {
  it.each([
    ["/monitoring/problems", "/problems"],
    ["/monitoring/problems/", "/problems"],
    ["/monitoring/problems/p1", "/problems/p1"],
    ["/monitoring/problems/rules/new", "/problems/rules/new"],
    ["/monitoring/problems/rules/r1/edit", "/problems/rules/r1/edit"],
  ])("%s leads to %s, with its query", (from, to) => {
    const search = { tab: "mine", report: "r1" }
    let thrown: unknown
    try {
      void Moved.options.beforeLoad!({
        location: { pathname: from, search, hash: "x" },
      } as never)
    } catch (e) {
      thrown = e
    }
    expect((thrown as { options: unknown }).options).toMatchObject({
      to,
      search,
      hash: "x",
    })
  })
})
