// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { FloorPlan } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { setBlanksShown } from "@/lib/blanks-pref"
import {
  CABLE_SHAPE_DEFAULT,
  setCableShape,
  setCableWaysFill,
  setCableWaysMode,
} from "@/lib/cable-ways-pref"
import { setPluggablesMode } from "@/lib/pluggables-pref"
import { setPortLabelsShown } from "@/lib/port-labels-pref"
import { shareRoomQuality } from "@/lib/room-quality"
import { setStacksMode } from "@/lib/stacks-pref"

import { DisplayMenu } from "./display-menu"
import { usePlanViewPrefs } from "./use-plan-view-prefs"
import type { PlanViewPrefs } from "./use-plan-view-prefs"

// The Display menu: Color by, then three tabs with what the present view
// draws. A choice is saved with the plan for an editor (that key only), a
// row that waits for another is greyed, and Reset takes this view's.

const me = vi.hoisted(() => ({ faceplatePortLabels: "label" }))
vi.mock("@/lib/use-me", () => ({ useMe: () => me }))
const toast = vi.hoisted(() => ({ success: vi.fn() }))
vi.mock("sonner", () => ({ toast }))

Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false
if (!("ResizeObserver" in globalThis)) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
}

beforeEach(() => {
  localStorage.clear()
  me.faceplatePortLabels = "label"
  setPortLabelsShown(true)
  setPluggablesMode("show")
  setBlanksShown(true)
  setStacksMode("show")
  setCableShape(CABLE_SHAPE_DEFAULT)
  setCableWaysMode("show")
  setCableWaysFill(false)
  toast.success.mockClear()
})
afterEach(cleanup)

let prefs: PlanViewPrefs

function Harness({
  view3d,
  state,
  canEdit,
  save,
}: {
  view3d: boolean
  state: Record<string, unknown>
  canEdit: boolean
  save: (v: unknown) => void
}) {
  prefs = usePlanViewPrefs({
    id: "p1",
    plan: PLANS.get(state) ?? plan(state),
    canEdit,
    saveDefaults: save,
  })
  return (
    <TooltipProvider delayDuration={0}>
      <DisplayMenu view3d={view3d} prefs={prefs} />
    </TooltipProvider>
  )
}

const PLANS = new Map<object, FloorPlan>()
function plan(state: Record<string, unknown>): FloorPlan {
  const p = { id: "p1", state } as unknown as FloorPlan
  PLANS.set(state, p)
  return p
}

function open(
  view3d = false,
  { state = {}, canEdit = true }: Partial<Parameters<typeof Harness>[0]> = {}
) {
  const save = vi.fn()
  const view = render(
    <Harness view3d={view3d} state={state} canEdit={canEdit} save={save} />
  )
  fireEvent.click(screen.getByRole("button", { name: /Display/ }))
  return { save, view, state }
}

const go = (tab: string) =>
  fireEvent.click(
    within(screen.getByRole("navigation")).getByRole("button", { name: tab })
  )

function choose(label: string, option: string) {
  fireEvent.keyDown(screen.getByRole("combobox", { name: label }), {
    key: "Enter",
  })
  fireEvent.click(screen.getByRole("option", { name: option }))
}

const toggle = (label: string) =>
  fireEvent.click(screen.getByRole("switch", { name: label }))

const isOn = (label: string) =>
  screen.getByRole("switch", { name: label }).getAttribute("aria-checked") ===
  "true"

const labels = () =>
  [
    ...screen
      .getByRole("dialog", { name: "Display" })
      .querySelectorAll('section [data-slot="display-row"] label'),
  ].map((l) => l.textContent)

