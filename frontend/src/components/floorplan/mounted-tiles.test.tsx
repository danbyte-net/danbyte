// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { FloorPlan, FloorPlanPlaceable, FloorPlanTile } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"

import { remountedTileIds, routesTouched } from "./cable-reroute"
import { FloorCanvas } from "./floor-canvas"
import { mountOnLabel } from "./mount-offer"
import { MountingFields } from "./mounting-fields"
import { traySideDeg, wallFacing } from "./mounting"
import { linkedTile, placementRects } from "./placement"
import { planSvg } from "./plan-svg"
import { structureLists, structureOf } from "./structure"
import type { TrayRow, WallRow } from "./structure"
import { droppedOnTray, useMountOffer } from "./use-mount-offer"
import { usePlanEditState } from "./use-plan-edit-state"
import type { EditTile } from "./use-plan-edit-state"
import { useStructureEdits } from "./use-structure-edits"
import { useTileEdits } from "./use-tile-edits"

const { apiMock, toastMock } = vi.hoisted(() => ({
  apiMock: vi.fn(() => new Promise<unknown>(() => undefined)),
  toastMock: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("sonner", () => ({ toast: toastMock }))

afterEach(cleanup)
beforeEach(() => {
  apiMock.mockClear()
  toastMock.error.mockClear()
  toastMock.info.mockClear()
})

const plan = {
  id: "p1",
  name: "Hall",
  grid_width: 20,
  grid_height: 12,
  cell_mm: 600,
  ceiling_mm: 3000,
  background_image: null,
  background_opacity: 60,
  state: {},
  layout_mode: "grid",
} as unknown as FloorPlan

const row = (
  id: string,
  over: Partial<FloorPlanPlaceable> = {}
): FloorPlanPlaceable => ({
  kind: "device",
  id,
  name: id,
  rank: 0,
  room: null,
  location: null,
  status: null,
  role: { id: "role1", name: "Access point", color: "#0ea5e9" },
  photo: null,
  placed_count: 0,
  placed_on: [],
  ...over,
})
const at = (x: number, y: number) => ({ x, y, width: 1, height: 1 })

const tray = (id: string, name: string, y: number): TrayRow =>
  ({
    id,
    name,
    level: "overhead",
    width_mm: 300,
    elevation_mm: 2600,
    points: [
      [0, y],
      [20, y],
    ],
    cables: [],
    created_at: "",
    updated_at: "2026-12-01T10:00:00Z",
  }) as unknown as TrayRow
const WALL = {
  id: "w1",
  label: "",
  points: [
    [0, 9],
    [20, 9],
  ],
  height_mm: null,
  thickness_mm: null,
  color: "",
  openings: [],
  created_at: "",
  updated_at: "2026-12-01T10:00:00Z",
} as unknown as WallRow

// A rack at 5,5; access points over it, by the wall and by the first tray.
const server = [
  linkedTile(row("r1", { kind: "rack" }), at(5, 5), "rack", "icon"),
  linkedTile(row("d1"), at(5, 6), "ap1", "icon"),
  linkedTile(row("d2"), at(8, 8), "ap2", "icon"),
  linkedTile(row("d3"), at(10, 3), "ap3", "icon"),
]
const structure = structureOf(
  [WALL],
  [tray("tr1", "Hall A", 2.5), tray("tr2", "Hall B", 10.5)],
  []
)

function setup(tiles = server, p: FloorPlan = plan) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderHook(
    () => {
      const ed = usePlanEditState("p1", tiles, NONE, structure)
      const edits = useTileEdits({ id: "p1", plan: p, ed })
      const s = useStructureEdits({
        id: "p1",
        plan: p,
        ed,
        onVersion: edits.rebaseVersion,
      })
      const mount = useMountOffer({ draft: ed.draft, plan: p, enabled: true })
      return { ed, edits, s, mount }
    },
    {
      wrapper: ({ children }) => (
        <QueryClientProvider client={qc}>{children}</QueryClientProvider>
      ),
    }
  )
}
const NONE: never[] = []
type R = ReturnType<typeof setup>["result"]
const get = (r: R, id: string) => r.current.ed.tiles.find((t) => t.id === id)!

describe("mounting tiles in the editor", () => {
  it("hangs several at once, a rack left standing, as one undo step", async () => {
    const { result } = setup()
    await act(async () =>
      result.current.edits.setMounting(["rack", "ap1", "ap2"], {
        mount: "ceiling",
      })
    )
    expect(get(result, "ap1").mount).toBe("ceiling")
    expect(get(result, "ap2").mount).toBe("ceiling")
    expect(get(result, "rack").mount ?? "floor").toBe("floor")
    await act(async () =>
      result.current.edits.setMounting(["ap1", "ap2"], { mount_drop_mm: 500 })
    )
    expect(get(result, "ap2").mount_drop_mm).toBe(500)
    await act(async () => void result.current.ed.draft.undo())
    await act(async () => void result.current.ed.draft.undo())
    expect(result.current.ed.isDirty).toBe(false)
  })

  it("may hang over a rack, and cannot come down onto it", async () => {
    const { result } = setup()
    const { edits } = result.current
    await act(async () => edits.changeTileGuarded("ap1", { x: 5, y: 5 }))
    expect(get(result, "ap1")).toMatchObject({ x: 5, y: 6 })
    await act(async () =>
      result.current.edits.setMounting(["ap1"], { mount: "ceiling" })
    )
    await act(async () =>
      result.current.edits.changeTileGuarded("ap1", { x: 5, y: 5 })
    )
    expect(get(result, "ap1")).toMatchObject({ x: 5, y: 5 })
    toastMock.error.mockClear()
    await act(async () =>
      result.current.edits.setMounting(["ap1"], { mount: "floor" })
    )
    expect(get(result, "ap1").mount).toBe("ceiling")
    expect(toastMock.error).toHaveBeenCalledTimes(1)
  })

  it("turns its front away from the wall it hangs on", async () => {
    const { result } = setup()
    await act(async () =>
      result.current.edits.setMounting(["ap2"], { mount: "wall" })
    )
    // Above the wall on the plan: away from it is up.
    expect(get(result, "ap2")).toMatchObject({ mount: "wall", orientation: 0 })
    expect(wallFacing({ ...at(8, 9) }, [WALL], plan)).toBe(180)
    expect(wallFacing({ ...at(8, 2) }, [WALL], plan)).toBeNull()
  })

  it("goes to the tray, and sends what the server takes", async () => {
    const { result } = setup()
    await act(async () =>
      result.current.edits.setMounting(["ap3"], {
        mount: "tray",
        mount_tray: "tr2",
      })
    )
    expect(get(result, "ap3")).toMatchObject({
      mount: "tray",
      mount_tray: "tr2",
      y: 10,
    })
    await act(async () =>
      result.current.edits.setMounting(["ap3"], { mount_side: "left" })
    )
    await act(async () => result.current.edits.save.mutate())
    const call = (apiMock.mock.calls as unknown[][]).find((c) =>
      String((c[1] as RequestInit | undefined)?.body).includes("mount_side")
    )
    const body = JSON.parse(String((call![1] as RequestInit).body))
    expect(body.tiles.update).toEqual([
      expect.objectContaining({
        id: "ap3",
        mount: "tray",
        mount_tray_id: "tr2",
        mount_side: "left",
        mount_drop_mm: null,
        mount_tilt: 0,
      }),
    ])
  })
})

describe("a tray and what hangs on it", () => {
  const onTray = async () => {
    const h = setup()
    await act(async () =>
      h.result.current.edits.setMounting(["ap3"], { mount: "tray" })
    )
    expect(get(h.result, "ap3")).toMatchObject({ mount_tray: "tr1", y: 2 })
    return h.result
  }

  it("move together, as one undo step", async () => {
    const result = await onTray()
    await act(async () =>
      result.current.s.patchTray("tr1", {
        points: [
          [0, 4.5],
          [20, 4.5],
        ],
      })
    )
    expect(get(result, "ap3")).toMatchObject({ mount_tray: "tr1", y: 4 })
    await act(async () => void result.current.ed.draft.undo())
    expect(get(result, "ap3").y).toBe(2)
    const { trays } = structureLists(result.current.ed.structure)
    expect(trays[0].points[0][1]).toBe(2.5)
  })

  it("hangs from the ceiling at the same height once the tray is gone", async () => {
    const result = await onTray()
    await act(async () => result.current.s.deleteTray("tr1"))
    expect(get(result, "ap3")).toMatchObject({
      mount: "ceiling",
      mount_drop_mm: 400,
      mount_tray: null,
    })
    expect(toastMock.info).toHaveBeenCalledWith(
      "1 device on it now hangs from the ceiling at the same height."
    )
  })

  it("keeps a dragged device on its line, in the same step", async () => {
    const result = await onTray()
    await act(async () =>
      result.current.edits.changeTileGuarded("ap3", { x: 14, y: 6 })
    )
    expect(get(result, "ap3")).toMatchObject({ x: 14, y: 2, mount: "tray" })
    await act(async () => void result.current.ed.draft.undo())
    expect(get(result, "ap3")).toMatchObject({ x: 10, y: 2 })
  })
})

describe("the offer after a drop on a tray", () => {
  it("names the tray, and leaves racks and other drops alone", async () => {
    const { result } = setup()
    await act(async () =>
      result.current.edits.changeTileGuarded("ap3", { x: 11, y: 5 })
    )
    expect(result.current.mount.offer).toBeNull()
    await act(async () =>
      result.current.edits.changeTileGuarded("ap3", { x: 11, y: 2 })
    )
    expect(result.current.mount.offer).toEqual({
      tileIds: ["ap3"],
      tray: { id: "tr1", name: "Hall A" },
    })
    await act(async () =>
      result.current.edits.changeTileGuarded("rack", { x: 3, y: 2 })
    )
    expect(result.current.mount.offer).toBeNull()
  })

  it("does not say tray twice", () => {
    expect(mountOnLabel("Hall A")).toBe("Mount on tray Hall A")
    expect(mountOnLabel("Tray 1", 3)).toBe("Mount 3 on Tray 1")
  })

  it("skips one that was hung another way in that step", async () => {
    const before = [{ ...server[3], x: 10, y: 8 }] as EditTile[]
    const after = [
      { ...server[3], x: 10, y: 2, mount: "ceiling" },
    ] as EditTile[]
    const { trays } = structureLists(structure)
    expect(droppedOnTray(before, after, trays)).toBeNull()
  })
})

describe("placing", () => {
  const hanging = row("d9", {
    role: {
      id: "role1",
      name: "Access point",
      color: "#0ea5e9",
      default_mount: "ceiling",
    },
  })
  it("hangs a device whose role says so, over what stands there", async () => {
    expect(linkedTile(hanging, at(1, 1), "n", "icon").mount).toBe("ceiling")
    expect(linkedTile(row("d8"), at(1, 1), "n", "icon").mount).toBeUndefined()
    const rects = placementRects([hanging], [5.5, 5.5], plan, server)
    expect(rects[0]).toMatchObject({ x: 5, y: 5 })
    const standing = placementRects([row("d8")], [5.5, 5.5], plan, server)
    expect(standing[0]).not.toMatchObject({ x: 5, y: 5 })
  })
})

describe("cables of a device hung another way", () => {
  it("are offered a new route", async () => {
    const hung = { ...server[1], mount: "ceiling", mount_drop_mm: 500 }
    const after = [server[0], hung as FloorPlanTile]
    const ids = remountedTileIds(server.slice(0, 2), after)
    expect([...ids]).toEqual(["ap1"])
    const end = (tile: string, x: number, y: number) => ({ tile, at: [x, y] })
    const path = {
      id: "c1",
      path: {
        tray_order: [],
        legs: [{ from: end("rack", 5.5, 5.5), to: end("ap1", 5.5, 6.5) }],
      },
    }
    const touched = (r?: ReadonlySet<string>) =>
      routesTouched([path] as never, after, new Set(), new Set(), r)
    expect(touched(ids)).toEqual(["c1"])
    expect(touched()).toEqual([])
  })
})

describe("the Mounting fields", () => {
  const target = {
    ceilingMm: 3000,
    trays: structureLists(structure).trays,
    areas: [],
  }
  const show = (tiles: FloorPlanTile[]) => {
    const onChange = vi.fn()
    render(
      <TooltipProvider>
        <MountingFields tiles={tiles} target={target} onChange={onChange} />
      </TooltipProvider>
    )
    return onChange
  }

  it("shows only what the mounting has, and the height it gives", async () => {
    const onChange = show([
      { ...server[1], mount: "ceiling", mount_drop_mm: 500 },
    ])
    expect(screen.getByText("2500 mm")).toBeTruthy()
    expect(screen.queryByLabelText("Height (mm)")).toBeNull()
    // No pole through the floor.
    fireEvent.change(screen.getByLabelText("Drop (mm)"), {
      target: { value: "9000" },
    })
    expect(onChange).toHaveBeenLastCalledWith(["ap1"], { mount_drop_mm: 3000 })
    fireEvent.click(screen.getByRole("button", { name: "Wall" }))
    expect(onChange).toHaveBeenLastCalledWith(["ap1"], { mount: "wall" })
  })

  it("says so where several differ, and is absent for a rack", async () => {
    show([
      { ...server[1], mount: "ceiling", mount_drop_mm: 500 },
      { ...server[2], mount: "ceiling" },
    ])
    expect(screen.getByLabelText("Drop (mm)").getAttribute("placeholder")).toBe(
      "Several"
    )
    cleanup()
    show([server[0]])
    expect(screen.queryByText("Mounting")).toBeNull()
  })

  it("names a tray's sides by the way they face", async () => {
    const [t] = target.trays
    // Drawn left to right: its left side is up the plan.
    expect(traySideDeg(t, [4, 2.5])).toEqual({ left: 0, right: 180 })
  })
})

describe("how the plan shows them", () => {
  const hung = [
    { ...server[1], x: 5, y: 5, mount: "ceiling" },
    server[0],
  ] as FloorPlanTile[]

  it("draws over what stands there, and leaves the rest as it was", async () => {
    const { container } = render(
      <TooltipProvider>
        <FloorCanvas
          plan={plan}
          tiles={hung}
          selectedId={null}
          editable={false}
          showGrid
          armed={null}
          colorBy="type"
          onSelect={() => {}}
        />
      </TooltipProvider>
    )
    const ids = [...container.querySelectorAll("[data-tile]")].map((g) =>
      g.getAttribute("data-tile")
    )
    expect(ids).toEqual(["rack", "ap1"])
    expect(container.querySelectorAll("[data-mount]")).toHaveLength(1)
  })

  it("prints the same way", async () => {
    const svg = planSvg({ plan, tiles: hung })
    expect(svg.match(/mount-rim/g)).toHaveLength(1)
    const rack = svg.indexOf(">r1<")
    expect(rack).toBeGreaterThan(-1)
    expect(svg.indexOf("mount-rim")).toBeGreaterThan(rack)
    expect(planSvg({ plan, tiles: server })).not.toContain("mount-rim")
  })
})
