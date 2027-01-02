// @vitest-environment jsdom
import {
  cleanup,
  configure,
  configure,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  useRouterState,
} from "@tanstack/react-router"
import type { AnyRoute } from "@tanstack/react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import { useReturnTo } from "@/lib/return-to"
import { useSaveObject } from "@/lib/save-object"
import { Route } from "./devices.$id_.edit"
import { Route as NewRoute } from "./devices.new"

// The whole device form: over a second to draw on a busy machine.
configure({ asyncUtilTimeout: 10_000 })

// The device edit page's IP addresses card: Assign IP opens the IPs tab's
// dialog in place; Add IP goes to the IP form with the device prefilled and
// comes back, the unsaved device edits parked in sessionStorage meanwhile.

const { apiMock, perms } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  perms: { ip: true },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: {},
    canDo: (model: string) => model !== "ipaddress" || perms.ip,
    humanIds: false,
  }),
  objCan: () => true,
}))
vi.mock("@/components/planning/plan-details-store", async (orig) => ({
  ...(await orig<object>()),
  askPlanDetails: () =>
    Promise.resolve({
      title: "IP",
      plannedFor: "",
      responsible: null,
      taskId: null,
      boardId: null,
    }),
}))
vi.mock("@/components/custom-field-inputs", () => ({
  CustomFieldInputs: () => null,
}))
vi.mock("@/components/monitoring-engine-field", () => ({
  MonitoringEngineField: () => null,
}))
vi.mock("@/components/topology/diagram/card-lines-dialog", () => ({
  CardLinesEditor: () => null,
  useCardLineConfig: () => ({ data: undefined }),
}))
vi.mock("@/components/related-objects-strip", () => ({
  RelatedObjectsStrip: () => null,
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
window.scrollTo = () => {}

vi.setConfig({ testTimeout: 30_000 })
configure({ asyncUtilTimeout: 5000 })

const DEVICE = {
  id: "d1",
  name: "sw1",
  serial_number: "",
  asset_tag: "",
  description: "",
  rack_side: "",
  tags: [],
  custom_fields: {},
}

const IP = {
  id: "ip9",
  ip_address: "10.0.0.9",
  dns_name: "",
  assigned_device: null,
  assigned_interface: null,
  assigned_vm: null,
  assigned_vm_interface: null,
  tags: [],
}

const page = (results: unknown[]) =>
  Promise.resolve({
    count: results.length,
    next: null,
    previous: null,
    results,
  })

beforeEach(() => {
  perms.ip = true
  sessionStorage.clear()
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (init?.method === "POST" || init?.method === "PATCH")
      return Promise.resolve({ id: "x", ip_address: "10.0.0.9" })
    if (path === "/api/devices/d1/") return Promise.resolve(DEVICE)
    if (path.startsWith("/api/ips/?device=d1")) return page([])
    if (path.startsWith("/api/ips/?")) return page([IP])
    return page([])
  })
})
afterEach(cleanup)

/** The edit page, a new-device page, and a stand-in IP form whose Back
 * goes to `from` as the real one does. */
function open(entry: string) {
  const root = createRootRoute({ component: () => <Outlet /> })
  const edit = Route.update({
    id: "/devices/$id_/edit",
    path: "devices/$id/edit",
    getParentRoute: () => root,
  } as never)
  const add = NewRoute.update({
    id: "/devices/new",
    path: "devices/new",
    getParentRoute: () => root,
  } as never)
  const ipForm = createRoute({
    getParentRoute: () => root,
    path: "ips/new",
    validateSearch: (s: Record<string, unknown>) => s,
    component: function IpFormStub() {
      const search = useRouterState({
        select: (s) => s.location.search as Record<string, string>,
      })
      const goBack = useReturnTo(search.from)
      const saveObject = useSaveObject()
      return (
        <>
          <button type="button" onClick={() => goBack(() => {})}>
            Back
          </button>
          <button
            type="button"
            onClick={() =>
              saveObject({
                objectType: "api.ipaddress",
                endpoint: "/api/ips/",
                payload: { ip_address: "10.0.0.7", assigned_device_id: "d1" },
              }).catch(() => {})
            }
          >
            Save
          </button>
        </>
      )
    },
  })
  const router = createRouter({
    routeTree: root.addChildren([
      edit,
      add,
      ipForm,
    ] as never) as unknown as AnyRoute,
    history: createMemoryHistory({ initialEntries: [entry] }),
  })
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
  return router
}

const nameBox = () =>
  within(
    screen.getByText("Name", { selector: "label" }).closest("div.grid")!
  ).getByRole<HTMLInputElement>("textbox")

describe("device edit page, IP addresses", () => {
  it("offers Assign IP and Add IP", async () => {
    open("/devices/d1/edit")
    expect(await screen.findByText("IP addresses")).toBeTruthy()
    expect(screen.getByRole("button", { name: "Assign IP" })).toBeTruthy()
    expect(screen.getByRole("link", { name: "+ Add IP" })).toBeTruthy()
  })

  it("hides both without rights on IP addresses", async () => {
    perms.ip = false
    open("/devices/d1/edit")
    expect(await screen.findByText("IP addresses")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Assign IP" })).toBeNull()
    expect(screen.queryByRole("link", { name: "+ Add IP" })).toBeNull()
  })

  it("has neither on Add device", async () => {
    open("/devices/new")
    expect(
      await screen.findByRole("button", { name: "Create device" })
    ).toBeTruthy()
    expect(screen.queryByText("IP addresses")).toBeNull()
    expect(screen.queryByRole("button", { name: "Assign IP" })).toBeNull()
  })

  it("goes to the IP form with the device, the plan and the way back", async () => {
    const router = open("/devices/d1/edit?plan=new")
    fireEvent.click(await screen.findByRole("link", { name: "+ Add IP" }))
    await screen.findByRole("button", { name: "Back" })
    expect(router.state.location.pathname).toBe("/ips/new")
    expect(router.state.location.search).toMatchObject({
      device: "d1",
      plan: "new",
      from: "/devices/d1/edit?plan=new",
    })
  })

  it("brings typed device edits back, then drops the draft", async () => {
    open("/devices/d1/edit")
    await screen.findByText("IP addresses")
    fireEvent.change(nameBox(), { target: { value: "sw1-renamed" } })
    fireEvent.click(screen.getByRole("link", { name: "+ Add IP" }))
    expect(sessionStorage.length).toBe(1)

    fireEvent.click(await screen.findByRole("button", { name: "Back" }))
    await screen.findByText("IP addresses")
    await waitFor(() => expect(nameBox().value).toBe("sw1-renamed"))
    expect(sessionStorage.length).toBe(0)
  })

  it("stages Assign IP in plan mode without writing, and stays", async () => {
    const router = open("/devices/d1/edit?plan=new")
    fireEvent.click(await screen.findByRole("button", { name: "Assign IP" }))
    const dialog = await screen.findByRole("dialog")
    fireEvent.click(await within(dialog).findByText("10.0.0.9"))
    fireEvent.click(within(dialog).getByRole("button", { name: "Assign" }))

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
    const writes = apiMock.mock.calls.filter(([, i]) => i?.method)
    expect(writes).toHaveLength(1)
    expect(writes[0][0]).toBe("/api/planning/planned-changes/")
    expect(JSON.parse(String(writes[0][1]?.body))).toMatchObject({
      kind: "update",
      object_type: "api.ipaddress",
      object_id: "ip9",
      payload: { assigned_device_id: "d1", assigned_interface_id: null },
    })
    expect(router.state.location.pathname).toBe("/devices/d1/edit")
  })

  it("comes back from a planned IP into plan mode, edits kept", async () => {
    const router = open("/devices/d1/edit?plan=new")
    await screen.findByText("IP addresses")
    fireEvent.change(nameBox(), { target: { value: "sw1-planned" } })
    fireEvent.click(screen.getByRole("link", { name: "+ Add IP" }))
    fireEvent.click(await screen.findByRole("button", { name: "Save" }))

    await screen.findByText("IP addresses")
    expect(router.state.location.search).toMatchObject({ plan: "new" })
    await waitFor(() => expect(nameBox().value).toBe("sw1-planned"))
    const writes = apiMock.mock.calls.filter(([, i]) => i?.method)
    expect(writes.map(([p]) => p)).toEqual(["/api/planning/planned-changes/"])
  })
})
