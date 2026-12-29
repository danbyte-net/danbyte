// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { FloorPlanLiveState, FloorPlanTile, Rack } from "@/lib/api"
import {
  DEFAULT_POPOVER_FIELDS,
  POPOVER_FIELDS,
  TilePopover,
  fieldsForTile,
  formatCells,
  shownCard,
} from "./tile-popover"

// A cabinet tile's popover: the cabinet it links to, and - where a rack's
// shows how many units it uses - how many devices and rails it carries.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@tanstack/react-router", () => ({
  createLink: (component: unknown) => component,
  Link: ({
    children,
    to,
    search,
    className,
  }: {
    children: React.ReactNode
    to: string
    search?: Record<string, string>
    className?: string
  }) => (
    <a
      className={className}
      href={`${to}${search ? `?${new URLSearchParams(search).toString()}` : ""}`}
    >
      {children}
    </a>
  ),
}))

beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockImplementation(() => new Promise(() => undefined))
})
afterEach(cleanup)

const tile = (patch: Partial<FloorPlanTile> = {}): FloorPlanTile =>
  ({
    id: "t1",
    x: 2,
    y: 2,
    width: 1,
    height: 1,
    orientation: 0,
    tile_type: null,
    role_type: null,
    label: "",
    color: "",
    status: "",
    link_kind: "cabinet",
    linked: { kind: "cabinet", id: "c1", name: "K1", route: "/cabinets/c1" },
    ...patch,
  }) as FloorPlanTile

const cabinetLive: FloorPlanLiveState["tiles"][string] = {
  kind: "cabinet",
  device_count: 5,
  rail_count: 2,
  check: "down",
}

function open(
  t: FloorPlanTile,
  fields: string[],
  live: FloorPlanLiveState["tiles"][string] = cabinetLive,
  rack?: Rack | null
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TilePopover
        target={{ tile: t, x: 10, y: 10, pinned: true }}
        live={live}
        planRack={rack}
        fields={fields}
        onOpenChange={() => undefined}
        renderLinked={(x) => <a href={x.linked!.route}>Open cabinet</a>}
      />
    </QueryClientProvider>
  )
  const dialog = screen.getByRole("dialog")
  return Object.fromEntries(
    [...dialog.querySelectorAll("dl > div")].map((row) => [
      row.querySelector("dt")!.textContent,
      row.querySelector("dd")!,
    ])
  )
}

describe("fieldsForTile", () => {
  it("reads a cabinet's devices and rails where a rack reads its units", () => {
    expect(fieldsForTile(["name", "utilization", "size"], tile())).toEqual([
      "name",
      "device_count",
      "rail_count",
      "size",
    ])
  })

  it("keeps a key the list names on its own in its own place", () => {
    expect(
      fieldsForTile(["utilization", "name", "device_count"], tile())
    ).toEqual(["rail_count", "name", "device_count"])
  })

  it("leaves other tiles' lists alone", () => {
    const rack = tile({
      link_kind: "rack",
      linked: { kind: "rack", id: "r1", name: "R1", route: "/racks/r1" },
    })
    const fields = ["name", "utilization"]
    expect(fieldsForTile(fields, rack)).toBe(fields)
  })
})

describe("TilePopover on a cabinet tile", () => {
  it("shows the cabinet, its devices and rails by default", () => {
    const rows = open(tile(), DEFAULT_POPOVER_FIELDS)
    expect(rows.Name.textContent).toBe("K1")
    expect(
      within(rows.Linked).getByRole("link", { name: "Open cabinet" })
    ).toBeTruthy()
    expect(rows.Devices.textContent).toBe("5")
    expect(rows.Rails.textContent).toBe("2")
    expect(rows.Utilization).toBeUndefined()
  })

  it("names the monitoring state and which way the door faces", () => {
    const rows = open(tile({ orientation: 90 }), ["check", "orientation"])
    expect(rows.Monitoring.textContent.toLowerCase()).toContain("down")
    expect(rows.Facing.textContent).toContain("right")
    cleanup()
    // Facing up is still worth saying for a cabinet: it has a front.
    expect(open(tile(), ["orientation"]).Facing.textContent).toContain("up")
  })

  it("reads the linked cabinet's detail for the object rows", async () => {
    apiMock.mockImplementation((path: string) =>
      path === "/api/cabinets/c1/"
        ? Promise.resolve({
            id: "c1",
            numid: 7,
            description: "Line 3 control",
          })
        : new Promise(() => undefined)
    )
    open(tile(), ["linked_numid", "linked_description"])
    expect(await screen.findByText("#7")).toBeTruthy()
    expect(screen.getByText("Line 3 control")).toBeTruthy()
    expect(apiMock).toHaveBeenCalledWith("/api/custom-fields/?model=cabinet")
  })
})