describe("what each view lists", () => {
  it("2D: Objects, Cables and Plan", () => {
    open()
    expect(screen.getByRole("combobox", { name: "Color by" })).toBeTruthy()
    expect(labels()).toEqual([
      "Object size",
      "Detail",
      "Direction line",
      "Tile icons",
      "Icons when zoomed out",
      "Callouts",
      "Fit labels to tiles",
      "Photos",
      "Photo outlines",
    ])
    go("Cables")
    expect(labels()).toEqual([
      "Cable trays",
      "Cables between objects",
      "Color cables by",
      "Cable labels",
      "Bundle parallel runs",
    ])
    go("Plan")
    expect(labels()).toEqual([
      "Room and area names",
      "Zone labels",
      "Camera cones",
      "Camera coverage",
      "Racks block view",
      "Muted background",
    ])
  })

  it("3D: Racks, Cables and Room", () => {
    open(true)
    expect(screen.getByRole("combobox", { name: "Color by" })).toBeTruthy()
    expect(labels()).toEqual([
      "Cabinets",
      "Object names",
      "Icons at the names",
      "Callouts",
      "Device names",
      "Names beside the devices",
      "Port labels",
      "U numbers",
      "Pluggables",
      "Ports",
      "Blank panels",
      "Airflow",
    ])
    go("Cables")
    expect(labels()).toEqual([
      "Cables",
      "Shape",
      "Thickness",
      "Draw as",
      "Cables in racks",
      "Stack cables",
      "Lids",
      "Cable manager fill",
    ])
    go("Room")
    expect(labels()).toEqual([
      "Walls",
      "Ceiling",
      "Lift raised floor",
      "Room and area names",
      "Labels",
      "Zone labels",
      "Camera cones",
      "Racks block view",
      "Muted background",
      "3D quality",
    ])
  })

  it("leaves Port labels out while the installation has them off", () => {
    me.faceplatePortLabels = ""
    setPortLabelsShown(false)
    open(true)
    expect(labels()).not.toContain("Port labels")
    // And what isn't shown doesn't count as changed.
    expect(resetButton().disabled).toBe(true)
  })

  it("opens on the tab open last, in either view", () => {
    const { view } = open()
    go("Plan")
    view.unmount()
    open(true)
    expect(screen.getByRole("region", { name: "Room" })).toBeTruthy()
  })
})

describe("each setting saves its own key", () => {
  // [tab, label, default, key]
  const SWITCHES_2D: [string, string, boolean, string][] = [
    ["Objects", "Tile icons", true, "tile_icons"],
    ["Objects", "Icons when zoomed out", true, "icon_tiles"],
    ["Objects", "Fit labels to tiles", false, "label_fit"],
    ["Objects", "Photos", false, "show_photos"],
    ["Objects", "Photo outlines", false, "show_photo_outlines"],
    ["Cables", "Cable trays", true, "show_trays"],
    ["Cables", "Cables between objects", false, "show_cable_links"],
    ["Plan", "Zone labels", true, "show_zone_labels"],
    ["Plan", "Camera cones", true, "show_fov"],
    ["Plan", "Camera coverage", false, "show_fov_coverage"],
    ["Plan", "Racks block view", false, "fov_racks_block"],
    ["Plan", "Muted background", true, "mute_background"],
  ]
  const SWITCHES_3D: typeof SWITCHES_2D = [
    ["Racks", "Icons at the names", true, "icon_tiles"],
    ["Racks", "U numbers", false, "show_3d_u"],
    ["Racks", "Airflow", false, "show_3d_airflow"],
    ["Cables", "Cables", true, "show_3d_cables"],
    ["Room", "Walls", true, "show_3d_walls"],
    ["Room", "Ceiling", false, "show_3d_ceiling"],
    ["Room", "Lift raised floor", false, "show_3d_floor_peek"],
    ["Room", "Room and area names", true, "show_3d_area_names"],
    ["Room", "Labels", true, "show_3d_labels"],
    ["Room", "Zone labels", true, "show_zone_labels"],
    ["Room", "Camera cones", true, "show_fov"],
    ["Room", "Racks block view", false, "fov_racks_block"],
    ["Room", "Muted background", true, "mute_background"],
  ]
  it.each([
    ...SWITCHES_2D.map((r) => [false, ...r] as const),
    ...SWITCHES_3D.map((r) => [true, ...r] as const),
  ])("3D %s, %s > %s", (view3d, tab, label, base, key) => {
    const { save } = open(view3d)
    go(tab)
    expect(isOn(label)).toBe(base)
    toggle(label)
    expect(isOn(label)).toBe(!base)
    expect(save.mock.calls).toEqual([[{ [key]: !base }]])
  })

  it.each([
    [false, "Objects", "Object size", "Real", { object_size: "real" }],
    [false, "Objects", "Detail", "Always full", { detail: "full" }],
    [false, "Objects", "Direction line", "Racks", { direction_lines: "racks" }],
    [true, "Racks", "Color by", "Power", { color_by: "power" }],
    [true, "Racks", "Cabinets", "X-ray", { shell_3d: "xray" }],
    [true, "Racks", "Object names", "Real", { object_size: "real" }],
  ])("3D %s, %s > %s: %s", (view3d, tab, label, option, patch) => {
    const { save } = open(view3d)
    go(tab)
    choose(label, option)
    expect(save.mock.calls).toEqual([[patch]])
  })

  it("Callouts is a switch over Auto and Off", () => {
    const { save } = open()
    expect(isOn("Callouts")).toBe(true)
    toggle("Callouts")
    toggle("Callouts")
    expect(save.mock.calls).toEqual([
      [{ callouts: "off" }],
      [{ callouts: "auto" }],
    ])
  })

  it("Device names is one choice over the two keys, in one save", () => {
    const { save } = open(true)
    choose("Device names", "Highlighted rack")
    expect(save).toHaveBeenLastCalledWith({
      show_3d_names: true,
      show_3d_names_scope: "selected",
    })
    toggle("Names beside the devices")
    expect(save).toHaveBeenLastCalledWith({ show_3d_names_edge: true })
    choose("Device names", "Off")
    expect(save).toHaveBeenLastCalledWith({ show_3d_names: false })
  })

  it("keeps the names' style behind its row", () => {
    const { save } = open()
    go("Plan")
    const row = screen.getByRole("button", {
      name: "Room and area names: Top left, M",
    })
    expect(screen.queryByLabelText("Backplate")).toBeNull()
    fireEvent.click(row)
    fireEvent.click(screen.getByLabelText("Backplate"))
    expect(save).toHaveBeenCalledWith({ area_names: { plate: true } })
  })

  it("keeps the browser's own out of the plan", () => {
    const { save } = open(true)
    toggle("Port labels")
    toggle("Blank panels")
    choose("Pluggables", "Ghost")
    go("Cables")
    choose("Shape", "Straight")
    choose("Cables in racks", "Hide")
    choose("Stack cables", "Ghost")
    toggle("Cable manager fill")
    go("Room")
    choose("3D quality", "Medium")
    expect(save).not.toHaveBeenCalled()
    expect({ ...localStorage }).toMatchObject({
      "danbyte.portLabels.shown": "0",
      "danbyte.blanks.shown": "off",
      "danbyte.pluggables.mode": "ghost",
      "danbyte.cable-ways.shape": "straight",
      "danbyte.cable-ways.mode": "hide",
      "danbyte.stacks.mode": "ghost",
      "danbyte.cable-ways.fill": "on",
    })
    expect(prefs.quality3d).toBe("medium")
  })

  it("is the reader's own without change rights", () => {
    const { save } = open(false, { canEdit: false })
    toggle("Photos")
    expect(isOn("Photos")).toBe(true)
    expect(save).not.toHaveBeenCalled()
  })
})

