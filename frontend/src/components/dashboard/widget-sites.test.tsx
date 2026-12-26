// @vitest-environment jsdom
import type { ReactNode } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRouter,
} from "@tanstack/react-router"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { RiskLevel, SiteOverview, SiteOverviewRow } from "@/lib/api"
import type { MiniMapProps } from "@/components/site-map/mini-map-view"
import { OsmMapWidget } from "./widget-osm-map"
import {
  SitesArrivingWidget,
  SitesAttentionWidget,
  SitesFullestWidget,
  SitesRiskWidget,
  arrivingRows,
} from "./widget-sites"

const { apiMock, denied, mapProps } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
  denied: new Set<string>(),
  mapProps: {} as { last?: unknown },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: {},
    isLoading: false,
    canDo: (type: string) => !denied.has(type),
  }),
  objCan: () => true,
}))
vi.mock("@/components/site-map/mini-map", () => ({
  MiniMap: (props: MiniMapProps) => {
    mapProps.last = props
    return <div data-testid="map" />
  },
}))

const row = (
  id: string,
  level: RiskLevel,
  patch: Partial<SiteOverviewRow> = {}
): SiteOverviewRow => ({
  id,
  name: `Site ${id}`,
  region: { id: `r-${id}`, name: "Nord" },
  risk: { level, reasons: [] },
  cves: 0,
  fix_first: 0,
  devices: 1,
  devices_planned: 0,
  racks: 1,
  racks_planned: 0,
  capacity: { used: 1, total: 10, pct: 10 },
  arriving: {
    devices: 0,
    parts: 0,
    late_devices: 0,
    late_parts: 0,
    first_expected_on: null,
  },
  stock: 0,
  stock_planned: 0,
  alerts: 0,
  ending: 0,
  tasks: 0,
  coverage: { known: 1, total: 1 },
  linked: ["fix_first", "capacity"],
  ...patch,
})
const due = (
  first: string | null,
  devices: number,
  late = 0
): Partial<SiteOverviewRow> => ({
  arriving: {
    devices,
    parts: 0,
    late_devices: late,
    late_parts: 0,
    first_expected_on: first,
  },
})

const ROWS = [
  row("a", "high", {
    risk: {
      level: "high",
      reasons: [
        { code: "fix_first", level: "high", count: 2, linked: true },
        { code: "critical_alerts", level: "high", count: 1, linked: false },
        { code: "ending", level: "medium", count: 3, linked: false },
      ],
    },
    ...due("2026-12-30", 2),
  }),
  row("b", "medium", {
    risk: {
      level: "medium",
      reasons: [{ code: "capacity", level: "medium", count: 96, linked: true }],
    },
    capacity: { used: 96, total: 100, pct: 96 },
    ...due("2026-12-01", 5, 3),
  }),
  row("c", "low", { capacity: null, ...due(null, 1) }),
  row("d", "low", { capacity: { used: 0, total: 0, pct: null }, linked: [] }),
]
const body = (results: SiteOverviewRow[]): SiteOverview => ({
  count: results.length,
  results,
  vulnerabilities_enabled: true,
  planned_devices_marked: true,
  installed_rack_statuses: [],
  min_version_coverage_pct: 50,
})
let answer = body(ROWS)

beforeEach(() => {
  answer = body(ROWS)
  denied.clear()
  mapProps.last = undefined
  apiMock.mockReset()
  apiMock.mockImplementation(async (path) =>
    path.startsWith("/api/sites/overview/") ? answer : new Promise(() => {})
  )
})
afterEach(cleanup)

