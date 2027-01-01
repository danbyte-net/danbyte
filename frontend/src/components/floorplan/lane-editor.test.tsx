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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import { ApiError } from "@/lib/api"

import { LaneEditorDialog, TypeLanesDialog } from "./lane-editor"

// A tray's lanes over the plan: cables go to another bundle or lane by drag
// or from the list, every edit can be undone, Save is one PUT.

const { apiMock, success, info } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  success: vi.fn(),
  info: vi.fn(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("sonner", () => ({ toast: { success, info, error: vi.fn() } }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useBlocker: () => ({ status: "idle" }),
  useNavigate: () => vi.fn(),
  useSearch: () => ({}),
  useRouterState: ({ select }: { select: (s: object) => unknown }) =>
    select({ location: { search: {}, pathname: "/" } }),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ canDo: () => true, siteSeparation: false }),
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
  ResizeObserverStub
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false
Element.prototype.setPointerCapture = () => {}
Element.prototype.releasePointerCapture = () => {}

const copper = Array.from({ length: 6 }, (_, i) => `c${i + 1}`)
const lane = (id: string, name: string, over: object) => ({
  id,
  name,
  width_mm: null,
  takes: [],
  tag: null,
  lay: "side",
  bundle_size: 24,
  divider: false,
  optional: false,
  bundles: [],
  ...over,
})
const tray = (id: string, x: number, cables: string[]) => ({
  id,
  name: id.toUpperCase(),
  points: [
    [x, 0],
    [x + 4, 0],
  ],
  color: "",
  width_mm: 200,
  side_height_mm: 80,
  reversed: false,
  from: x ? "oh-1" : null,
  lane_set: "s",
  lanes: [],
  cables,
  updated_at: "2026-01-01T00:00:00Z",
})
const RUN = {
  tray: "oh-1",
  lane_set: "s",
  lane_sets: [
    {
      id: "s",
      name: "OH-1",
      tray_count: 2,
      placed: [],
      lanes: [
        lane("p", "Power", { takes: ["power"] }),
        lane("d", "Data", { takes: ["others"], lay: "round", bundle_size: 4 }),
      ],
    },
  ],
  trays: [
    tray("oh-1", 0, [...copper, "p1", "hidden-1"]),
    tray("oh-2", 4, copper.slice(0, 3)),
  ],
  hidden_tray_count: 0,
  cables: [...copper, "p1", "hidden-1"].map((id) => ({
    id,
    hidden: id === "hidden-1",
    kind: id === "p1" ? "power" : "copper",
    diameter_mm: 6,
    tags: [],
    label: id.startsWith("hidden") ? "" : id.toUpperCase(),
    color: "#2563eb",
    type: "cat6a",
    from: "SW-1",
    to: "PANEL-1",
  })),
  version: "v1",
}

const TYPE = {
  id: "t1",
  name: "Overhead basket 300",
  width_mm: 300,
  side_height_mm: 60,
  lanes: [lane("l1", "Mains", {}), lane("l2", "Fibre", {})],
}

const onClose = vi.fn()
const onSaved = vi.fn()
async function open(canEdit = true) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <LaneEditorDialog
        tray="oh-1"
        planId="plan"
        canEdit={canEdit}
        onClose={onClose}
        onSaved={onSaved}
      />
    </QueryClientProvider>
  )
  await screen.findByRole("heading", { name: "Lanes of OH-1" })
}
const view = () => screen.getByRole("group", { name: "OH-1 from its end" })
const circle = (id: string) =>
  view().querySelector(`[data-cable="${id}"]`) as SVGCircleElement