describe("TilePopover on a rack tile", () => {
  const rackTile = tile({
    link_kind: "rack",
    linked: { kind: "rack", id: "r1", name: "A01", route: "/racks/r1" },
  })
  const rackLive = (
    power: { available_w: number; allocated_w: number; maximum_w: number },
    used_units = 21
  ): FloorPlanLiveState["tiles"][string] => ({
    kind: "rack",
    used_units,
    u_height: 42,
    power,
    total_weight_kg: 0,
    max_weight_kg: null,
    device_count: 3,
    check: null,
  })

  it("reads power as demand over supply, as the rack page does", () => {
    // It read allocated over nameplate until 0.17.
    const rows = open(
      rackTile,
      ["utilization", "power"],
      rackLive({ available_w: 3_600, allocated_w: 1_200, maximum_w: 2_000 }, 40)
    )
    expect(rows.Power.textContent).toBe("1.2 kW / 3.6 kW")
    expect(rows.Utilization.textContent).toBe("40/42U · 95%")
    // 95.2 %: past the critical line, on the racks' shared scale.
    expect(
      rows.Utilization.querySelector("[data-level]")?.getAttribute("data-level")
    ).toBe("critical")
  })

  it("reads cooling as heat over capacity (#434), off by default", () => {
    expect(POPOVER_FIELDS.cooling.label).toBe("Cooling")
    expect(DEFAULT_POPOVER_FIELDS).not.toContain("cooling")
    const live = (cooling: {
      available_w: number
      heat_allocated_w: number
      heat_maximum_w: number
    }) => ({
      ...rackLive({ available_w: 0, allocated_w: 0, maximum_w: 0 }),
      cooling: {
        ...cooling,
        supply: cooling.available_w > 0 ? ("budget" as const) : null,
        mismatched: 0,
      },
    })
    const rows = open(
      rackTile,
      ["cooling"],
      live({ available_w: 10_000, heat_allocated_w: 3_200, heat_maximum_w: 0 })
    )
    expect(rows.Cooling.textContent).toBe("3.2 kW / 10 kW")
    cleanup()
    // Nothing to say: no row.
    const none = open(
      rackTile,
      ["name", "cooling"],
      live({ available_w: 0, heat_allocated_w: 0, heat_maximum_w: 0 })
    )
    expect(none.Cooling).toBeUndefined()
  })

  it("says No feed, and skips a rack with no power at all", () => {
    const rows = open(
      rackTile,
      ["power"],
      rackLive({ available_w: 0, allocated_w: 0, maximum_w: 900 })
    )
    expect(rows.Power.textContent).toBe("900 Wnameplate · No feed")
    cleanup()
    const none = open(
      rackTile,
      ["name", "power"],
      rackLive({ available_w: 0, allocated_w: 0, maximum_w: 0 })
    )
    expect(none.Power).toBeUndefined()
  })

  // #247: the plan's racks carry their ports; the Ports field reads them.
  const row = (connected: number, total: number, reserved = 0) => ({
    total,
    connected,
    reserved,
    free: total - connected - reserved,
    marked: 0,
  })
  const planRack = (patch: Partial<Rack>) =>
    ({ id: "r1", name: "A01", ...patch }) as Rack

  it("offers Ports, off by default", () => {
    expect(POPOVER_FIELDS.ports.label).toBe("Ports")
    expect(DEFAULT_POPOVER_FIELDS).not.toContain("ports")
  })

  it("reads a rack's ports and panel ports, each opening Port utilization", () => {
    const rows = open(
      rackTile,
      ["ports"],
      rackLive({ available_w: 0, allocated_w: 0, maximum_w: 0 }),
      planRack({ ports: row(70, 114, 4), panel_ports: row(20, 24) })
    )
    const links = within(rows.Ports).getAllByRole("link")
    expect(links.map((a) => a.textContent)).toEqual([
      "74 / 114",
      "20 / 24Panel",
    ])
    for (const a of links)
      expect(a.getAttribute("href")).toBe("/port-utilization?rack=r1")
    // On the racks' shared scale: 83 % of the panel is in use.
    expect(
      links[1].querySelector("[data-level]")?.getAttribute("data-level")
    ).toBe("warn")
  })

  it("leaves out what a rack does not have, and racks the plan has not loaded", () => {
    const live = rackLive({ available_w: 0, allocated_w: 0, maximum_w: 0 })
    const only = open(
      rackTile,
      ["ports"],
      live,
      planRack({ ports: row(3, 15), panel_ports: row(0, 0) })
    )
    expect(within(only.Ports).getAllByRole("link")).toHaveLength(1)
    cleanup()
    expect(
      open(rackTile, ["name", "ports"], live, planRack({ ports: row(0, 0) }))
        .Ports
    ).toBeUndefined()
    cleanup()
    expect(
      open(rackTile, ["name", "ports"], live, undefined).Ports
    ).toBeUndefined()
    cleanup()
    // A cabinet tile has no rack to read.
    expect(open(tile(), ["name", "ports"]).Ports).toBeUndefined()
  })
})

