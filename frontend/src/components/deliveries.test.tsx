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
import type { ReactNode } from "react"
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
import type {
  Delivery,
  DeliveryDetail,
  DeliveryItemRow,
  DeliverySendResult,
} from "@/lib/api"
import { buildDeliveryColumns } from "@/components/columns/delivery-columns"
import { DataTable } from "@/components/data-table"
import { IncomingDeliveriesCard } from "./delivery-card"
import { OnTheWay } from "./delivery-bits"
import { ConfirmDeliveryDialog } from "./delivery-confirm-dialog"
import { SendToSiteDialog } from "./send-to-site-dialog"

// Deliveries (docs/features/deliveries.md): the Send dialog, the badge on a
// device, the corner card, the confirm grid and the list's columns.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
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

const status = (id: string, over: object = {}) => ({
  id,
  name: id,
  slug: id,
  color: "#888888",
  text_color: "#ffffff",
  available_to: ["device", "inventoryitem"],
  default_for: [],
  is_planned: false,
  usage_count: 0,
  ...over,
})

let preview: DeliverySendResult
let post: (path: string, sent: Record<string, unknown>) => unknown
let get: (path: string) => unknown
const sent = (what: string) =>
  apiMock.mock.calls
    .filter(([p, i]) => p.endsWith(what) && i?.method)
    .map(([, i]) => JSON.parse(i!.body as string))

const page = (results: unknown[]) => ({
  count: results.length,
  results,
  next: null,
  previous: null,
})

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
  preview = {
    rows: [{ id: "d1", kind: "device", name: "sw-1", blocked: [], notes: [] }],
    blocked: 0,
    from: "Head office",
    to: "North",
    status: { id: "otw", name: "On the way" },
    told: { people: 2, mailbox: false },
    checks_keep_running: false,
  }
  get = () => page([])
  post = (path, body) =>
    path.endsWith("/send/") && body.dry_run
      ? preview
      : { ...preview, delivery: { id: "dl1", numid: 7, state: "sent" } }
  apiMock.mockImplementation((path, init) => {
    if (init?.method)
      return Promise.resolve().then(() =>
        post(path, JSON.parse(init.body as string))
      )
    if (path.startsWith("/api/deliveries/destinations/"))
      return Promise.resolve({
        results: [
          { id: "hq", name: "Head office" },
          { id: "north", name: "North" },
        ],
      })
    if (path.startsWith("/api/statuses/")) {
      const kind = new URL(path, "http://x").searchParams.get("available_to")
      return Promise.resolve(
        page(
          [
            status("otw", { is_planned: true }),
            status("live", { default_for: ["device"] }),
            status("in_stock", { available_to: ["inventoryitem"] }),
          ].filter((s) => !kind || s.available_to.includes(kind))
        )
      )
    }
    return Promise.resolve().then(() => get(path))
  })
})
afterEach(() => {
  cleanup()
  apiMock.mockReset()
})

function renderAt(node: ReactNode) {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/",
        component: () => <>{node}</>,
      }),
      ...["/deliveries", "/deliveries/$id", "/sites/$id", "/devices/$id"].map(
        (path) =>
          createRoute({
            getParentRoute: () => root,
            path,
            component: () => <span>landed</span>,
          })
      ),
    ]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: {
            queries: { retry: false },
            mutations: { retry: false },
          },
        })
      }
    >
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
  return router
}

function field(label: string): HTMLElement {
  const el = screen.getByText(label, { selector: "label" }).closest("div.grid")
  if (!(el instanceof HTMLElement)) throw new Error(`no field ${label}`)
  return el
}

async function pickSite(name: string) {
  fireEvent.click(within(field("To")).getByRole("combobox"))
  fireEvent.click(await screen.findByRole("option", { name }))
}

