// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { useState } from "react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { PlannedRow, PlanningOverdueTask } from "@/lib/api"
import {
  DetailShell,
  DetailTab,
  withPlanningTab,
} from "@/components/detail-shell"
import { ObjectOverdueWarning } from "./object-tasks"
import { ObjectPlanningPanel } from "./object-planning"

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  ;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub
}

const { apiMock, canView } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  canView: { value: true },
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { perms: [], permissions: {}, is_superuser: false, datetime: null },
    canDo: (type: string) =>
      [
        "task",
        "plannedchange",
        "delivery",
        "maintenanceevent",
        "tasklink",
      ].includes(type)
        ? canView.value
        : true,
    humanIds: false,
  }),
  objCan: () => true,
}))

const DEVICE = "11111111-2222-3333-4444-555555555555"

const row = (over: Partial<PlannedRow>): PlannedRow => ({
  kind: "task",
  id: "t1",
  date: "2026-01-02",
  late: false,
  title: "Swap PSU",
  state: { name: "In progress", color: "#f59e0b" },
  site: null,
  person: null,
  task: {
    board: "b1",
    board_name: "Ops",
    priority: "high",
    due_date: "2026-01-02",
    assignees: ["alice"],
  },
  ...over,
})

const change = (over: Partial<PlannedRow> = {}): PlannedRow =>
  row({
    kind: "change",
    id: "c1",
    title: "Swap PSU",
    state: { name: "Planned", color: "" },
    late: true,
    task: undefined,
    change: {
      kind: "update",
      object_type: "api.device",
      object_id: DEVICE,
      object_name: "sw1",
      display: [
        { field: "description", label: "Description", from: "a", to: "b" },
      ],
      task: null,
      task_title: "",
      board: null,
      note: "",
    },
    ...over,
  })

const overdue = (over: Partial<PlanningOverdueTask>): PlanningOverdueTask => ({
  id: "t1",
  board: "b1",
  board_name: "Ops",
  title: "Swap PSU",
  status_name: "In progress",
  status_color: "#f59e0b",
  priority: "high",
  due_date: "2026-01-02",
  due_time: "09:30:00",
  ...over,
})

let answers: Array<[RegExp, unknown]> = []
beforeEach(() => {
  canView.value = true
  answers = [
    [
      /^\/api\/prefs\/columns\//,
      { source: "none", is_forced: false, data: null },
    ],
  ]
  apiMock.mockReset()
  apiMock.mockImplementation((path: string, init?: RequestInit) => {
    if (init?.method === "POST") return Promise.resolve(undefined)
    const hit = answers.find(([re]) => re.test(path))
    return hit ? Promise.resolve(hit[1]) : new Promise(() => undefined)
  })
})
afterEach(cleanup)

function mount(node: ReactNode, at = "/") {
  const root = createRootRoute({ component: () => <Outlet /> })
  const page = createRoute({
    getParentRoute: () => root,
    path: "/",
    component: () => <>{node}</>,
  })
  const device = createRoute({
    getParentRoute: () => root,
    path: "/devices/$id",
    component: () => <>{node}</>,
  })
  const router = createRouter({
    routeTree: root.addChildren([page, device]),
    history: createMemoryHistory({ initialEntries: [at] }),
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
  return router
}

const planned = (rows: PlannedRow[]) => ({
  count: rows.length,
  late: rows.filter((r) => r.late).length,
  kinds: { change: 0, delivery: 0, maintenance: 0, task: 0 },
  page: 1,
  page_size: 50,
  results: rows,
})

describe("withPlanningTab", () => {
  it("goes before Journal and Change log", () => {
    const tabs = withPlanningTab(
      [
        { value: "overview", label: "Overview" },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ],
      2
    )
    expect(tabs.map((t) => t.value)).toEqual([
      "overview",
      "planning",
      "journal",
      "history",
    ])
    expect(tabs[1].count).toBe(2)
  })

  it("goes last on a page without Journal, and never twice", () => {
    const once = withPlanningTab([{ value: "overview", label: "Overview" }], 0)
    expect(once.map((t) => t.value)).toEqual(["overview", "planning"])
    expect(withPlanningTab(once, 0)).toHaveLength(2)
  })
})

describe("ObjectPlanningPanel", () => {
  it("lists the object's planned things, late first, statuses as pills", async () => {
    answers.push([
      /^\/api\/planning\/planned\/\?object_type=api.device&object_id=/,
      planned([change(), row({})]),
    ])
    mount(<ObjectPlanningPanel objectType="api.device" objectId={DEVICE} />)
    const links = await screen.findAllByRole("link", { name: "Swap PSU" })
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      `/devices/${DEVICE}?tab=planning`,
      "/planning/b1/tasks/t1",
    ])
    const pill = screen.getByText("In progress")
    expect(pill.closest("[data-slot=badge]")).not.toBeNull()
    expect(screen.getByText("Late")).toBeTruthy()
    expect(screen.getByText(/Description: a → b/)).toBeTruthy()
  })

  it("applies and cancels a change in place", async () => {
    answers.push([/^\/api\/planning\/planned\//, planned([change()])])
    mount(<ObjectPlanningPanel objectType="api.device" objectId={DEVICE} />)
    fireEvent.click(await screen.findByRole("button", { name: "Apply" }))
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/api/planning/planned-changes/c1/apply/",
        expect.objectContaining({ method: "POST" })
      )
    )
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/api/planning/planned-changes/c1/cancel/",
        expect.objectContaining({ method: "POST" })
      )
    )
  })

  it("asks a site for everything at the site", async () => {
    answers.push([/^\/api\/planning\/planned\//, planned([])])
    mount(<ObjectPlanningPanel objectType="api.site" objectId={DEVICE} />)
    expect(await screen.findByText("Nothing planned.")).toBeTruthy()
    const paths = apiMock.mock.calls.map(([p]) => p)
    expect(paths.some((p) => p.includes(`site=${DEVICE}`))).toBe(true)
  })
})