function show(ui: ReactNode) {
  const root = createRootRoute({ component: () => <>{ui}</> })
  const router = createRouter({
    routeTree: root,
    history: createMemoryHistory({ initialEntries: ["/"] }),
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
}
const overviewCalls = () =>
  apiMock.mock.calls
    .map(([p]) => p)
    .filter((p) => p.startsWith("/api/sites/overview/"))
const href = (el: HTMLElement) =>
  decodeURIComponent(el.closest("a")!.getAttribute("href")!)
const bodyRows = () =>
  screen
    .getAllByRole("row")
    .slice(1)
    .map((r) => within(r).getAllByRole("cell")[0].textContent)

describe("the sites widgets", () => {
  it("share one request, the map by risk included", async () => {
    show(
      <>
        <SitesRiskWidget />
        <SitesAttentionWidget />
        <SitesArrivingWidget />
        <SitesFullestWidget />
        <OsmMapWidget config={{ risk: true }} />
      </>
    )
    await screen.findByText("2 Fix first CVEs")
    expect(overviewCalls()).toEqual(["/api/sites/overview/"])
  })

  it("follow a board's sites and regions, not the rest of its scope", async () => {
    show(
      <SitesRiskWidget scope="site=s1%2Cs2&role=x&region=r1&frame=7d&working_site=all" />
    )
    await screen.findByText("High")
    expect(overviewCalls()).toEqual([
      "/api/sites/overview/?site=s1,s2&region=r1",
    ])
  })

  it("count the sites per level, each opening the overview on it", async () => {
    show(<SitesRiskWidget />)
    const high = (await screen.findByText("High")).closest("a")!
    expect(high.textContent).toBe("1High")
    expect(href(high)).toBe("/sites?view=overview&risk=high")
    expect(screen.getByText("Low").closest("a")!.textContent).toBe("2Low")
    expect(screen.getByText("No data").closest("a")!.textContent).toBe(
      "0No data"
    )
  })

  it("open the overview on the same sites as a scoped board", async () => {
    show(<SitesRiskWidget scope="region=r1&frame=7d" />)
    expect(href(await screen.findByText("High"))).toBe(
      "/sites?view=overview&risk=high&region=r-a,r-b,r-c,r-d"
    )
    cleanup()
    show(<SitesRiskWidget scope="site=a&frame=7d" />)
    expect(href(await screen.findByText("High"))).toBe(
      "/sites?view=overview&risk=high&name=a,b,c,d"
    )
  })

  it("name the worst sites with their top reasons", async () => {
    show(<SitesAttentionWidget />)
    await screen.findByText("Site a")
    expect(bodyRows()).toEqual(["Site a", "Site b"])
    expect(href(screen.getByText("2 Fix first CVEs"))).toBe(
      "/vulnerabilities?site=a&priority=fix_first"
    )
    // A number whose list would show another is plain text.
    expect(screen.getByText("1 critical alert").closest("a")).toBeNull()
    expect(screen.getByText("+1")).toBeTruthy()
    expect(screen.queryByText("3 ending within 90 days")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Risk High: reasons" }))
    expect(await screen.findByText("3 ending within 90 days")).toBeTruthy()
  })

  it("list what is late first, then what is due soonest", async () => {
    expect(arrivingRows(ROWS).map((r) => r.id)).toEqual(["b", "a", "c"])
    show(<SitesArrivingWidget />)
    await screen.findByText("3 late")
    expect(bodyRows()).toEqual(["Site b", "Site a", "Site c"])
    expect(href(screen.getByText("3 late"))).toBe(
      "/devices?site=b&expected_on=late"
    )
  })

  it("put the fullest site first, linked to its capacity tab", async () => {
    show(<SitesFullestWidget />)
    await screen.findByText("Site b")
    // Hidden racks (c) and no racks (d) are not 0%.
    expect(bodyRows()).toEqual(["Site b", "Site a"])
    expect(href(screen.getByText("Site b"))).toBe("/sites/b?tab=capacity")
  })

  it("say when there is nothing, and when it is not theirs to see", async () => {
    answer = body([row("x", "low", { capacity: null })])
    show(
      <>
        <SitesAttentionWidget />
        <SitesArrivingWidget />
        <SitesFullestWidget />
      </>
    )
    await screen.findByText("No site at High or Medium.")
    expect(screen.getByText("Nothing on its way.")).toBeTruthy()
    expect(screen.getByText("No access")).toBeTruthy()
    cleanup()
    answer = body([])
    show(<SitesRiskWidget />)
    await screen.findByText("No sites.")
    cleanup()
    apiMock.mockClear()
    denied.add("site")
    show(<SitesRiskWidget />)
    await screen.findByText("No access")
    expect(overviewCalls()).toEqual([])
  })
})

describe("the map widget by risk", () => {
  it("is off unless chosen, and then reads no overview", async () => {
    const setConfig = vi.fn()
    show(<OsmMapWidget editing setConfig={setConfig} />)
    await screen.findByTestId("map")
    expect((mapProps.last as MiniMapProps).siteRisk).toBeUndefined()
    expect(overviewCalls()).toEqual([])
    fireEvent.click(screen.getByRole("checkbox", { name: "Color by risk" }))
    expect(setConfig).toHaveBeenCalledWith({ risk: true })
  })

  it("gives the map each site's level and names the colours", async () => {
    show(<OsmMapWidget config={{ risk: true }} scope="site=a" />)
    await screen.findByText("Medium")
    const props = mapProps.last as MiniMapProps
    expect(props.siteRisk?.get("a")).toBe("high")
    expect(props.frameRiskSites).toBe(true)
  })
})
