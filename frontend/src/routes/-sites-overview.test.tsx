// @vitest-environment jsdom
import type { ReactNode } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest"

import type { SiteOverview, SiteOverviewRow } from "@/lib/api"
import { Route } from "./sites.index"

// The Sites page's List | Overview switch, and the Overview: the risk pill and
// its reasons, numbers that link to their list, and "-" for what the reader
// may not view (docs/features/site-overview.md).

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: {},
    canDo: () => true,
    can: () => true,
    humanIds: false,
  }),
  objCan: (_o: unknown, _a: string, fallback: boolean) => fallback,
}))
vi.mock("@/components/list-page-shell", () => ({
  ListPageShell: ({
    rail,
    actions,
    children,
  }: {
    rail?: ReactNode
    actions?: ReactNode
    children: ReactNode
  }) => (
    <div>
      {rail}
      {actions}
      {children}
    </div>
  ),
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  ;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub
}
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false

const AARHUS: SiteOverviewRow = {
  id: "s1",
  name: "Aarhus",
  region: { id: "r1", name: "Jutland" },
  risk: {
    level: "high",
    reasons: [
      { code: "fix_first", level: "high", count: 2, linked: true },
      { code: "ending", level: "medium", count: 3, linked: false },
    ],
  },
  cves: 9,
  fix_first: 2,
  devices: 41,
  devices_planned: 3,
  racks: 5,
  racks_planned: 0,
  capacity: { used: 50, total: 200, pct: 25 },
  arriving: {
    devices: 3,
    parts: 1,
    late_devices: 1,
    late_parts: 0,
    first_expected_on: null,
  },
  stock: 7,
  stock_planned: 0,
  alerts: 6,
  ending: 3,
  tasks: 8,
  coverage: { known: 30, total: 41 },
  linked: ["cves", "fix_first", "devices", "racks", "stock"],
}
const BODY: SiteOverview = {
  count: 2,
  results: [
    AARHUS,
    {
      ...AARHUS,
      id: "s2",
      name: "Billund",
      region: null,
      risk: { level: "low", reasons: [] },
      cves: null,
      fix_first: null,
      devices: 0,
      devices_planned: 0,
      racks: null,
      capacity: null,
      arriving: {
        devices: 0,
        parts: 0,
        late_devices: 0,
        late_parts: 0,
        first_expected_on: null,
      },
      stock: null,
      alerts: null,
      ending: 0,
      tasks: null,
      coverage: { known: 0, total: 0 },
      linked: [],
    },
  ],
  vulnerabilities_enabled: true,
  planned_devices_marked: true,
  installed_rack_statuses: ["active"],
  min_version_coverage_pct: 50,
}
let body = BODY

beforeAll(async () => {
  const lazy = Route.options.component as { preload?: () => Promise<void> }
  await lazy.preload?.()
})
beforeEach(() => {
  body = BODY
  localStorage.clear()
  apiMock.mockImplementation((path: string) =>
    Promise.resolve(
      path === "/api/sites/overview/"
        ? body
        : { count: 0, results: [], next: null, previous: null }
    )
  )
})
afterEach(() => {
  cleanup()
  apiMock.mockReset()
})

function renderAt(url: string) {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/sites/",
        component: Route.options.component,
      }),
      ...[
        "/sites/$id",
        "/devices",
        "/racks",
        "/inventory",
        "/vulnerabilities",
        "/statuses",
      ].map((path) =>
        createRoute({
          getParentRoute: () => root,
          path,
          component: () => null,
        })
      ),
    ]),
    history: createMemoryHistory({ initialEntries: [url] }),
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

const rowOf = async (name: string) =>
  (await screen.findByText(name)).closest("tr")!
const href = (el: HTMLElement) =>
  decodeURIComponent(el.closest("a")!.getAttribute("href")!)

describe("the Sites page", () => {
  it("switches to the overview and keeps it in the URL", async () => {
    const router = renderAt("/sites")
    fireEvent.click(await screen.findByRole("button", { name: "Overview" }))
    await screen.findByText("Aarhus")
    expect(router.state.location.search).toMatchObject({ view: "overview" })
    fireEvent.click(screen.getByRole("button", { name: "List" }))
    await waitFor(() =>
      expect(router.state.location.search).not.toHaveProperty("view")
    )
  })

  it("links a number to its list, and only where the list agrees", async () => {
    renderAt("/sites?view=overview")
    const row = within(await rowOf("Aarhus"))
    expect(href(row.getByText("41"))).toBe(
      "/devices?site=s1&expected_on=__none__"
    )
    expect(href(row.getByText("9"))).toBe("/vulnerabilities?site=s1")
    expect(href(row.getByText("2 fix first"))).toBe(
      "/vulnerabilities?site=s1&priority=fix_first"
    )
    expect(href(row.getByText("3 devices"))).toBe(
      "/devices?site=s1&expected_on=due,late"
    )
    expect(href(row.getByText("1 late"))).toBe(
      "/devices?site=s1&expected_on=late"
    )
    expect(row.getByText("6").closest("a")).toBeNull()
  })

  it("shows - for what the reader may not view, 0 for none", async () => {
    renderAt("/sites?view=overview")
    const cells = within(await rowOf("Billund"))
      .getAllByRole("cell")
      .map((c) => c.textContent)
    expect(cells).toEqual([
      "Billund",
      "-",
      "Low",
      "-",
      "0",
      "-",
      "-",
      "0",
      "-",
      "-",
      "-",
      "0",
      "-",
      "-",
    ])
  })

  it("filters on a prefix role, with no column for it", async () => {
    const role = { id: "it", name: "IT", color: "#2563eb", size: "/19" }
    const address_space = {
      first: "10.20.0.0/18",
      blocks: 1,
      family: 4 as const,
      used_pct: 50,
      roles: [role],
      unlabelled: true,
    }
    body = {
      ...BODY,
      results: [{ ...AARHUS, address_space }, BODY.results[1]],
    }
    renderAt("/sites?view=overview&prefix_role=it")
    await rowOf("Aarhus")
    expect(screen.queryByText("Billund")).toBeNull()
    expect(screen.getByText("Prefix role")).toBeTruthy()
    expect(screen.queryByRole("columnheader", { name: /role/i })).toBeNull()
  })

  it("lists a risk's reasons, each with its list", async () => {
    renderAt("/sites?view=overview")
    await screen.findByText("Aarhus")
    fireEvent.click(screen.getByRole("button", { name: "Risk High: reasons" }))
    expect(href(await screen.findByText("2 Fix first CVEs"))).toBe(
      "/vulnerabilities?site=s1&priority=fix_first"
    )
    expect(screen.getByText("3 ending within 90 days").closest("a")).toBeNull()
  })

  it("filters by risk from the URL", async () => {
    renderAt("/sites?view=overview&risk=low")
    await screen.findByText("Billund")
    expect(screen.queryByText("Aarhus")).toBeNull()
  })

  it("says when no device status is marked planned", async () => {
    body = { ...BODY, planned_devices_marked: false }
    renderAt("/sites?view=overview")
    await screen.findByText(/No device status is marked planned/)
    fireEvent.click(screen.getByRole("button", { name: "Mark a status…" }))
    await screen.findByRole("dialog", { name: "Mark a status planned" })
  })
})
