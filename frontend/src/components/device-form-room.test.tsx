// @vitest-environment jsdom
import {
  cleanup,
  configure,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import { ApiError } from "@/lib/api"
import type { Device } from "@/lib/api"
import { DeviceForm } from "./device-form"
import { mountText } from "./device-room-fields"

// The Mounting section's Room tab (#629): where a device stands on a floor
// plan and how it is mounted there, written through the plan; or the plan to
// place it on next.

const { apiMock, may } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  may: { change: true },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", async (orig) => ({
  ...(await orig<object>()),
  useMe: () => ({
    me: {},
    canDo: (slug: string, action: string) =>
      slug !== "floorplan" || action === "view" || may.change,
    humanIds: false,
  }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => () => {},
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
  useRouterState: (opts: {
    select: (s: { location: { search: object } }) => unknown
  }) => opts.select({ location: { search: {} } }),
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

const AP = {
  id: "d1",
  name: "ap-1",
  site: { id: "s1", name: "Plant" },
  rack: null,
  position: null,
  face: "",
  rack_side: "",
  mount: "",
  cabinet: null,
  din_rail: null,
  din_offset_mm: null,
  device_type: null,
  status: null,
  role: null,
  platform: null,
  location: null,
  cluster: null,
  config_template: null,
  virtual_chassis: null,
  vc_position: null,
  vc_priority: null,
  serial_number: "",
  asset_tag: "",
  description: "",
  comments: "",
  airflow: "",
  latitude: null,
  longitude: null,
  topology_card: null,
  topology_photo_size: "",
  tags: [],
  custom_fields: {},
} as unknown as Device

const TILE = {
  id: "t1",
  floor_plan: { id: "p1", name: "Hall A" },
  x: 5,
  y: 1,
  width: 1,
  height: 1,
  tile_type: null,
  role_type: null,
  link_kind: "device",
  linked: { kind: "device", id: "d1", name: "ap-1" },
  mount: "ceiling",
  mount_drop_mm: 200,
  height_above_floor_mm: 2800,
  updated_at: "v1",
}
const TRAY = {
  id: "tr1",
  name: "OH-1",
  level: "overhead",
  elevation_mm: 2700,
  points: [
    [0, 1.5],
    [20, 1.5],
  ],
}

const page = (results: unknown[]) =>
  Promise.resolve({
    count: results.length,
    next: null,
    previous: null,
    results,
  })

let tiles: unknown[] = []
let plans: unknown[] = []
let refuse: ApiError | null = null

beforeEach(() => {
  tiles = []
  plans = [{ id: "p1", name: "Hall A", stack_name: "HQ", kind: "plan" }]
  refuse = null
  may.change = true
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (path === "/api/floor-plans/p1/bulk/")
      return refuse ? Promise.reject(refuse) : Promise.resolve({})
    if (init?.method)
      return Promise.resolve({
        ...AP,
        ...JSON.parse(String(init.body ?? "{}")),
      })
    if (path.startsWith("/api/floor-plan-tiles/?device=d1")) return page(tiles)
    if (path.startsWith("/api/floor-plans/?picker=1&site=s1"))
      return page(plans)
    if (path === "/api/floor-plans/p1/")
      return Promise.resolve({
        id: "p1",
        name: "Hall A",
        stack: null,
        layout_mode: "grid",
        cell_mm: 600,
        grid_width: 20,
        grid_height: 10,
        ceiling_mm: 3000,
        permissions: { change: may.change, delete: false },
      })
    if (path === "/api/floor-plans/p1/contents/")
      return Promise.resolve({
        tiles,
        trays: [TRAY],
        walls: [],
        raised_floors: [],
        areas: [],
        labels: [],
      })
    if (path.startsWith("/api/floor-plan-trays/")) return page([TRAY])
    if (path === "/api/device-roles/?picker=1")
      return page([
        { id: "ro1", name: "AP", slug: "ap", color: "", default_mount: "wall" },
      ])
    if (path.startsWith("/api/racks/?picker=1"))
      return page([{ id: "rk1", name: "R-01", u_height: 42, starting_unit: 1 }])
    return page([])
  })
})
afterEach(cleanup)
vi.setConfig({ testTimeout: 30_000 })
configure({ asyncUtilTimeout: 5000 })

function renderForm(device: Device = AP) {
  const onSaved = vi.fn()
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={qc}>
      <DeviceForm device={device} onSaved={onSaved} onCancel={() => {}} />
    </QueryClientProvider>
  )
  return { onSaved }
}

const tab = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name }))
function field(label: string): HTMLElement {
  const el = screen.getByText(label, { selector: "label" }).closest("div.grid")
  if (!(el instanceof HTMLElement)) throw new Error(`no field ${label}`)
  return el
}
async function pick(label: string, option: string | RegExp) {
  fireEvent.click(within(field(label)).getByRole("combobox"))
  fireEvent.click(await screen.findByRole("option", { name: option }))
}
function save(label = "Save changes") {
  const submit = screen.getByRole("button", { name: label })
  fireEvent.submit(submit.closest("form") as HTMLFormElement)
}
/** The writes sent, in order: [path, body]. */
const writes = () =>
  apiMock.mock.calls
    .filter(([, init]) => init?.method)
    .map(([path, init]) => [path, JSON.parse(String(init!.body))] as const)