const middle = (el: Element) => ({
  clientX: Number(el.getAttribute("cx")),
  clientY: Number(el.getAttribute("cy")),
})
const drag = (from: Element, to: { clientX: number; clientY: number }) => {
  fireEvent.pointerDown(from, { ...middle(from), button: 0 })
  fireEvent.pointerMove(view(), to)
  fireEvent.pointerUp(view(), to)
}
const chooseLane = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${name}`) }))
const puts = () =>
  apiMock.mock.calls
    .filter(([, init]) => init?.method === "PUT")
    .map(([path, init]) => ({ path, body: JSON.parse(String(init?.body)) }))
const press = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name }))

beforeEach(() => {
  apiMock.mockImplementation((path, init) =>
    Promise.resolve(
      path.startsWith("/api/floor-plan-trays/")
        ? init?.method === "PUT"
          ? {
              ...RUN,
              changed: 2,
              trays: RUN.trays.map((t) => ({
                ...t,
                updated_at: "2026-01-02T00:00:00Z",
              })),
            }
          : RUN
        : path.startsWith("/api/tray-types/")
          ? init?.method === "POST"
            ? { id: "new", name: "Basket" }
            : { count: 1, next: null, previous: null, results: [TYPE] }
          : { count: 0, next: null, previous: null, results: [] }
    )
  )
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("the lane editor", () => {
  it("lists a lane's cables by bundle and names none that are hidden", async () => {
    await open()
    chooseLane("Data")
    expect(screen.getByText("7 cables in Data")).toBeTruthy()
    expect(screen.getByRole("region", { name: "Bundle 1" })).toBeTruthy()
    expect(
      within(screen.getByRole("region", { name: "Bundle 2" })).getByText(
        "Cable you may not view"
      )
    ).toBeTruthy()
  })

  it("moves a cable to another bundle by drag, and saves once", async () => {
    await open()
    const second = view().querySelector('[data-strap="2"]') as Element
    drag(circle("c1"), middle(second))
    expect(
      within(screen.getByRole("region", { name: "Bundle 2" })).getByText("C1")
    ).toBeTruthy()
    expect(screen.getByText("Changes 2 trays")).toBeTruthy()
    press("Save")
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    const [put] = puts()
    expect(puts()).toHaveLength(1)
    expect(put.path).toBe("/api/floor-plan-trays/oh-1/run/")
    expect(put.body.version).toBe("v1")
    expect(put.body.placed).toEqual([
      {
        cable: "c1",
        tray: null,
        lane: "d",
        bundle: put.body.lanes[1].bundles[1].id,
      },
    ])
    expect(onSaved.mock.calls[0][0][0]).toEqual({
      id: "oh-1",
      was: "2026-01-01T00:00:00Z",
      now: "2026-01-02T00:00:00Z",
    })
  })

  it("moves the picked ones from the list, and gives them back", async () => {
    await open()
    chooseLane("Data")
    fireEvent.click(screen.getByRole("checkbox", { name: /C1/ }))
    fireEvent.click(screen.getByRole("checkbox", { name: /C2/ }))
    expect(screen.getByText("2 chosen")).toBeTruthy()
    const menu = (name: string) => {
      fireEvent.keyDown(screen.getByRole("button", { name: "Move to…" }), {
        key: "Enter",
      })
      fireEvent.click(screen.getByRole("menuitem", { name }))
    }
    menu("Power")
    expect(screen.getByText("3 cables in Power")).toBeTruthy()
    expect(screen.getAllByText("By hand")).toHaveLength(2)
    fireEvent.click(screen.getByRole("checkbox", { name: /C1/ }))
    fireEvent.click(screen.getByRole("checkbox", { name: /C2/ }))
    menu("Automatic")
    expect(screen.getByText("1 cable in Power")).toBeTruthy()
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Save" }).disabled
    ).toBe(true)
  })

  it("leaves a hidden cable where it lies", async () => {
    await open()
    drag(circle("hidden-1"), middle(circle("p1")))
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Undo" }).disabled
    ).toBe(true)
  })

  it("drags a border as one step and undoes it", async () => {
    await open()
    const grip = view().querySelector('[data-grip="1"]') as Element
    fireEvent.pointerDown(grip, { clientX: 400, clientY: 20, button: 0 })
    for (const clientX of [380, 350, 300])
      fireEvent.pointerMove(view(), { clientX, clientY: 20 })
    fireEvent.pointerUp(view(), { clientX: 300, clientY: 20 })
    const wide = () =>
      Number(screen.getByLabelText<HTMLInputElement>("Lane width (mm)").value)
    expect(wide()).toBeLessThan(90)
    press("Undo")
    expect(wide()).toBe(100)
  })

  it("adds a lane only on the tray in view", async () => {
    await open()
    press("Only this tray")
    press("Add lane")
    press("Save")
    await waitFor(() => expect(puts()).toHaveLength(1))
    const { body } = puts()[0]
    expect(body.lanes.map((l: { optional: boolean }) => l.optional)).toContain(
      true
    )
    expect(body.trays[0].lanes).toHaveLength(3)
    expect(body.trays[1].lanes).toHaveLength(0)
  })

  it("lights up the trays a change goes to", async () => {
    await open()
    const reached = () =>
      [...document.querySelectorAll("[data-run-tray][data-reached]")]
        .map((el) => el.getAttribute("data-run-tray"))
        .sort()
    expect(reached()).toEqual(["oh-1", "oh-2"])
    press("Only this tray")
    expect(reached()).toEqual(["oh-1"])
    press("From here on")
    expect(reached()).toEqual(["oh-1", "oh-2"])
    press("OH-2")
    expect(reached()).toEqual(["oh-2"])
  })

  it("names a bundle", async () => {
    await open()
    chooseLane("Data")
    const box = screen.getByLabelText("Name of bundle 1")
    fireEvent.change(box, { target: { value: "Uplinks" } })
    fireEvent.blur(box)
    expect(screen.getByRole("region", { name: "Uplinks" })).toBeTruthy()
  })

  it("says so when somebody else changed the run", async () => {
    await open()
    press("Add lane")
    apiMock.mockRejectedValueOnce(new ApiError(409, { detail: "x" }, "x"))
    press("Save")
    await screen.findByText("These trays were changed since you opened them.")
    expect(screen.getByRole("button", { name: "Load them again" })).toBeTruthy()
  })

  it("explains the choices with pictures", async () => {
    await open()
    const field = screen.getByRole("group", { name: "Cables lie" })
    fireEvent.pointerEnter(
      within(field).getByRole("button", { name: "More information" }),
      { pointerType: "mouse" }
    )
    const text = await screen.findByText("In a pile, not tied.")
    expect(
      text.closest("[data-slot=hover-card-content]")?.querySelectorAll("svg")
    ).toHaveLength(3)
  })

  const startFrom = async (name: string) => {
    fireEvent.keyDown(screen.getByRole("button", { name: "Start from" }), {
      key: "Enter",
    })
    fireEvent.click(await screen.findByRole("menuitem", { name }))
  }

  it("starts from the lanes of a tray type", async () => {
    await open()
    await startFrom("Overhead basket 300")
    expect(screen.getByRole("button", { name: /^Mains/ })).toBeTruthy()
    expect(screen.getByRole("button", { name: /^Fibre/ })).toBeTruthy()
    press("Save")
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    const [put] = puts()
    expect(put.body.lanes.map((l: { name: string }) => l.name)).toEqual([
      "Mains",
      "Fibre",
    ])
  })

  it("saves the lanes of a tray as a tray type, without its cables", async () => {
    await open()
    await startFrom("Save as tray type…")
    const dialog = await screen.findByRole("dialog", {
      name: "Save as tray type",
    })
    fireEvent.change(within(dialog).getByLabelText(/^Name/), {
      target: { value: "Basket" },
    })
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }))
    await waitFor(() => expect(success).toHaveBeenCalledWith("Created Basket"))
    const post = apiMock.mock.calls.find(
      ([path, init]) =>
        path.startsWith("/api/tray-types/") && init?.method === "POST"
    )
    const body = JSON.parse(String(post?.[1]?.body))
    expect(body).toMatchObject({
      name: "Basket",
      width_mm: 200,
      side_height_mm: 80,
    })
    expect(
      body.lanes.map((l: { name: string; bundles: unknown[] }) => [
        l.name,
        l.bundles,
      ])
    ).toEqual([
      ["Power", []],
      ["Data", []],
    ])
    expect(puts()).toHaveLength(0)
  })

  it("edits the lanes of a tray type without writing anything", async () => {
    const onDone = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TypeLanesDialog
          shape={{ lanes: [], width_mm: null, side_height_mm: null }}
          onClose={onClose}
          onDone={onDone}
        />
      </QueryClientProvider>
    )
    press("Add lane")
    press("Done")
    expect(onDone).toHaveBeenCalledTimes(1)
    expect(onDone.mock.calls[0][0].lanes.length).toBeGreaterThan(0)
    expect(onClose).toHaveBeenCalled()
    expect(apiMock.mock.calls.filter(([, init]) => init?.method)).toHaveLength(
      0
    )
  })

  it("only shows the lanes to who may not change trays", async () => {
    await open(false)
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull()
    expect(screen.queryByRole("button", { name: "Add lane" })).toBeNull()
    drag(circle("c1"), middle(circle("p1")))
    chooseLane("Power")
    expect(screen.getByText("1 cable in Power")).toBeTruthy()
  })
})