describe("rows that wait for another", () => {
  const isGrey = (role: string, name: string) =>
    screen.getByRole<HTMLButtonElement>(role, { name }).disabled

  it("the cables' colour, labels and bundling, in 2D", () => {
    open()
    go("Cables")
    expect(isGrey("combobox", "Color cables by")).toBe(true)
    expect(isGrey("switch", "Cable labels")).toBe(true)
    expect(isGrey("switch", "Bundle parallel runs")).toBe(true)
    toggle("Cables between objects")
    expect(isGrey("combobox", "Color cables by")).toBe(false)
    expect(isGrey("switch", "Cable labels")).toBe(false)
    expect(isGrey("switch", "Bundle parallel runs")).toBe(false)
  })

  it("everything about cables, on the cables", () => {
    open(true)
    go("Cables")
    toggle("Cables")
    const thumb = () => screen.getByRole("slider", { name: "Thickness" })
    expect(thumb().hasAttribute("data-disabled")).toBe(true)
    expect(thumb().getAttribute("aria-valuetext")).toBe("Real size")
    expect(isGrey("combobox", "Draw as")).toBe(true)
    expect(isGrey("combobox", "Cables in racks")).toBe(true)
    expect(isGrey("combobox", "Stack cables")).toBe(true)
    toggle("Cables")
    expect(isGrey("combobox", "Cables in racks")).toBe(false)
    expect(thumb().hasAttribute("data-disabled")).toBe(false)
    expect(isGrey("combobox", "Draw as")).toBe(false)
  })

  it("Shape, on the cables and on the quality the room is drawn at", async () => {
    open(true)
    go("Cables")
    toggle("Cables")
    expect(isGrey("combobox", "Shape")).toBe(true)
    toggle("Cables")
    expect(isGrey("combobox", "Shape")).toBe(false)
    expect(screen.getByRole("combobox", { name: "Shape" }).textContent).toBe(
      "Natural"
    )
    let end = () => {}
    act(() => {
      end = shareRoomQuality("low")
    })
    expect(isGrey("combobox", "Shape")).toBe(true)
    act(() => screen.getByRole("group", { name: "Shape" }).focus())
    expect((await screen.findByRole("tooltip")).textContent).toBe(
      "Auto draws this room at 3D quality Low"
    )
    act(() => end())
    expect(isGrey("combobox", "Shape")).toBe(false)
  })

  it("Names beside the devices, Icons at the names", () => {
    open(true)
    expect(isGrey("switch", "Names beside the devices")).toBe(true)
    choose("Device names", "All racks")
    expect(isGrey("switch", "Names beside the devices")).toBe(false)
    choose("Object names", "Real")
    expect(isGrey("switch", "Icons at the names")).toBe(true)
  })

  it("Racks block view needs a cone, or in 2D the coverage", () => {
    const { view } = open(false, { state: { show_fov: false } })
    go("Plan")
    expect(isGrey("switch", "Racks block view")).toBe(true)
    toggle("Camera coverage")
    expect(isGrey("switch", "Racks block view")).toBe(false)
    view.unmount()
    open(true, { state: { show_fov: false, show_fov_coverage: true } })
    expect(isGrey("switch", "Racks block view")).toBe(true)
  })

  it("X-ray decides over the ceiling and the raised floors", () => {
    open(true, { state: { shell_3d: "xray" } })
    go("Room")
    expect(isGrey("switch", "Ceiling")).toBe(true)
    expect(isGrey("switch", "Lift raised floor")).toBe(true)
  })

  it("says why, to the pointer and to the keyboard", async () => {
    open(true)
    const row = screen.getByRole("group", { name: "Names beside the devices" })
    expect(row.tabIndex).toBe(0)
    act(() => row.focus())
    expect((await screen.findByRole("tooltip")).textContent).toBe(
      "Only with Device names on"
    )
  })
})

