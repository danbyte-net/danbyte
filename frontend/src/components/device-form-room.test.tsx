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
  may: { change: true, view: true },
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
      slug !== "floorplan" || (action === "view" ? may.view : may.change),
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

const LOCATIONS = [
  { id: "l1", name: "Building 1", site_id: "s1", parent_id: null },
  { id: "l2", name: "Building 2", site_id: "s1", parent_id: null },
  { id: "l9", name: "Depot hall", site_id: "s2", parent_id: null },
]
const ROOMS = [
  { id: "r1", name: "Server room", color: "", location_id: "l1" },
  { id: "r2", name: "Office", color: "", location_id: "l1" },
  { id: "r3", name: "Store", color: "", location_id: "l2" },
]
/** A room or location drawn as a box on a plan. */
const area = (
  link: { room: { id: string } } | { location: { id: string } },
  y: number,
  height: number
) => ({
  shape: "rect",
  x: 0,
  y,
  width: 20,
  height,
  rotation: 0,
  points: [],
  room: null,
  location: null,
  ...link,
})
const trayAt = (id: string, name: string, y: number) => ({
  ...TRAY,
  id,
  name,
  points: [
    [0, y],
    [20, y],
  ],
})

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
/** What each plan has: its location, trays and areas. */
let onPlan: Record<
  string,
  { location: string | null; trays: unknown[]; areas: unknown[] }
> = {}