describe("ObjectOverdueWarning", () => {
  it("renders nothing when the server reports nothing overdue for me", async () => {
    answers.push([/^\/api\/planning\/tasks\/overdue\//, []])
    mount(<ObjectOverdueWarning objectType="api.device" objectId={DEVICE} />)
    await waitFor(() =>
      expect(
        apiMock.mock.calls.some(([p]) =>
          p.startsWith("/api/planning/tasks/overdue/")
        )
      ).toBe(true)
    )
    expect(screen.queryByText("Overdue")).toBeNull()
  })

  it("shows the overdue task and dismisses it server-side", async () => {
    answers.push([/^\/api\/planning\/tasks\/overdue\//, [overdue({})]])
    mount(<ObjectOverdueWarning objectType="api.device" objectId={DEVICE} />)
    expect(await screen.findByText("Overdue")).toBeTruthy()
    expect(screen.getByRole("link", { name: "Swap PSU" })).toBeTruthy()
    expect(screen.getByText(/09:30/)).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Dismiss Swap PSU" }))
    await waitFor(() => expect(screen.queryByText("Overdue")).toBeNull())
    expect(apiMock).toHaveBeenCalledWith(
      "/api/planning/tasks/t1/dismiss-overdue/",
      expect.objectContaining({ method: "POST" })
    )
  })
})

function Page() {
  const [tab, setTab] = useState("overview")
  return (
    <DetailShell
      backTo="/"
      backLabel="Devices"
      title="sw1"
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">overview body</DetailTab>
    </DetailShell>
  )
}

describe("DetailShell on an object page", () => {
  it("adds a counted Planning tab before Journal and opens it", async () => {
    answers.push([/^\/api\/planning\/planned\//, planned([row({})])])
    answers.push([/^\/api\/planning\/tasks\/overdue\//, []])
    const router = mount(<Page />, `/devices/${DEVICE}`)
    const strip = (await screen.findByText("Journal")).closest("nav")!
    await waitFor(() =>
      expect(strip.textContent).toBe("OverviewPlanning1JournalChange log")
    )
    fireEvent.click(screen.getByRole("button", { name: /^Planning/ }))
    expect(await screen.findByRole("link", { name: "Swap PSU" })).toBeTruthy()
    expect((router.state.location.search as Record<string, unknown>).tab).toBe(
      "planning"
    )
  })

  it("has no Planning tab without any planning rights", async () => {
    canView.value = false
    mount(<Page />, `/devices/${DEVICE}`)
    const strip = (await screen.findByText("Journal")).closest("nav")!
    expect(strip.textContent).toBe("OverviewJournalChange log")
    expect(
      apiMock.mock.calls.some(([p]) => p.startsWith("/api/planning/planned/"))
    ).toBe(false)
  })

  it("has no Planning tab off an object page", async () => {
    mount(<Page />)
    const strip = (await screen.findByText("Journal")).closest("nav")!
    expect(strip.textContent).toBe("OverviewJournalChange log")
  })
})
