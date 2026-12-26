// @vitest-environment jsdom
import { useState } from "react"
import type { ComponentProps, ReactNode } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { SpaceMap as SpaceMapData, SpaceMapCell } from "@/lib/api"
import { SpaceMap } from "./space-map"

const { apiMock, navMock, zoomMock, prefs } = vi.hoisted(() => {
  const values: Record<string, unknown> = {}
  return {
    apiMock: vi.fn<(path: string) => Promise<unknown>>(),
    navMock: vi.fn(),
    zoomMock: vi.fn<(zoom: string[]) => void>(),
    prefs: { values, setPref: vi.fn<(key: string, value: unknown) => void>() },
  }
})
vi.mock("@/lib/api", () => ({ api: apiMock }))
vi.mock("@/lib/use-user-prefs", () => ({ useUserPrefs: () => prefs }))
vi.mock("@tanstack/react-router", () => ({
  // A plain anchor that keeps every prop Radix's Slot merges in (role,
  // handlers, ref) so menu items and tooltips behave as in the app.
  Link: ({
    children,
    params,
    to: _to,
    ...rest
  }: {
    children?: ReactNode
    params?: { id: string }
    to?: string
  }) => (
    <a href={`/prefixes/${params?.id ?? ""}`} {...rest}>
      {children}
    </a>
  ),
  useNavigate: () => navMock,
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  globalThis.ResizeObserver = ResizeObserverStub
}
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false

function cell(over: Partial<SpaceMapCell> & { cidr: string }): SpaceMapCell {
  return {
    state: "free",
    used: false,
    exact: false,
    dirty: false,
    ip_count: 0,
    overlap_with: [],
    overlap_count: 0,
    used_fraction: 0,
    used_spans: [],
    range_count: 0,
    ranges: [],
    range_spans: [],
    ...over,
  }
}

function map(
  root: string,
  cells: SpaceMapCell[],
  prefixlen: number,
  context: SpaceMapData["context"] = null
): SpaceMapData {
  return {
    supported: true,
    root,
    context,
    subnet_details: null,
    next_available: [],
    rows: [
      {
        prefixlen,
        count: cells.length,
        free_count: cells.filter((c) => c.state === "free").length,
        partial_count: cells.filter((c) => c.state === "partial").length,
        dirty_count: 0,
        ranged_count: cells.filter((c) => c.range_count > 0).length,
        cells,
      },
    ],
  }
}

// The /18 overview row with the partly used /26, and what zooming into it
// returns: the /28 that is taken and its free siblings.
const overview = map(
  "10.196.192.0/18",
  [
    cell({ cidr: "10.196.238.64/26" }),
    cell({
      cidr: "10.196.238.128/26",
      state: "partial",
      used: true,
      overlap_with: ["10.196.238.128/28"],
      overlap_count: 1,
      used_fraction: 0.25,
      used_spans: [[0, 0.25, 1]],
      prefix_id: "p28",
    }),
    cell({
      cidr: "10.196.255.192/26",
      state: "partial",
      used: true,
      overlap_with: ["10.196.255.255/32"],
      overlap_count: 1,
      used_fraction: 1 / 64,
      used_spans: [[63 / 64, 1, 1]],
      prefix_id: "h1",
    }),
    cell({
      cidr: "10.196.200.0/26",
      state: "full",
      used: true,
      room: true,
      overlap_with: ["10.196.200.0/24"],
      overlap_count: 1,
      used_fraction: 1,
      used_spans: [[0, 1, 1]],
      prefix_id: "p24",
    }),
  ],
  26
)
const zoomed = map(
  "10.196.238.128/26",
  [
    cell({
      cidr: "10.196.238.128/28",
      state: "full",
      used: true,
      exact: true,
      overlap_with: ["10.196.238.128/28"],
      overlap_count: 1,
      used_fraction: 1,
      used_spans: [[0, 1, 1]],
      prefix_id: "p28",
    }),
    cell({ cidr: "10.196.238.144/28" }),
    cell({ cidr: "10.196.238.160/28" }),
    cell({ cidr: "10.196.238.176/28" }),
  ],
  28
)

function within(path: string): string | null {
  return new URLSearchParams(path.split("?")[1] ?? "").get("within")
}

type Extra = Partial<ComponentProps<typeof SpaceMap>> & {
  initialZoom?: string[]
}

// The prefix page keeps the zoom path in the URL; here it is plain state.
function Harness({ initialZoom = [], ...rest }: Extra) {
  const [zoom, setZoom] = useState<string[]>(initialZoom)
  return (
    <SpaceMap
      prefixId="p18"
      rootCidr="10.196.192.0/18"
      zoom={zoom}
      onZoomChange={(next) => {
        zoomMock(next)
        setZoom(next)
      }}
      {...rest}
    />
  )
}

function renderMap(rootCidr = "10.196.192.0/18", extra: Extra = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <Harness rootCidr={rootCidr} {...extra} />
    </QueryClientProvider>
  )
}

/** Radix menus open from the keyboard - Enter on the trigger. */
function openMenu(el: HTMLElement) {
  fireEvent.keyDown(el, { key: "Enter" })
}

describe("SpaceMap", () => {
  beforeEach(() => {
    prefs.values = {}
    navMock.mockReset()
    zoomMock.mockReset()
    apiMock.mockReset()
    apiMock.mockImplementation((path: string) => {
      const w = within(path)
      if (w === "10.196.238.128/26") return Promise.resolve(zoomed)
      if (w === "10.196.200.0/26")
        return Promise.resolve(
          map("10.196.200.0/26", [cell({ cidr: "10.196.200.0/27" })], 27, {
            id: "p24",
            cidr: "10.196.200.0/24",
          })
        )
      return Promise.resolve(overview)
    })
  })
  afterEach(cleanup)

  it("draws a partly used block with the used part where the child sits", async () => {
    renderMap()
    const block = await screen.findByRole("button", {
      name: /^10\.196\.238\.128\/26, Overlaps .* 25% used/,
    })
    const bar = block.querySelector<HTMLElement>("[data-slot=used-span]")
    expect(bar).not.toBeNull()
    expect(bar!.style.left).toBe("0%")
    expect(bar!.style.width).toBe("25%")
    expect(bar!.style.minWidth).toBe("3px")
    // A sliver at the end of a block hangs off the right edge, so its 3px
    // floor grows inward instead of being clipped.
    const tail = screen
      .getByRole("button", { name: /^10\.196\.255\.192\/26/ })
      .querySelector<HTMLElement>("[data-slot=used-span]")!
    expect(tail.style.right).toBe("0%")
    expect(tail.style.left).toBe("")
    // A fully used block has no split - it is solid.
    const full = screen.getByRole("button", { name: /^10\.196\.200\.0\/26/ })
    expect(full.querySelector("[data-slot=used-span]")).toBeNull()
  })

  it("zooms into a partly used block on click instead of opening the child", async () => {
    renderMap()
    fireEvent.click(
      await screen.findByRole("button", { name: /^10\.196\.238\.128\/26/ })
    )
    await waitFor(() =>
      expect(within(apiMock.mock.calls.at(-1)![0])).toBe("10.196.238.128/26")
    )
    expect(navMock).not.toHaveBeenCalled()
    // The taken /28 and its free siblings are now cells.
    const taken = await screen.findByRole("button", {
      name: /^10\.196\.238\.128\/28, Prefix/,
    })
    expect(
      screen.getByRole("button", { name: /^10\.196\.238\.144\/28, Available/ })
    ).toBeTruthy()
    // The /28 itself opens from its menu, and can be zoomed further.
    openMenu(taken)
    const open = await screen.findByRole("menuitem", {
      name: /Open 10\.196\.238\.128\/28/,
    })
    expect(open.getAttribute("href")).toBe("/prefixes/p28")
    expect(
      screen.getByRole("menuitem", { name: /Zoom into 10\.196\.238\.128\/28/ })
    ).toBeTruthy()
  })

  it("zooms back out from the trail", async () => {
    renderMap()
    fireEvent.click(
      await screen.findByRole("button", { name: /^10\.196\.238\.128\/26/ })
    )
    fireEvent.click(await screen.findByRole("button", { name: "Zoom out" }))
    await screen.findByRole("button", { name: /^10\.196\.238\.128\/26/ })
    expect(within(apiMock.mock.calls.at(-1)![0])).toBeNull()
    expect(screen.queryByRole("button", { name: "Zoom out" })).toBeNull()
  })

  it("keeps focus in the map after a keyboard zoom", async () => {
    renderMap()
    const block = await screen.findByRole("button", {
      name: /^10\.196\.238\.128\/26/,
    })
    block.focus()
    fireEvent.click(block)
    await screen.findByRole("button", { name: /^10\.196\.238\.144\/28/ })
    expect(document.activeElement).toBe(
      screen.getByRole("region", { name: "Space map of 10.196.238.128/26" })
    )
  })

  it("offers open and zoom on a block inside a child prefix, and registers IPs there", async () => {
    renderMap()
    const inside = await screen.findByRole("button", {
      name: /^10\.196\.200\.0\/26, Available in 10\.196\.200\.0\/24/,
    })
    openMenu(inside)
    const open = await screen.findByRole("menuitem", {
      name: /Open 10\.196\.200\.0\/24/,
    })
    expect(open.getAttribute("href")).toBe("/prefixes/p24")
    fireEvent.click(
      screen.getByRole("menuitem", { name: /Zoom into 10\.196\.200\.0\/26/ })
    )
    // The trail names the prefix the view sits in.
    const holder = await screen.findByRole("link", { name: "10.196.200.0/24" })
    expect(holder.getAttribute("href")).toBe("/prefixes/p24")
    // A free cell in there registers its IP under that prefix, not the /18.
    openMenu(
      await screen.findByRole("button", { name: /^10\.196\.200\.0\/27/ })
    )
    fireEvent.click(
      await screen.findByRole("menuitem", { name: /Register an IP here/ })
    )
    expect(navMock).toHaveBeenCalledWith({
      to: "/ips/new",
      search: { address: "10.196.200.0", prefix: "p24" },
    })
  })

  it("asks for the depth the user set", async () => {
    prefs.values = { space_map_v4_max: 29, space_map_v6_max: 64 }
    renderMap()
    await screen.findByRole("button", { name: /^10\.196\.238\.128\/26/ })
    const q = new URLSearchParams(apiMock.mock.calls[0][0].split("?")[1])
    expect(q.get("v4_max")).toBe("29")
    expect(q.get("v6_max")).toBe("64")
  })

  it("zooms into a partly used IPv6 block the same way", async () => {
    apiMock.mockImplementation((path: string) =>
      Promise.resolve(
        within(path) === "2001:db8:0:100::/56"
          ? map(
              "2001:db8:0:100::/56",
              [cell({ cidr: "2001:db8:0:100::/60" })],
              60
            )
          : map(
              "2001:db8::/48",
              [
                cell({
                  cidr: "2001:db8:0:100::/56",
                  state: "partial",
                  used: true,
                  overlap_with: ["2001:db8:0:140::/64"],
                  overlap_count: 1,
                  used_fraction: 1 / 256,
                  used_spans: [[0.25, 0.25390625, 1]],
                  prefix_id: "v6",
                }),
              ],
              56
            )
      )
    )
    renderMap("2001:db8::/48")
    const block = await screen.findByRole("button", {
      name: /^2001:db8:0:100::\/56, Overlaps .* <1% used/,
    })
    fireEvent.click(block)
    await screen.findByRole("button", { name: /^2001:db8:0:100::\/60/ })
    expect(within(apiMock.mock.calls.at(-1)![0])).toBe("2001:db8:0:100::/56")
  })

  it("reports each zoom as a path and restores a zoomed view from one", async () => {
    renderMap()
    fireEvent.click(
      await screen.findByRole("button", { name: /^10\.196\.238\.128\/26/ })
    )
    expect(zoomMock).toHaveBeenLastCalledWith(["10.196.238.128/26"])
    cleanup()
    apiMock.mockClear()
    // A reload (or Back) hands the same path in: the zoomed view, no clicks.
    renderMap("10.196.192.0/18", { initialZoom: ["10.196.238.128/26"] })
    await screen.findByRole("button", { name: /^10\.196\.238\.144\/28/ })
    expect(within(apiMock.mock.calls[0][0])).toBe("10.196.238.128/26")
    expect(screen.getByRole("button", { name: "Zoom out" })).toBeTruthy()
  })

  it("asks for the rows only - the details live on the Overview", async () => {
    renderMap()
    await screen.findByRole("button", { name: /^10\.196\.238\.128\/26/ })
    const q = new URLSearchParams(apiMock.mock.calls[0][0].split("?")[1])
    expect(q.get("details")).toBe("0")
  })

  it("zooms a free block on click when the user can't add to it", async () => {
    renderMap("10.196.192.0/18", { canAddPrefix: false, canAddIp: false })
    fireEvent.click(
      await screen.findByRole("button", {
        name: /^10\.196\.238\.64\/26, Available/,
      })
    )
    expect(zoomMock).toHaveBeenLastCalledWith(["10.196.238.64/26"])
    expect(screen.queryByRole("menuitem")).toBeNull()
  })

  it("sends the create forms back to the map", async () => {
    const maps = apiMock.getMockImplementation()!
    apiMock.mockImplementation((path) =>
      path.includes("space-map")
        ? maps(path)
        : Promise.resolve({
            id: "p18",
            site: { id: "north" },
            role: { id: "lab" },
          })
    )
    renderMap("10.196.192.0/18", { returnTo: "/prefixes/p18?tab=map" })
    openMenu(
      await screen.findByRole("button", { name: /^10\.196\.238\.64\/26/ })
    )
    fireEvent.click(await screen.findByRole("menuitem", { name: /New prefix/ }))
    await waitFor(() => expect(navMock).toHaveBeenCalled())
    expect(navMock).toHaveBeenCalledWith({
      to: "/prefixes/new",
      search: {
        cidr: "10.196.238.64/26",
        vrf: undefined,
        site: "north",
        location: undefined,
        role: "lab",
        from: "/prefixes/p18?tab=map",
      },
    })
  })

  it("marks an IP range in a free block and names it", async () => {
    apiMock.mockImplementation(() =>
      Promise.resolve(
        map(
          "10.196.192.0/18",
          [
            cell({
              cidr: "10.196.196.0/26",
              range_count: 1,
              ranges: ["10.196.196.10–50"],
              range_spans: [[10 / 64, 51 / 64, 1]],
            }),
          ],
          26
        )
      )
    )
    renderMap()
    const block = await screen.findByRole("button", {
      name: "10.196.196.0/26, Available · range 10.196.196.10–50",
    })
    const strip = block.querySelector<HTMLElement>("[data-slot=range-span]")!
    expect(strip.style.left).toBe(`${(10 / 64) * 100}%`)
    expect(screen.getByText(/1 with an IP range/)).toBeTruthy()
  })

  it("draws a span that holds free gaps fainter than a solid one", async () => {
    apiMock.mockImplementation(() =>
      Promise.resolve(
        map(
          "11.0.0.0/8",
          [
            cell({
              cidr: "11.0.0.0/9",
              state: "partial",
              used: true,
              overlap_with: ["11.0.0.0/24"],
              overlap_count: 45,
              used_fraction: 0.0008,
              used_spans: [
                [0, 0.0625, 0.001],
                [0.5, 0.5001, 1],
              ],
              prefix_id: "x",
            }),
          ],
          9
        )
      )
    )
    renderMap("11.0.0.0/8")
    const block = await screen.findByRole("button", { name: /^11\.0\.0\.0\/9/ })
    const [gappy, solid] = block.querySelectorAll<HTMLElement>(
      "[data-slot=used-span]"
    )
    expect(Number(gappy.style.opacity)).toBeLessThan(
      Number(solid.style.opacity)
    )
    // Both run the cell's full height.
    expect(gappy.classList.contains("inset-y-0")).toBe(true)
  })

  it("lines every row up under the blocks it splits in the aligned layout", async () => {
    prefs.values = { space_map_layout: "aligned" }
    renderMap()
    const block = await screen.findByRole("button", {
      name: /^10\.196\.238\.128\/26/,
    })
    const row = block.parentElement!
    expect(row.style.gridTemplateColumns).toBe("repeat(4, minmax(0, 1fr))")
    fireEvent.click(screen.getByRole("button", { name: "Grid" }))
    expect(prefs.setPref).toHaveBeenCalledWith("space_map_layout", "grid")
  })

  it("names each label once, on a band, and carries its colour down", async () => {
    const data = map(
      "10.20.0.0/18",
      [
        cell({
          cidr: "10.20.0.0/20",
          state: "full",
          used: true,
          overlap_with: ["10.20.0.0/19"],
          prefix_id: "it",
          label: "it",
          role: "r1",
          taken: false,
          inner_spans: [[0.0625, 0.125, 1]],
          role_spans: [[0.0625, 0.125, "r2"]],
        }),
        cell({
          cidr: "10.20.16.0/20",
          state: "full",
          used: true,
          overlap_with: ["10.20.0.0/19"],
          prefix_id: "it",
          label: "it",
          role: "r1",
          taken: false,
          room: true,
        }),
        cell({ cidr: "10.20.32.0/20" }),
        cell({ cidr: "10.20.48.0/20" }),
      ],
      20
    )
    data.roles = {
      r1: { id: "r1", name: "IT", color: "#2563eb" },
      r2: { id: "r2", name: "Management", color: "#fde047" },
    }
    data.labels = {
      it: {
        cidr: "10.20.0.0/19",
        role: "r1",
        description: "Offices",
        prefixes: 1,
        empty: false,
      },
      m: {
        cidr: "10.20.1.0/24",
        role: "r2",
        description: "",
        prefixes: 0,
        empty: true,
      },
    }
    apiMock.mockResolvedValue(data)
    prefs.values = { space_map_layout: "aligned", space_map_names: true }
    vi.stubGlobal(
      "ResizeObserver",
      class extends ResizeObserverStub {
        constructor(done: (e: { contentRect: { width: number } }[]) => void) {
          super()
          done([{ contentRect: { width: 1000 } }])
        }
      }
    )
    renderMap("10.20.0.0/18")
    vi.unstubAllGlobals()
    const it_ = await screen.findByRole("button", {
      name: "10.20.0.0/19, IT, Offices, 1 prefix inside",
    })
    const nested = screen.getByRole("button", {
      name: "10.20.1.0/24, Management, Nothing in it yet",
    })
    const line = (el: HTMLElement) =>
      el.querySelector<HTMLElement>("[data-slot=role-line]")!.style
    // The nested label sits a line below, its line over its own part only.
    expect(nested.style.top).not.toBe(it_.style.top)
    expect(line(it_).width).toBe("499px")
    expect(parseFloat(line(nested).width)).toBeCloseTo(1000 / 64 - 1)
    expect(nested.textContent).toContain("Management")
    // Under it, the role is a line on the cell, and what is taken is filled.
    const below = screen.getByRole("button", {
      name: /^10\.20\.0\.0\/20, IT, Offices, Overlaps/,
    })
    expect(below.dataset.kind).toBe("overlaps")
    expect(below.querySelectorAll("[data-slot=role-line]")).toHaveLength(2)
    expect(below.querySelectorAll("[data-slot=used-span]")).toHaveLength(1)
    // Room is available, inside a label as outside every prefix.
    screen.getByRole("button", {
      name: /^10\.20\.16\.0\/20.*Available in 10\.20\.0\.0\/19/,
    })
    screen.getByRole("button", { name: "10.20.32.0/20, Available" })
  })

  it("offers no prefix in reserved space, and names a role once", async () => {
    const data = map(
      "10.20.0.0/18",
      [
        cell({
          cidr: "10.20.0.0/19",
          state: "partial",
          used: true,
          role_spans: [
            [0, 0.1, "r1"],
            [0.2, 0.3, "r1"],
            [0.4, 0.5, "r2"],
          ],
        }),
        cell({ cidr: "10.20.32.0/19", closed: "reserved" }),
      ],
      19
    )
    data.reserved = true
    data.roles = {
      r1: { id: "r1", name: "IT", color: "" },
      r2: { id: "r2", name: "OT", color: "" },
    }
    apiMock.mockResolvedValue(data)
    renderMap("10.20.0.0/18")
    const free = await screen.findByRole("button", {
      name: "10.20.32.0/19, Reserved",
    })
    fireEvent.focus(screen.getByRole("button", { name: /^10\.20\.0\.0\/19/ }))
    const tip = (await screen.findAllByText("Holds"))[0]
    expect(tip.textContent).toBe("HoldsITOT")
    fireEvent.keyDown(free, { key: "Enter" })
    await screen.findByRole("menuitem", { name: /Register an IP/ })
    expect(screen.queryByRole("menuitem", { name: /New prefix/ })).toBeNull()
  })

  it("zooms out of a prefix one bit at a time and outlines it", async () => {
    const out = vi.fn()
    const back = vi.fn()
    const pick = vi.fn()
    renderMap("10.196.192.0/18", {
      lead: [],
      onZoomOut: out,
      levels: [
        { cidr: "10.196.192.0/18", current: true, onSelect: pick },
        {
          cidr: "10.196.238.128/28",
          current: false,
          label: "this prefix",
          onSelect: back,
        },
      ],
      focus: { cidr: "10.196.238.128/28", onSelect: back },
    })
    // Its block on this map holds it: a dashed outline to follow down.
    const holder = await screen.findByRole("button", {
      name: /^10\.196\.238\.128\/26/,
    })
    expect(holder.className).toContain("outline-dashed")
    fireEvent.click(screen.getByRole("button", { name: "Zoom out" }))
    expect(out).toHaveBeenCalledOnce()
    openMenu(screen.getByRole("button", { name: "Zoom to a size" }))
    fireEvent.click(
      await screen.findByRole("menuitem", { name: /this prefix/ })
    )
    expect(back).toHaveBeenCalledOnce()
  })

  it("loads the row past the window on request, as a strip", async () => {
    const deep = {
      ...overview,
      more: null,
      rows: [
        ...overview.rows,
        {
          prefixlen: 27,
          count: 512,
          free_count: 511,
          partial_count: 0,
          dirty_count: 0,
          ranged_count: 0,
          cells: [],
          runs: [
            [0, 9, "free", false, false, null],
            [10, 10, "full", false, false, "10.196.193.64/27"],
            [11, 511, "free", false, false, null],
          ],
          available_count: 511,
          filled: [[10, 10, null, null, true]],
        },
      ],
    }
    apiMock.mockImplementation((path: string) =>
      Promise.resolve(
        path.includes("deeper=1")
          ? deep
          : { ...overview, more: { prefixlen: 27, count: 512 } }
      )
    )
    renderMap()
    fireEvent.click(
      await screen.findByRole("button", { name: "Show /27 (512)" })
    )
    const strip = await screen.findByRole("group", { name: /^\/27 subnets/ })
    expect(apiMock.mock.calls.some(([u]) => u.includes("deeper=1"))).toBe(true)
    // Only the used stretch is drawn; the rest is the strip's free green.
    expect(strip.querySelectorAll("[data-slot=run]")).toHaveLength(1)
    expect(screen.queryByRole("button", { name: /^Show \// })).toBeNull()
    // Keyboard: the last /27, then Enter zooms in to the /19 holding it.
    fireEvent.keyDown(strip, { key: "End" })
    expect(screen.getByText("10.196.255.224/27")).toBeTruthy()
    fireEvent.keyDown(strip, { key: "Enter" })
    expect(zoomMock).toHaveBeenLastCalledWith(["10.196.224.0/19"])
  })

  it("goes back to the prefix from its own outlined block", async () => {
    const back = vi.fn()
    renderMap("10.196.192.0/18", {
      initialZoom: ["10.196.238.128/26"],
      focus: { cidr: "10.196.238.128/28", onSelect: back },
    })
    const own = await screen.findByRole("button", {
      name: /^10\.196\.238\.128\/28/,
    })
    expect(own.className).toContain("outline-primary")
    expect(own.className).not.toContain("outline-dashed")
    openMenu(own)
    fireEvent.click(
      await screen.findByRole("menuitem", {
        name: /Back to 10\.196\.238\.128\/28/,
      })
    )
    expect(back).toHaveBeenCalledOnce()
    expect(navMock).not.toHaveBeenCalled()
  })

  it("lists only what is on the map in its legend", async () => {
    renderMap()
    const legend = await screen.findByLabelText("Legend")
    await waitFor(() =>
      expect(legend.textContent).toBe("AvailableOverlaps a prefix")
    )
    cleanup()
    const data = map(
      "10.0.0.0/23",
      [
        cell({ cidr: "10.0.0.0/24", closed: "reserved" }),
        cell({ cidr: "10.0.1.0/24", closed: "hidden", state: "full" }),
      ],
      24
    )
    apiMock.mockResolvedValue(data)
    renderMap("10.0.0.0/23")
    await waitFor(() =>
      expect(screen.getByLabelText("Legend").textContent).toBe(
        "Unavailable"
      )
    )
  })

  it("outlines the prefix a chip sits in while it has focus", async () => {
    renderMap()
    const inside = await screen.findByRole("button", {
      name: /^10\.196\.200\.0\/26/,
    })
    const region = screen.getByRole("region", { name: /^Space map/ })
    const rule = region.querySelector("style")!
    fireEvent.focus(inside)
    expect(rule.textContent).toContain('[data-prefix="p24"]')
    fireEvent.blur(inside)
    expect(rule.textContent).toBe("")
  })

  it("names prefixes without a role too, no wider than they are", async () => {
    const data = map("10.0.0.0/22", [cell({ cidr: "10.0.0.0/23" })], 23)
    data.plain = [
      { id: "a", cidr: "10.0.0.0/23", description: "Servers" },
      { id: "b", cidr: "10.0.2.0/30", description: "" },
    ]
    apiMock.mockResolvedValue(data)
    data.roles = { r: { id: "r", name: "IT", color: "" } }
    data.labels = {
      it: {
        cidr: "10.0.3.0/24",
        role: "r",
        description: "Offices",
        prefixes: 0,
        empty: true,
      },
    }
    prefs.values = { space_map_layout: "aligned" }
    vi.stubGlobal(
      "ResizeObserver",
      class extends ResizeObserverStub {
        constructor(done: (e: { contentRect: { width: number } }[]) => void) {
          super()
          done([{ contentRect: { width: 1000 } }])
        }
      }
    )
    const first = renderMap("10.0.0.0/22")
    // Only the main roles until asked for more.
    await screen.findByRole("button", { name: /^10\.0\.3\.0\/24, IT/ })
    expect(screen.queryByRole("button", { name: /Servers/ })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Show more names" }))
    expect(prefs.setPref).toHaveBeenCalledWith("space_map_names", true)
    first.unmount()
    prefs.values = { space_map_layout: "aligned", space_map_names: true }
    renderMap("10.0.0.0/22")
    vi.unstubAllGlobals()
    const servers = await screen.findByRole("button", {
      name: "10.0.0.0/23, Servers, Prefix",
    })
    // Its own half of the map, not on to the next name.
    expect(parseFloat(servers.style.width)).toBeLessThanOrEqual(500)
    expect(parseFloat(servers.style.width)).toBeGreaterThan(490)
    screen.getByRole("button", { name: "10.0.2.0/30, Prefix" })
  })

  it("names a prefix over its address in the grid", async () => {
    const cells = Array.from({ length: 8 }, (_, i) =>
      cell({ cidr: `10.0.${i}.0/24` })
    )
    cells[1] = cell({
      cidr: "10.0.1.0/24",
      state: "full",
      used: true,
      exact: true,
      overlap_with: ["10.0.1.0/24"],
      prefix_id: "s",
      name: "Servers",
    })
    cells[2] = { ...cells[1], cidr: "10.0.2.0/24", prefix_id: "m", name: "" }
    cells[2] = { ...cells[2], label: "m", role: "r" }
    const data = map("10.0.0.0/21", cells, 24)
    data.roles = { r: { id: "r", name: "Management", color: "#7c3aed" } }
    data.labels = {
      m: {
        cidr: "10.0.2.0/24",
        role: "r",
        description: "Switches",
        prefixes: 0,
        empty: true,
      },
    }
    apiMock.mockResolvedValue(data)
    prefs.values = {}
    renderMap("10.0.0.0/21")
    const servers = await screen.findByRole("button", { name: /^10\.0\.1\.0/ })
    expect(servers.textContent).toBe("Servers10.0.1.0/24")
    expect(
      screen.getByRole("button", { name: /^10\.0\.2\.0/ }).textContent
    ).toBe("Management · Switches10.0.2.0/24")
    expect(
      screen.getByRole("button", { name: /^10\.0\.3\.0/ }).textContent
    ).toBe("10.0.3.0/24")
  })
})