describe("Send to site", () => {
  it("leaves the sending site out, previews, and sends", async () => {
    const router = renderAt(
      <SendToSiteDialog
        rows={[{ id: "d1", kind: "device", name: "sw-1" }]}
        fromSiteId="hq"
        onClose={() => {}}
      />
    )
    fireEvent.click(
      within(
        await screen
          .findByText("To", { selector: "label" })
          .then((l) => l.closest("div.grid") as HTMLElement)
      ).getByRole("combobox")
    )
    expect(await screen.findByRole("option", { name: "North" })).toBeTruthy()
    expect(screen.queryByRole("option", { name: "Head office" })).toBeNull()
    fireEvent.click(screen.getByRole("option", { name: "North" }))

    expect(await screen.findByText("Tells 2 people")).toBeTruthy()
    const send = screen.getByRole("button", { name: "Send" })
    await waitFor(() =>
      expect((send as HTMLButtonElement).disabled).toBe(false)
    )
    fireEvent.click(send)
    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/deliveries/dl1")
    )
    const bodies = sent("/api/deliveries/send/")
    expect(bodies[0]).toMatchObject({
      destination_id: "north",
      devices: ["d1"],
      parts: [],
      dry_run: true,
    })
    expect(bodies.at(-1)).toMatchObject({ destination_id: "north" })
    expect(bodies.at(-1).dry_run).toBeUndefined()
  })

  it("says when nobody is told and holds Send while a row is in the way", async () => {
    preview = {
      ...preview,
      blocked: 1,
      told: { people: 0, mailbox: false },
      rows: [
        {
          id: "d1",
          kind: "device",
          name: "sw-1",
          blocked: ["Cabled: unplug it first."],
          notes: [],
        },
      ],
    }
    renderAt(
      <SendToSiteDialog
        rows={[{ id: "d1", kind: "device", name: "sw-1" }]}
        onClose={() => {}}
      />
    )
    await screen.findByText("To", { selector: "label" })
    await pickSite("North")
    expect(await screen.findByText("Nobody at North is told.")).toBeTruthy()
    expect(screen.getByText("Cabled: unplug it first.")).toBeTruthy()
    const button = screen.getByRole("button", { name: "1 in the way" })
    expect((button as HTMLButtonElement).disabled).toBe(true)
    expect(sent("/api/deliveries/send/").every((b) => b.dry_run)).toBe(true)
  })
})

describe("the On the way badge", () => {
  it("names where from and when, links the delivery and marks late", async () => {
    renderAt(
      <OnTheWay
        badge={{
          id: "dl1",
          numid: 7,
          from: "Head office",
          to: "North",
          due: "2027-01-03",
          late: true,
          state: null,
        }}
      />
    )
    const link = (
      await screen.findByText(/On the way from Head office/)
    ).closest("a")!
    expect(link.getAttribute("href")).toBe("/deliveries/dl1")
    expect(link.textContent).toMatch(/due/)
    expect(within(link).getByText("Late")).toBeTruthy()
  })
})

describe("the incoming card", () => {
  it("shows one card for all deliveries and closes on the server", async () => {
    get = (path) =>
      path.startsWith("/api/deliveries/card/")
        ? { deliveries: 2, devices: 3, parts: 1, to: ["North"], first: null }
        : page([])
    post = () => ({ deliveries: 0 })
    renderAt(<IncomingDeliveriesCard />)
    expect(
      await screen.findByText("2 deliveries on the way to North")
    ).toBeTruthy()
    expect(screen.getByText("3 devices and 1 part")).toBeTruthy()
    expect(screen.getAllByRole("status")).toHaveLength(1)
    fireEvent.click(screen.getByRole("button", { name: "Close" }))
    await waitFor(() =>
      expect(screen.queryByText("2 deliveries on the way to North")).toBeNull()
    )
    expect(sent("/api/deliveries/card/close/")).toHaveLength(1)
  })

  it("shows nothing when nothing is incoming", async () => {
    get = () => ({ deliveries: 0 })
    renderAt(<IncomingDeliveriesCard />)
    await waitFor(() =>
      expect(apiMock.mock.calls.map(([p]) => p)).toContain(
        "/api/deliveries/card/"
      )
    )
    expect(screen.queryByRole("status")).toBeNull()
  })
})