beforeEach(() => {
  tiles = []
  plans = [{ id: "p1", name: "Hall A", stack_name: "HQ", kind: "plan" }]
  refuse = null
  may.change = may.view = true
  onPlan = { p1: { location: null, trays: [TRAY], areas: [] } }
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    const planId = /^\/api\/floor-plans\/(p\d)\//.exec(path)?.[1] ?? "p1"
    const has = onPlan[planId]
    if (path === `/api/floor-plans/${planId}/bulk/`)
      return refuse ? Promise.reject(refuse) : Promise.resolve({})
    if (init?.method)
      return Promise.resolve({
        ...AP,
        ...JSON.parse(String(init.body ?? "{}")),
      })
    if (path.startsWith("/api/floor-plan-tiles/?device=d1")) return page(tiles)
    if (path.startsWith("/api/floor-plans/?picker=1&site=s1"))
      return page(plans)
    if (path === `/api/floor-plans/${planId}/`)
      return Promise.resolve({
        id: planId,
        name: planId === "p1" ? "Hall A" : "Hall B",
        location: has.location ? { id: has.location, name: "" } : null,
        stack: null,
        layout_mode: "grid",
        cell_mm: 600,
        grid_width: 20,
        grid_height: 10,
        ceiling_mm: 3000,
        permissions: { change: may.change, delete: false },
      })
    if (path === `/api/floor-plans/${planId}/contents/`)
      return Promise.resolve({
        tiles: tiles.filter((t) => (t as typeof TILE).floor_plan.id === planId),
        trays: has.trays,
        walls: [],
        raised_floors: [],
        areas: has.areas,
        labels: [],
      })
    if (path.startsWith("/api/floor-plan-trays/")) return page([TRAY])
    if (path === "/api/device-fields/")
      return Promise.resolve({ location: true })
    if (path === "/api/locations/?picker=1") return page(LOCATIONS)
    if (path === "/api/rooms/?picker=1&site=s1") return page(ROOMS)
    if (path === "/api/sites/")
      return page([
        { id: "s1", name: "Plant", slug: "plant" },
        { id: "s2", name: "Depot", slug: "depot" },
      ])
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

describe("the trays offered", () => {
  /** The tray list, opened. */
  async function trays() {
    fireEvent.click(
      within(await waitFor(() => field("Tray"))).getByRole("combobox")
    )
    await screen.findByPlaceholderText("Search trays…")
    return () => screen.queryAllByRole("option").map((o) => o.textContent)
  }
  const inRoom = (room: string | null, location: string | null = "l1") =>
    ({
      ...AP,
      location: location && { id: location, name: "" },
      room: room && { id: room, name: "" },
    }) as unknown as Device
  const onTray = (id: string) => ({ ...TILE, mount: "tray", mount_tray: id })

  beforeEach(() => {
    tiles = [onTray("tr1")]
    onPlan.p1 = {
      location: "l1",
      trays: [TRAY, trayAt("tr2", "OH-2", 4), trayAt("tr3", "OH-3", 8)],
      areas: [area({ room: { id: "r1" } }, 0, 5)],
    }
  })

  it("are those of the room, all of them when asked", async () => {
    renderForm(inRoom("r1"))
    const names = await trays()
    await waitFor(() => expect(names()).toEqual(["OH-1", "OH-2"]))
    fireEvent.click(
      screen.getByRole("button", { name: "Show all trays on this plan" })
    )
    expect(names()).toEqual(["OH-1", "OH-2", "OH-3"])
    expect(screen.queryByRole("button", { name: /Show all trays/ })).toBeNull()
  })

  it("follow the room picked on the form", async () => {
    renderForm(inRoom(null))
    await waitFor(() =>
      expect(field("Room").textContent).not.toContain("Pick a site")
    )
    await pick("Room", "Server room")
    const names = await trays()
    expect(names()).toEqual(["OH-1", "OH-2"])
  })

  it("are all of the plan's when the room is not drawn", async () => {
    renderForm(inRoom("r2"))
    const names = await trays()
    expect(names()).toEqual(["OH-1", "OH-2", "OH-3"])
    expect(screen.queryByRole("button", { name: /Show all trays/ })).toBeNull()
  })

  it("are all of the plan's on a plan without rooms", async () => {
    onPlan.p1.areas = []
    onPlan.p1.location = null
    renderForm(inRoom("r1"))
    expect((await trays())()).toHaveLength(3)
  })

  it("say when the room has none, and keep the one it is on", async () => {
    onPlan.p1.areas = [area({ room: { id: "r1" } }, 9, 1)]
    renderForm(inRoom("r1"))
    expect(await screen.findByText("No trays in Server room.")).toBeTruthy()
    const names = await trays()
    expect(names()).toEqual(["OH-1"])
    fireEvent.click(
      screen.getByRole("button", { name: "Show all trays on this plan" })
    )
    expect(names()).toHaveLength(3)
  })

  it("keep the tray it is on when another room is picked", async () => {
    tiles = [onTray("tr3")]
    renderForm(inRoom("r1"))
    expect(await screen.findByText("OH-3 is not in Server room.")).toBeTruthy()
    // By distance from the device, the picked one where it falls.
    expect((await trays())()).toEqual(["OH-1", "OH-2", "OH-3"])
    fireEvent.click(screen.getByRole("option", { name: "OH-3" }))
    save()
    await waitFor(() => expect(writes().length).toBe(1))
    expect(writes()[0][0]).toBe("/api/devices/d1/")
  })

  it("start with the nearest one of the room", async () => {
    tiles = [{ ...TILE, y: 7.5 }]
    renderForm(inRoom("r1"))
    fireEvent.click(await screen.findByRole("button", { name: "Tray" }))
    await waitFor(() => expect(field("Tray").textContent).toContain("OH-2"))
  })

  it("are those of the location's part of a wider plan", async () => {
    onPlan.p1.location = null
    onPlan.p1.areas = [area({ location: { id: "l1" } }, 0, 3)]
    renderForm(inRoom(null))
    const names = await trays()
    await waitFor(() => expect(names()).toEqual(["OH-1"]))
  })

  it("say their plan when it is on several, and change that one", async () => {
    tiles = [
      onTray("tr1"),
      { ...TILE, id: "t2", floor_plan: { id: "p2", name: "Hall B" } },
    ]
    onPlan.p1.areas = []
    onPlan.p2 = {
      location: "l1",
      trays: [trayAt("tr9", "OH-9", 2)],
      areas: [],
    }
    const { onSaved } = renderForm(inRoom(null))
    const names = await trays()
    await waitFor(() =>
      expect(names()).toEqual([
        "OH-1Hall A",
        "OH-2Hall A",
        "OH-3Hall A",
        "OH-9Hall B",
      ])
    )
    fireEvent.click(screen.getByRole("option", { name: /OH-9/ }))
    save()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(writes()[0][0]).toBe("/api/floor-plans/p2/bulk/")
    expect(writes()[0][1].tiles.update[0]).toMatchObject({
      id: "t2",
      mount: "tray",
      mount_tray_id: "tr9",
    })
  })
})

describe("location and room", () => {
  const options = async (label: string) => {
    fireEvent.click(within(field(label)).getByRole("combobox"))
    await screen.findAllByRole("option")
    return screen.getAllByRole("option").map((o) => o.textContent)
  }

  it("stand after Site, with the site's own", async () => {
    renderForm()
    await waitFor(() =>
      expect(field("Location").textContent).toContain("Select")
    )
    const labels = [...document.querySelectorAll("label")].map(
      (l) => l.firstChild?.textContent
    )
    const at = labels.indexOf("Site")
    expect(labels.slice(at, at + 3)).toEqual(["Site", "Location", "Room"])
    expect(await options("Location")).toEqual([
      "No location",
      "Building 1",
      "Building 2",
    ])
  })

  it("are both filled by picking a room", async () => {
    const { onSaved } = renderForm()
    await pick("Room", /Store/)
    expect(field("Location").textContent).toContain("Building 2")
    save()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(writes()[0][1]).toMatchObject({ location_id: "l2", room_id: "r3" })
  })

  it("go when another site is picked, not when the same one is", async () => {
    renderForm({
      ...AP,
      location: { id: "l1", name: "" },
      room: { id: "r1", name: "" },
    } as unknown as Device)
    await waitFor(() =>
      expect(field("Room").textContent).toContain("Server room")
    )
    await pick("Site", "Plant")
    expect(field("Room").textContent).toContain("Server room")
    await pick("Site", "Depot")
    expect(field("Location").textContent).toContain("Select a location")
    expect(await options("Location")).toEqual(["No location", "Depot hall"])
  })

  it("put the location's floor plans first", async () => {
    plans = [
      { id: "p1", name: "Annex", kind: "plan", location_id: "l2" },
      { id: "p2", name: "Main", kind: "plan", location_id: "l1" },
      { id: "p3", name: "Site plan", kind: "plan", location_id: null },
    ]
    renderForm({
      ...AP,
      location: { id: "l1", name: "" },
    } as unknown as Device)
    tab("Room")
    await screen.findByText("Floor plan", { selector: "label" })
    expect(await options("Floor plan")).toEqual([
      "Not on a floor plan",
      "Main",
      "Annex",
      "Site plan",
    ])
  })

  it("can be set by who may not see floor plans", async () => {
    may.view = may.change = false
    const { onSaved } = renderForm()
    tab("Room")
    expect(
      await screen.findByText("You may not view floor plans.")
    ).toBeTruthy()
    await pick("Room", /Server room/)
    save()
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(writes().map(([p]) => p)).toEqual(["/api/devices/d1/"])
    expect(writes()[0][1]).toMatchObject({ location_id: "l1", room_id: "r1" })
    expect(
      apiMock.mock.calls.filter(([p]) => p.startsWith("/api/floor-plan"))
    ).toEqual([])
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