describe("a device on a floor plan", () => {
  beforeEach(() => {
    tiles = [TILE]
  })

  it("opens on Room, and saves the mounting through the plan first", async () => {
    const { onSaved } = renderForm()
    const drop = await screen.findByLabelText("Drop (mm)")
    expect(screen.getByRole("link", { name: "Hall A" })).toBeTruthy()
    expect(screen.getByText("2800 mm")).toBeTruthy()
    fireEvent.change(drop, { target: { value: "500" } })
    expect(screen.getByText("2500 mm")).toBeTruthy()
    save()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const sent = writes()
    expect(sent[0]).toEqual([
      "/api/floor-plans/p1/bulk/",
      { tiles: { update: [{ id: "t1", version: "v1", mount_drop_mm: 500 }] } },
    ])
    expect(sent[1][0]).toBe("/api/devices/d1/")
    expect(onSaved.mock.calls[0][1].place).toBeUndefined()
  })

  it("goes onto a tray by its id", async () => {
    renderForm()
    fireEvent.click(await screen.findByRole("button", { name: "Tray" }))
    save()
    await waitFor(() => expect(writes().length).toBeGreaterThan(0))
    expect(writes()[0][1].tiles.update[0]).toMatchObject({
      mount: "tray",
      mount_tray_id: "tr1",
      mount_drop_mm: 200,
    })
  })

  it("shows a refusal at its field, and saves nothing", async () => {
    refuse = new ApiError(400, { mount_drop_mm: ["Goes through the floor."] })
    const { onSaved } = renderForm()
    fireEvent.change(await screen.findByLabelText("Drop (mm)"), {
      target: { value: "900" },
    })
    tab("Rack")
    save()
    expect(await screen.findByText("Goes through the floor.")).toBeTruthy()
    expect(writes()).toHaveLength(1)
    expect(onSaved).not.toHaveBeenCalled()
  })

  it("is to read only without change on the plan; the device still saves", async () => {
    may.change = false
    const { onSaved } = renderForm()
    const drop = await screen.findByLabelText("Drop (mm)")
    expect(drop.matches(":disabled")).toBe(true)
    expect(screen.getByText("You may not change this floor plan.")).toBeTruthy()
    save()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(writes().map(([p]) => p)).toEqual(["/api/devices/d1/"])
  })

  it("says a picked rack takes it off the plan, and sends no mounting", async () => {
    const { onSaved } = renderForm()
    fireEvent.change(await screen.findByLabelText("Drop (mm)"), {
      target: { value: "500" },
    })
    tab("Rack")
    await pick("Rack", /R-01/)
    expect(screen.getByText("Saving takes it off the floor plan.")).toBeTruthy()
    save()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(writes().map(([p]) => p)).toEqual(["/api/devices/d1/"])
    expect(writes()[0][1].rack_id).toBe("rk1")
  })
})

describe("a device on no floor plan", () => {
  it("goes on to the plan picked, mounted as its role suggests", async () => {
    const { onSaved } = renderForm({
      ...AP,
      role: { id: "ro1", name: "AP" },
    } as Device)
    // The role hangs on a wall: the tab opens by itself.
    await screen.findByText("Floor plan", { selector: "label" })
    await pick("Floor plan", "HQ · Hall A")
    const wall = await screen.findByRole("button", { name: "Wall" })
    expect(wall.getAttribute("aria-pressed")).toBe("true")
    save("Save and place on plan")
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(onSaved.mock.calls[0][1].place).toEqual({
      planId: "p1",
      mount: "wall",
    })
  })

  it("keeps its rack while the tabs are only looked at", async () => {
    const { onSaved } = renderForm({
      ...AP,
      rack: { id: "rk1", name: "R-01" },
      position: 4,
      face: "front",
    } as Device)
    tab("Room")
    await screen.findByText("Floor plan", { selector: "label" })
    tab("Cabinet")
    tab("Room")
    save()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(writes()[0][1]).toMatchObject({
      rack_id: "rk1",
      position: 4,
      face: "front",
    })
  })

  it("leaves its rack for the plan picked, and says so", async () => {
    renderForm({ ...AP, rack: { id: "rk1", name: "R-01" } } as Device)
    tab("Room")
    await screen.findByText("Floor plan", { selector: "label" })
    await pick("Floor plan", "HQ · Hall A")
    expect(await screen.findByText(/takes it out of R-01/)).toBeTruthy()
    save("Save and place on plan")
    await waitFor(() => expect(writes().length).toBe(1))
    expect(writes()[0][1].rack_id).toBeNull()
  })

  it("offers to make a plan where the site has none", async () => {
    plans = []
    renderForm()
    tab("Room")
    expect(await screen.findByText(/has no floor plan/)).toBeTruthy()
    expect(
      screen.getByRole("link", { name: "Add floor plan" }).getAttribute("href")
    ).toBe("/floorplans/new")
  })

  it("asks for the site first", async () => {
    renderForm({ ...AP, site: null })
    tab("Room")
    expect(await screen.findByText("Pick a site first.")).toBeTruthy()
  })
})

describe("mountText", () => {
  it("reads as the device's page shows it", () => {
    expect(mountText({ mount: "ceiling", height_above_floor_mm: 3400 })).toBe(
      "Ceiling, 3400 mm"
    )
    expect(
      mountText({ mount: "tray", height_above_floor_mm: 3100 }, "OH-1")
    ).toBe("Tray OH-1, 3100 mm")
    expect(mountText({ mount: "floor", height_above_floor_mm: null })).toBe(
      "Floor"
    )
  })
})