const delivery = (over: Partial<Delivery> = {}): Delivery =>
  ({
    id: "dl1",
    numid: 7,
    display: "Delivery #7",
    state: "sent",
    state_label: "Sent",
    declined: false,
    origin: { id: "hq", name: "Head office" },
    destination: { id: "north", name: "North" },
    from_name: "Head office",
    to_name: "North",
    supplier: "",
    carrier: "",
    tracking: "",
    expected_on: null,
    arrival: null,
    note: "",
    reason: "",
    responsible: null,
    created_by: null,
    sent_by: null,
    sent_at: null,
    closed_by: null,
    closed_at: null,
    counts: { devices: 2, parts: 0, delivered: 0, open: 2 },
    can: {},
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...over,
  }) as unknown as Delivery

const item = (over: Partial<DeliveryItemRow>): DeliveryItemRow =>
  ({
    id: "i1",
    kind: "device",
    object_id: "d1",
    name: "sw-1",
    type: "",
    serial_number: "",
    asset_tag: "",
    status: null,
    state: "pending",
    state_label: "On the way",
    note: "",
    confirmed_by: null,
    confirmed_at: null,
    can_change: true,
    ...over,
  })

describe("the confirm grid", () => {
  it("sends each row's outcome and shows the row's error", async () => {
    post = () => {
      throw new ApiError(400, {
        detail: "Nothing saved: 1 of 2 rows need a change.",
        rows: { d1: { serial_number: "Already on sw-9." } },
      })
    }
    const rows = [
      item({ serial_number: "SN1" }),
      item({ id: "i2", object_id: "d2", name: "sw-2" }),
    ]
    renderAt(
      <ConfirmDeliveryDialog
        delivery={{ ...delivery(), items: rows, hidden: 0 }}
        rows={rows}
        onClose={() => {}}
        onDone={() => {}}
      />
    )
    fireEvent.click(
      await screen.findByRole("combobox", { name: "Arrived: sw-2" })
    )
    fireEvent.click(await screen.findByRole("option", { name: "Missing" }))
    fireEvent.change(screen.getByRole("textbox", { name: "Note of sw-2" }), {
      target: { value: "not in the box" },
    })
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Confirm 2" })).toBeTruthy()
    )
    fireEvent.click(screen.getByRole("button", { name: "Confirm 2" }))
    expect(await screen.findByText("Already on sw-9.")).toBeTruthy()
    const [body] = sent("/confirm/")
    expect(body.rows).toEqual([
      {
        id: "d1",
        kind: "device",
        outcome: "delivered",
        serial_number: "SN1",
        asset_tag: "",
        note: "",
      },
      {
        id: "d2",
        kind: "device",
        outcome: "missing",
        serial_number: "",
        asset_tag: "",
        note: "not in the box",
      },
    ])
    // One device status for the delivered row: the only one not planned.
    expect(body.status_id).toBe("live")
  })
})

describe("the deliveries list", () => {
  it("shows state, sites, contents and the late badge", async () => {
    const rows = [
      delivery({ arrival: "late" }),
      delivery({
        id: "dl2",
        numid: 8,
        display: "Delivery #8",
        state: "cancelled",
        state_label: "Declined",
        declined: true,
        origin: null,
        from_name: "Acme",
        supplier: "Acme",
        counts: { devices: 0, parts: 3, delivered: 0, open: 0 },
      } as Partial<Delivery>),
    ]
    renderAt(
      <DataTable
        data={rows}
        columns={buildDeliveryColumns()}
        tableId="deliveries-test"
      />
    )
    const first = (await screen.findByText("Delivery #7")).closest("tr")!
    expect(within(first).getByText("Sent")).toBeTruthy()
    expect(within(first).getByText("Late")).toBeTruthy()
    expect(within(first).getByText("2 devices")).toBeTruthy()
    expect(
      within(first).getByText("North").closest("a")!.getAttribute("href")
    ).toBe("/sites/north")
    const second = screen.getByText("Delivery #8").closest("tr")!
    expect(within(second).getByText("Declined")).toBeTruthy()
    expect(within(second).getByText("3 parts")).toBeTruthy()
    expect(
      screen.getByText("Delivery #8").closest("a")!.getAttribute("href")
    ).toBe("/deliveries/dl2")
  })
})