const resetButton = () =>
  screen.getByRole<HTMLButtonElement>("button", { name: "Reset to default" })

describe("Reset to default", () => {
  it("is off while nothing is changed", () => {
    open(true)
    expect(resetButton().disabled).toBe(true)
    toggle("Airflow")
    expect(resetButton().disabled).toBe(false)
    toggle("Airflow")
    expect(resetButton().disabled).toBe(true)
  })

  it("resets this view's changed settings alone, in one save", () => {
    const { save } = open(false, {
      state: {
        show_photos: true,
        detail: "full",
        area_names: { size: "l" },
        // The 3D room's, and what the menu doesn't show.
        show_3d_u: true,
        show_objects: true,
        hidden: { types: ["t1"] },
      },
    })
    setStacksMode("hide")
    fireEvent.click(resetButton())
    expect(save.mock.calls).toEqual([
      [{ show_photos: false, detail: "auto", area_names: {} }],
    ])
    expect(localStorage.getItem("danbyte.stacks.mode")).toBe("hide")
  })

  it("resets the browser's own in 3D, and Undo puts all back", () => {
    const { save } = open(true, { state: { show_3d_u: true, detail: "full" } })
    choose("Pluggables", "Hide")
    act(() => prefs.setCableScale(2))
    act(() => setCableShape("straight"))
    fireEvent.click(resetButton())
    expect(save.mock.calls).toEqual([[{ show_3d_u: false }]])
    expect(localStorage.getItem("danbyte.pluggables.mode")).toBe("show")
    expect(prefs.cableScale).toBe(1)
    expect(localStorage.getItem("danbyte.cable-ways.shape")).toBe("natural")
    expect(resetButton().disabled).toBe(true)

    act(() => toast.success.mock.calls[0][1].action.onClick())
    expect(save).toHaveBeenLastCalledWith({ show_3d_u: true })
    expect(localStorage.getItem("danbyte.pluggables.mode")).toBe("hide")
    expect(prefs.cableScale).toBe(2)
    expect(localStorage.getItem("danbyte.cable-ways.shape")).toBe("straight")
  })

  it("goes back to the plan as saved for a reader", () => {
    const { save } = open(false, {
      state: { show_photos: true },
      canEdit: false,
    })
    expect(resetButton().disabled).toBe(true)
    toggle("Photos")
    fireEvent.click(resetButton())
    expect(isOn("Photos")).toBe(true)
    expect(save).not.toHaveBeenCalled()
  })
})