describe("TilePopover on a cooling source tile (#434)", () => {
  const sourceTile = tile({
    link_kind: "coolingsource",
    linked: {
      kind: "coolingsource",
      id: "cs1",
      name: "CRAH-1",
      route: "/cooling-sources/cs1",
    },
  })

  it("reads the source's load where a rack reads its units", () => {
    expect(fieldsForTile(["name", "utilization"], sourceTile)).toEqual([
      "name",
      "source_load",
    ])
  })

  it("shows heat against the source's rating, from its detail", async () => {
    apiMock.mockImplementation((path: string) =>
      path === "/api/cooling-sources/cs1/"
        ? Promise.resolve({
            id: "cs1",
            type_display: "CRAH",
            capacity: {
              available_w: 10_000,
              heat_allocated_w: 9_600,
              heat_maximum_w: 0,
              racks: 2,
            },
          })
        : new Promise(() => undefined)
    )
    open(sourceTile, DEFAULT_POPOVER_FIELDS)
    const figure = await screen.findByText("9.6 kW / 10 kW")
    expect(screen.getByText("CRAH")).toBeTruthy()
    // 96 %: past the critical line, on the racks' shared scale.
    expect(
      figure.parentElement
        ?.querySelector("[data-level]")
        ?.getAttribute("data-level")
    ).toBe("critical")
  })
})

describe("formatCells", () => {
  it("rounds a free plan's fractions to two decimals", () => {
    expect(formatCells(586.1320000000001)).toBe("586.13")
    expect(formatCells(1.5)).toBe("1.5")
    expect(formatCells(4)).toBe("4")
    expect(formatCells(0.005)).toBe("0.01")
    expect(formatCells(-0.001)).toBe("0")
  })

  it("writes a tile's position and size that way", () => {
    const rows = open(tile({ x: 586.1320000000001, y: 12.3456 }), [
      "position",
      "size",
    ])
    expect(rows.Position.textContent).toBe("586.13, 12.35")
    expect(rows.Size.textContent).toBe("1×1")
  })
})

describe("TilePopover on a device tile", () => {
  const deviceTile = tile({
    link_kind: "device",
    linked: { kind: "device", id: "d1", name: "SW1", route: "/devices/d1" },
  })

  function openDevice(onOpenChange: (open: boolean) => void = () => undefined) {
    apiMock.mockImplementation((path: string) => {
      if (path === "/api/devices/d1/")
        return Promise.resolve({ id: "d1", device_type: { id: "dt1" } })
      if (path.startsWith("/api/devices/d1/interfaces/"))
        return Promise.resolve({ count: 0, next: null, results: [] })
      if (path === "/api/device-types/dt1/")
        return Promise.resolve({
          front_image: "/media/front.png",
          rear_image: "/media/rear.png",
          image_ports: null,
        })
      if (path.startsWith("/api/custom-fields/"))
        return Promise.resolve({ count: 0, next: null, results: [] })
      return new Promise(() => undefined)
    })
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <TilePopover
          target={{ tile: deviceTile, x: 10, y: 10, pinned: true }}
          fields={["position", "faceplate"]}
          onOpenChange={onOpenChange}
          renderActions={() => <button type="button">Details</button>}
        />
      </QueryClientProvider>
    )
  }

  it("scrolls its rows within the viewport, the actions outside them", async () => {
    openDevice()
    const img = await screen.findByAltText("front of the device")
    const pop = screen.getByRole("dialog")
    expect(pop.className).toContain(
      "max-h-(--radix-popover-content-available-height)"
    )
    const body = pop.querySelector('[data-part="popover-body"]')!
    expect(body.className).toContain("overflow-y-auto")
    expect(body.contains(img)).toBe(true)
    expect(body.contains(screen.getByText("Details"))).toBe(false)
  })

  it("opens the faceplate large on a click, with Front and Rear", async () => {
    openDevice()
    fireEvent.click(await screen.findByAltText("front of the device"))
    const viewer = await screen.findByRole("dialog", { name: "SW1" })
    expect(
      within(viewer).getByAltText("front of the device").className
    ).toContain("max-h-[75dvh]")
    fireEvent.click(within(viewer).getByText("rear"))
    expect(within(viewer).getByAltText("rear of the device")).toBeTruthy()
  })

  it("opens the large view from its button, keeping the popover", async () => {
    const onOpenChange = vi.fn()
    openDevice(onOpenChange)
    await screen.findByAltText("front of the device")
    fireEvent.click(screen.getByRole("button", { name: "View larger" }))
    const viewer = await screen.findByRole("dialog", { name: "SW1" })
    fireEvent.pointerDown(viewer)
    fireEvent.click(within(viewer).getByText("rear"))
    expect(onOpenChange).not.toHaveBeenCalledWith(false)
  })
})

describe("when the card shows", () => {
  const hover = {
    tile: { id: "a" } as FloorPlanTile,
    x: 1,
    y: 1,
    pinned: false,
  }
  it("on hover while viewing, not over a tile whose panel is open", () => {
    expect(shownCard(hover, false)).toBe(hover)
    expect(shownCard(hover, false, "b")).toBe(hover)
    expect(shownCard(hover, false, "a")).toBeNull()
  })
  it("never on hover while editing", () => {
    expect(shownCard(hover, true)).toBeNull()
  })
  it("always when it was asked for", () => {
    const pinned = { ...hover, pinned: true }
    expect(shownCard(pinned, true, "a")).toBe(pinned)
  })
})
