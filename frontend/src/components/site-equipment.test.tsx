// @vitest-environment jsdom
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

import { ApiError } from "@/lib/api"
import type { SiteEquipment, SiteEquipmentRow } from "@/lib/api"
import { SiteEquipmentTab } from "./site-equipment"

// The Equipment tab of a site: its groups, the dialogs that add, receive and
// install, and the notice while no status is marked planned
// (docs/models/site.md#the-equipment-tab).

const { apiMock, may } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  may: { status: true },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: {},
    canDo: (t: string) => (t === "status" ? may.status : true),
    can: () => true,
    humanIds: false,
  }),
  objCan: (_o: unknown, _a: string, fallback: boolean) => fallback,
}))

const status = (id: string, over: object = {}) => ({
  id,
  name: id,
  slug: id,
  color: "#888888",
  text_color: "#ffffff",
  available_to: ["device"],
  default_for: [],
  is_planned: false,
  usage_count: 2,
  ...over,
})
let STATUSES: ReturnType<typeof status>[]

const row = (over: Partial<SiteEquipmentRow>): SiteEquipmentRow => ({
  id: "d1",
  kind: "device",
  group: "arriving",
  name: "sw-1",
  type: { id: "t1", name: "X" },
  part_id: "",
  role: null,
  status: null,
  expected_on: null,
  arrival: null,
  order_ref: "",
  serial_number: "",
  asset_tag: "",
  rack: null,
  position: null,
  face: "",
  location: null,
  device: null,
  home: null,
  needs_position: true,
  u_height: 1,
  half_width: false,
  full_depth: true,
  can_change: true,
  ...over,
})

let body: SiteEquipment
let post: (path: string, sent: Record<string, unknown>) => unknown
const sent = (what: string) =>
  apiMock.mock.calls
    .filter(([p, i]) => p.endsWith(what) && i?.method)
    .map(([, i]) => JSON.parse(i!.body as string))

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Element.prototype.scrollIntoView = () => {}
  Element.prototype.hasPointerCapture = () => false
})
beforeEach(() => {
  may.status = true
  STATUSES = [
    status("ordered", { is_planned: true }),
    status("staged"),
    status("live", { default_for: ["device"] }),
  ]
  body = {
    arriving: {
      count: 2,
      late: 1,
      rows: [
        row({ expected_on: "2026-01-01", arrival: "late" }),
        row({ id: "d2", name: "sw-2" }),
      ],
    },
    ready: {
      count: 1,
      late: 0,
      rows: [row({ id: "d3", name: "sw-3", group: "ready" })],
    },
    installed: { count: 4210, statuses: ["live", "__none__"] },
    ready_statuses: ["staged"],
    planned_devices_marked: true,
    can_add: true,
    add_max: 128,
  }
  post = () => ({ updated: 1 })
  apiMock.mockImplementation((path, init) => {
    if (init?.method)
      return Promise.resolve().then(() =>
        post(path, JSON.parse(init.body as string))
      )
    if (/\/api\/sites\/s1\/equipment\//.test(path)) return Promise.resolve(body)
    const results = path.startsWith("/api/statuses/")
      ? STATUSES
      : path.startsWith("/api/racks/")
        ? [
            {
              id: "r1",
              name: "R1",
              u_height: 4,
              starting_unit: 1,
              desc_units: false,
            },
          ]
        : path.startsWith("/api/device-types/")
          ? [{ id: "t1", model: "X", name: "X", u_height: 1 }]
          : []
    return Promise.resolve({
      count: results.length,
      results,
      next: null,
      previous: null,
    })
  })
})
afterEach(() => {
  cleanup()
  apiMock.mockReset()
})

function renderTab(url = "/") {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/",
        component: () => <SiteEquipmentTab siteId="s1" siteName="Aarhus" />,
      }),
      ...["/devices", "/devices/$id"].map((path) =>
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

const tick = async (name: string) => {
  const tr = (await screen.findByText(name)).closest("tr")!
  fireEvent.click(within(tr).getByRole("checkbox"))
}

describe("the Equipment tab", () => {
  it("groups arriving and ready, and links to the installed", async () => {
    renderTab()
    await screen.findByText("sw-1")
    expect(screen.getByText("Arriving")).toBeTruthy()
    expect(screen.getByText("1 late")).toBeTruthy()
    expect(screen.getByText("Late")).toBeTruthy()
    const link = screen.getByText("Open in Devices").closest("a")!
    expect(decodeURIComponent(link.getAttribute("href")!)).toBe(
      "/devices?site=s1&status=live,__none__"
    )
  })

  it("asks for the ready statuses the URL names", async () => {
    renderTab("/?ready=live")
    await screen.findByText("sw-1")
    expect(apiMock.mock.calls.map(([p]) => p)).toContain(
      "/api/sites/s1/equipment/?ready=live"
    )
  })

  it("receives the arriving rows and shows each row's error", async () => {
    post = () => {
      throw new ApiError(400, {
        detail: "Nothing saved: 1 of 1 rows need a change.",
        rows: { d1: { serial_number: "Already on sw-9." } },
      })
    }
    renderTab()
    await tick("sw-1")
    await tick("sw-3")
    fireEvent.click(await screen.findByRole("button", { name: /Received \(1/ }))
    const serial = await screen.findByLabelText("Serial of sw-1")
    expect(screen.queryByLabelText("Serial of sw-3")).toBeNull()
    fireEvent.change(serial, { target: { value: "S1" } })
    fireEvent.keyDown(serial, { key: "Enter" })
    expect(document.activeElement).toBe(
      screen.getByLabelText("Asset tag of sw-1")
    )
    fireEvent.click(screen.getByRole("button", { name: "Receive 1" }))
    await screen.findByText("Already on sw-9.")
    expect(sent("/receive/")).toEqual([
      {
        status_id: "staged",
        part_status_id: null,
        rows: [
          { id: "d1", kind: "device", serial_number: "S1", asset_tag: "" },
        ],
      },
    ])
  })

  it("picks no status when several are ready", async () => {
    post = () => {
      throw new ApiError(400, { status_id: "Pick a status." })
    }
    body.ready_statuses = ["staged", "shelf"]
    renderTab()
    await tick("sw-1")
    fireEvent.click(await screen.findByRole("button", { name: /Received/ }))
    fireEvent.click(await screen.findByRole("button", { name: "Receive 1" }))
    await waitFor(() => expect(sent("/receive/")).toHaveLength(1))
    expect(sent("/receive/")[0].status_id).toBeNull()
    await screen.findByText("Pick a status.")
  })

  it("installs to the default status, without a position when skipped", async () => {
    renderTab()
    await tick("sw-3")
    fireEvent.click(await screen.findByRole("button", { name: /Installed/ }))
    await screen.findByText("1 without a position")
    await waitFor(() =>
      expect(within(screen.getByRole("dialog")).getByText("live")).toBeTruthy()
    )
    fireEvent.click(screen.getByRole("button", { name: "Install 1" }))
    await waitFor(() =>
      expect(sent("/install/")).toEqual([
        { status_id: "live", rows: [{ id: "d3" }] },
      ])
    )
  })

  it("previews the names before adding", async () => {
    post = (_p, b) =>
      b.dry_run
        ? {
            names: [
              { name: "sw-1", position: null, rack_side: "", error: null },
              {
                name: "sw-2",
                position: null,
                rack_side: "",
                error: "Already exists.",
              },
            ],
          }
        : { count: 2 }
    renderTab()
    fireEvent.click(await screen.findByRole("button", { name: /Add planned/ }))
    const name = await screen.findByPlaceholderText("sw-aar-[01-10]")
    fireEvent.change(name, { target: { value: "sw-[1-2]" } })
    const count = screen.getByDisplayValue("2")
    fireEvent.change(count, { target: { value: "3" } })
    expect((name as HTMLInputElement).value).toBe("sw-[1-3]")
    fireEvent.submit(name.closest("form")!)
    await screen.findByText("Already exists.")
    expect(sent("/add/")[0]).toMatchObject({
      name: "sw-[1-3]",
      status_id: "ordered",
      dry_run: true,
    })
    fireEvent.click(screen.getByRole("button", { name: "Back" }))
    await screen.findByDisplayValue("sw-[1-3]")
    expect(sent("/add/")).toHaveLength(1)
  })

  it("marks a planned status only once picked and confirmed", async () => {
    body.planned_devices_marked = false
    STATUSES = [
      status("planned", { available_to: ["device", "cable"] }),
      status("live", { default_for: ["device"] }),
    ]
    post = () => STATUSES[0]
    renderTab()
    fireEvent.click(
      await screen.findByRole("button", { name: "Mark a status…" })
    )
    await screen.findByText(/cables draw as planned runs/)
    expect(sent("/api/statuses/planned/")).toEqual([])
    fireEvent.click(screen.getByRole("button", { name: "Mark planned" }))
    await waitFor(() =>
      expect(sent("/api/statuses/planned/")).toEqual([{ is_planned: true }])
    )
  })

  it("only tells those who may not change statuses", async () => {
    body.planned_devices_marked = false
    may.status = false
    renderTab()
    await screen.findByText(/No device status is marked planned/)
    expect(screen.queryByRole("button", { name: "Mark a status…" })).toBeNull()
  })
})
