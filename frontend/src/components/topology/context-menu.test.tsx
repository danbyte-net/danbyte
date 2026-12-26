// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { useEffect, useState } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { useHideKeys } from "@/components/hidden-objects"
import { PointerMenu } from "@/components/pointer-menu"
import {
  ChassisMenuItems,
  DeviceMenuItems,
  EdgeMenuItems,
  GroupMenuItems,
  PaneMenuItems,
  RegionMenuItems,
  deviceMenuKeys,
  edgeMenuKeys,
  groupMenuKeys,
} from "./context-menu"
import type { CardFace, DeviceMenuProps } from "./context-menu"

afterEach(cleanup)

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  globalThis.ResizeObserver = ResizeObserverStub
}
// The router restores the scroll on navigation; jsdom has no layout.
window.scrollTo = () => undefined

/** The items, open at a point, inside a real in-memory router (the device
 * and settings items are router links). */
async function openMenu(items: React.ReactNode, onClose = vi.fn()) {
  const router = await inRouter(() => (
    <PointerMenu menu={{ x: 40, y: 60 }} onClose={onClose} label="Test">
      {() => items}
    </PointerMenu>
  ))
  return { router, onClose }
}

/** `page` at /topology inside a real in-memory router, once its menu is
 * open. */
async function inRouter(page: () => React.ReactNode) {
  const root = createRootRoute({ component: () => <Outlet /> })
  const map = createRoute({
    getParentRoute: () => root,
    path: "/topology",
    component: page,
  })
  const devicePage = createRoute({
    getParentRoute: () => root,
    path: "/devices/$id",
    component: () => <p>device page</p>,
  })
  const settings = createRoute({
    getParentRoute: () => root,
    path: "/settings/devices",
    component: () => <p>settings page</p>,
  })
  const cablePage = createRoute({
    getParentRoute: () => root,
    path: "/cables/$id",
    component: () => <p>cable page</p>,
  })
  const vcPage = createRoute({
    getParentRoute: () => root,
    path: "/virtual-chassis/$id",
    component: () => <p>chassis page</p>,
  })
  const router = createRouter({
    routeTree: root.addChildren([map, devicePage, settings, cablePage, vcPage]),
    history: createMemoryHistory({ initialEntries: ["/topology"] }),
  })
  render(<RouterProvider router={router as never} />)
  await screen.findByRole("menu")
  return router
}

/** The menu's rows in order: items by their text, separators as "--". */
function rows() {
  const menu = screen.getByRole("menu")
  return [
    ...menu.querySelectorAll(
      "[role=menuitem], [role=menuitemradio], [role=separator]"
    ),
  ]
    .filter((el) => el.getAttribute("role") !== "menuitemradio")
    .map((el) =>
      el.getAttribute("role") === "separator" ? "--" : el.textContent.trim()
    )
}

function device(over: Partial<DeviceMenuProps> = {}): DeviceMenuProps {
  return {
    deviceId: "d1",
    builder: false,
    onFocus: vi.fn(),
    onAddConnected: vi.fn(),
    onRemove: vi.fn(),
    onStartSet: vi.fn(),
    onHide: vi.fn(),
    ...over,
  }
}

const face = (over: Partial<CardFace> = {}): CardFace => ({
  photo: false,
  canPhoto: true,
  anchor: "ports",
  onFace: vi.fn(),
  onAnchor: vi.fn(),
  ...over,
})

describe("DeviceMenuItems", () => {
  it("offers a filtered map's card its items in order", async () => {
    await openMenu(<DeviceMenuItems {...device()} />)
    expect(rows()).toEqual([
      "Open device",
      "Focus",
      "--",
      "Start hand-picked map",
      "HideH",
    ])
  })

  it("asks what if this fails, when offered (#450)", async () => {
    const p = device({ onWhatIf: vi.fn() })
    await openMenu(<DeviceMenuItems {...p} />)
    expect(rows()).toEqual([
      "Open device",
      "Focus",
      "What if this fails?",
      "--",
      "Start hand-picked map",
      "HideH",
    ])
    fireEvent.click(screen.getByRole("menuitem", { name: /What if/ }))
    expect(p.onWhatIf).toHaveBeenCalledOnce()
  })

  it("adds and removes on a hand-picked map", async () => {
    const p = device({ builder: true })
    await openMenu(<DeviceMenuItems {...p} />)
    expect(rows()).toEqual([
      "Open device",
      "Focus",
      "--",
      "Add connected devices",
      "Remove from mapDel",
      "HideH",
    ])
    fireEvent.click(screen.getByRole("menuitem", { name: /Remove from map/ }))
    expect(p.onRemove).toHaveBeenCalledOnce()
  })

  it("opens the device page as a router link", async () => {
    const { router, onClose } = await openMenu(
      <DeviceMenuItems {...device()} />
    )
    const open = screen.getByRole("menuitem", { name: "Open device" })
    expect(open.tagName).toBe("A")
    expect(open.getAttribute("href")).toBe("/devices/d1")
    expect(open.querySelector("svg.lucide-arrow-up-right")).not.toBeNull()
    fireEvent.click(open)
    expect(await screen.findByText("device page")).toBeTruthy()
    expect(router.state.location.pathname).toBe("/devices/d1")
    expect(onClose).toHaveBeenCalled()
  })

  it("reuses the toolbar's icons and shows the Hide key", async () => {
    await openMenu(<DeviceMenuItems {...device({ builder: true })} />)
    const icon = (name: RegExp | string) =>
      screen
        .getByRole("menuitem", { name })
        .querySelector("svg")
        ?.getAttribute("class")
    expect(icon("Focus")).toContain("lucide-crosshair")
    expect(icon("Add connected devices")).toContain("lucide-cable")
    expect(icon(/^Hide/)).toContain("lucide-eye-off")
    const hide = screen.getByRole("menuitem", { name: /^Hide/ })
    expect(
      hide.querySelector("[data-slot=dropdown-menu-shortcut]")?.textContent
    ).toBe("H")
    // Items with no toolbar twin line up with the icons.
    expect(
      screen
        .getByRole("menuitem", { name: /Remove from map/ })
        .getAttribute("data-inset")
    ).toBe("true")
  })

  it("runs Focus, Hide and Start hand-picked map", async () => {
    const p = device()
    await openMenu(<DeviceMenuItems {...p} />)
    fireEvent.click(screen.getByRole("menuitem", { name: "Focus" }))
    expect(p.onFocus).toHaveBeenCalledOnce()
    cleanup()
    const q = device()
    await openMenu(<DeviceMenuItems {...q} />)
    fireEvent.click(screen.getByRole("menuitem", { name: /^Hide/ }))
    expect(q.onHide).toHaveBeenCalledOnce()
    cleanup()
    const r = device()
    await openMenu(<DeviceMenuItems {...r} />)
    fireEvent.click(
      screen.getByRole("menuitem", { name: "Start hand-picked map" })
    )
    expect(r.onStartSet).toHaveBeenCalledOnce()
  })

  it("gives a card with no device only Hide", async () => {
    await openMenu(<DeviceMenuItems {...device({ deviceId: null })} />)
    expect(rows()).toEqual(["HideH"])
  })

  it("adds the Diagram's card items after a separator", async () => {
    await openMenu(
      <DeviceMenuItems
        {...device({
          diagram: {
            face: face(),
            onCardLines: vi.fn(),
            roleSlug: "core",
          },
        })}
      />
    )
    expect(rows().slice(5)).toEqual([
      "--",
      "Show photo",
      "Card lines…",
      "Role card lines",
    ])
    expect(
      screen
        .getByRole("menuitem", { name: "Role card lines" })
        .getAttribute("href")
    ).toBe("/settings/devices?tab=topology&role=core#card-lines")
  })

  it("names the face items for what a pick switches to", async () => {
    const f = face({ photo: true, anchor: "edge" })
    await openMenu(<DeviceMenuItems {...device({ diagram: { face: f } })} />)
    expect(rows().slice(5)).toEqual(["--", "Show card", "Cables to ports"])
    fireEvent.click(screen.getByRole("menuitem", { name: "Cables to ports" }))
    expect(f.onAnchor).toHaveBeenCalledOnce()
  })

  it("disables Show photo for a type with none, and says why", async () => {
    const f = face({ canPhoto: false })
    await openMenu(<DeviceMenuItems {...device({ diagram: { face: f } })} />)
    const item = screen.getByRole("menuitem", { name: "Show photo" })
    expect(item.getAttribute("aria-disabled")).toBe("true")
    fireEvent.focus(item.parentElement!)
    expect((await screen.findByRole("tooltip")).textContent).toBe(
      "No photo for this type"
    )
    expect(f.onFace).not.toHaveBeenCalled()
  })

  it("sets the device's line from a Line sub-menu after the face items", async () => {
    const onChange = vi.fn()
    await openMenu(
      <DeviceMenuItems
        {...device({
          diagram: { face: face(), line: { value: "bendy", onChange } },
        })}
      />
    )
    expect(rows().slice(5)).toEqual(["--", "Show photo", "Line"])
    fireEvent.click(screen.getByRole("menuitem", { name: "Line" }))
    const radios = await screen.findAllByRole("menuitemradio")
    expect(radios.map((r) => r.textContent.trim())).toEqual([
      "Default",
      "Straight",
      "Elbow",
      "Bendy",
      "Cyclical",
    ])
    expect(
      screen
        .getByRole("menuitemradio", { name: "Bendy" })
        .getAttribute("aria-checked")
    ).toBe("true")
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Bendy" }))
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Default" }))
    expect(onChange).toHaveBeenLastCalledWith("default")
  })

  it("leaves the Diagram items out without a device", async () => {
    await openMenu(
      <DeviceMenuItems
        {...device({ deviceId: null, diagram: { face: face() } })}
      />
    )
    expect(rows()).toEqual(["HideH"])
  })
})

describe("GroupMenuItems", () => {
  it("opens the group on this map, or hides it", async () => {
    const onOpen = vi.fn()
    const onHide = vi.fn()
    await openMenu(<GroupMenuItems onOpen={onOpen} onHide={onHide} />)
    expect(rows()).toEqual(["Open group", "HideH"])
    // Drilling in stays on the map: no leave-the-page arrow.
    expect(
      screen.getByRole("menuitem", { name: "Open group" }).querySelector("svg")
    ).toBeNull()
    fireEvent.click(screen.getByRole("menuitem", { name: "Open group" }))
    expect(onOpen).toHaveBeenCalledOnce()
  })
})

describe("EdgeMenuItems", () => {
  const line = (value: "default" | "elbow" = "default") => ({
    value,
    onChange: vi.fn(),
  })

  it("offers a cable Open cable, its own line and Hide", async () => {
    await openMenu(
      <EdgeMenuItems cableId="c1" line={line()} onHide={vi.fn()} />
    )
    expect(rows()).toEqual(["Open cable", "Line", "--", "HideH"])
    // Leaves the map, like Open device; Hide reuses the eye.
    for (const name of ["Open cable", "Hide"])
      expect(
        screen
          .getByRole("menuitem", { name: new RegExp(name) })
          .querySelector("svg")
      ).not.toBeNull()
  })

  it("opens the cable page as a router link", async () => {
    const { router } = await openMenu(
      <EdgeMenuItems cableId="c1" onHide={vi.fn()} />
    )
    const open = screen.getByRole("menuitem", { name: "Open cable" })
    expect(open.getAttribute("href")).toBe("/cables/c1")
    fireEvent.click(open)
    await screen.findByText("cable page")
    expect(router.state.location.pathname).toBe("/cables/c1")
  })

  it("sets the line from its submenu, as the panel's Line row does", async () => {
    const own = line()
    await openMenu(<EdgeMenuItems line={own} onHide={vi.fn()} />)
    fireEvent.click(screen.getByRole("menuitem", { name: "Line" }))
    const radios = await screen.findAllByRole("menuitemradio")
    expect(radios.map((r) => r.textContent.trim())).toEqual([
      "Default",
      "Straight",
      "Elbow",
      "Bendy",
      "Cyclical",
    ])
    expect(radios[0].getAttribute("aria-checked")).toBe("true")
    fireEvent.click(radios[0])
    expect(own.onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("menuitem", { name: "Line" }))
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "Elbow" }))
    expect(own.onChange).toHaveBeenCalledWith("elbow")
  })

  it("gives an LLDP neighbour, a BGP session or a bundle only Hide", async () => {
    const onHide = vi.fn()
    await openMenu(<EdgeMenuItems onHide={onHide} />)
    expect(rows()).toEqual(["HideH"])
    fireEvent.click(screen.getByRole("menuitem", { name: /Hide/ }))
    expect(onHide).toHaveBeenCalledOnce()
  })

  it("answers H for the line right-clicked", () => {
    const onHide = vi.fn()
    const keys = edgeMenuKeys({ onHide })
    expect(Object.keys(keys)).toEqual(["h"])
    keys.h?.()
    expect(onHide).toHaveBeenCalledOnce()
  })
})

describe("ChassisMenuItems", () => {
  const stack = (over: object = {}) => ({
    id: "vc1",
    orient: "v" as const,
    onOrient: vi.fn(),
    onUnstack: vi.fn(),
    onHide: vi.fn(),
    ...over,
  })

  it("opens, turns, unstacks and hides a stack", async () => {
    const p = stack()
    await openMenu(<ChassisMenuItems {...p} />)
    expect(rows()).toEqual(["Open virtual chassis", "--", "--", "Hide stack"])
    const radios = screen.getAllByRole("menuitemradio")
    expect(radios.map((r) => r.textContent.trim())).toEqual([
      "Top-down",
      "Left-right",
      "Unstacked",
    ])
    expect(radios[0].getAttribute("aria-checked")).toBe("true")
    fireEvent.click(radios[1])
    expect(p.onOrient).toHaveBeenCalledWith("h")
  })

  it("draws its members apart, or stacks them again", async () => {
    const p = stack({ orient: null, onHide: undefined })
    await openMenu(<ChassisMenuItems {...p} />)
    expect(rows()).toEqual(["Open virtual chassis", "--"])
    const off = screen.getByRole("menuitemradio", { name: "Unstacked" })
    expect(off.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Top-down" }))
    expect(p.onOrient).toHaveBeenCalledWith("v")
  })

  it("unstacks, and takes a placed chassis off the map", async () => {
    const p = stack({ onRemove: vi.fn() })
    await openMenu(<ChassisMenuItems {...p} />)
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Unstacked" }))
    expect(p.onUnstack).toHaveBeenCalledOnce()
  })

  it("opens a cluster (#517) into its frame, or collapses it to its card", async () => {
    const p = stack({
      id: "cl1",
      kind: "cluster",
      orient: null,
      onHide: undefined,
    })
    await openMenu(<ChassisMenuItems {...p} />)
    expect(rows()).toEqual(["Open cluster", "--"])
    expect(
      screen
        .getByRole("menuitem", { name: "Open cluster" })
        .getAttribute("href")
    ).toBe("/clusters/cl1")
    const radios = screen.getAllByRole("menuitemradio")
    expect(radios.map((r) => r.textContent.trim())).toEqual([
      "Top-down",
      "Left-right",
      "Collapsed",
    ])
    expect(radios[2].getAttribute("aria-checked")).toBe("true")
    fireEvent.click(radios[1])
    expect(p.onOrient).toHaveBeenCalledWith("h")
  })

  it("collapses an open cluster from its frame's menu", async () => {
    const p = stack({ id: "cl1", kind: "cluster" })
    await openMenu(<ChassisMenuItems {...p} />)
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Collapsed" }))
    expect(p.onUnstack).toHaveBeenCalledOnce()
  })

  it("opens the chassis page as a router link", async () => {
    const { router } = await openMenu(<ChassisMenuItems {...stack()} />)
    fireEvent.click(
      screen.getByRole("menuitem", { name: "Open virtual chassis" })
    )
    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/virtual-chassis/vc1")
    )
  })

  it("sits in a member card's menu as a sub-menu", async () => {
    const p = device({
      diagram: {
        chassis: {
          id: "vc1",
          orient: "v",
          onOrient: vi.fn(),
          onUnstack: vi.fn(),
        },
      },
    })
    await openMenu(<DeviceMenuItems {...p} />)
    expect(rows()).toContain("Virtual chassis")
    fireEvent.click(screen.getByRole("menuitem", { name: "Virtual chassis" }))
    fireEvent.click(
      await screen.findByRole("menuitemradio", { name: "Left-right" })
    )
    expect(p.diagram!.chassis!.onOrient).toHaveBeenCalledWith("h")
  })
})

describe("RegionMenuItems", () => {
  const region = (kind: "band" | "zone", color: string | null) => {
    const p = {
      kind,
      color,
      onRename: vi.fn(),
      onRecolor: vi.fn(),
      onDelete: vi.fn(),
    }
    return p
  }

  it("renames, colors and deletes, in that order", async () => {
    await openMenu(<RegionMenuItems {...region("zone", "#0ea5e9")} />)
    expect(rows()).toEqual(["Rename", "More colors", "--", "Delete"])
    const swatches = screen
      .getAllByRole("menuitemradio")
      .map((s) => s.getAttribute("aria-label"))
    expect(swatches).toEqual([
      "Slate",
      "Sky",
      "Emerald",
      "Amber",
      "Pink",
      "Violet",
    ])
  })

  it("gives a band a Neutral swatch first", async () => {
    await openMenu(<RegionMenuItems {...region("band", null)} />)
    const swatches = screen.getAllByRole("menuitemradio")
    expect(swatches[0].getAttribute("aria-label")).toBe("Neutral")
    expect(swatches).toHaveLength(7)
    expect(swatches[0].getAttribute("aria-checked")).toBe("true")
  })

  it("marks the current color and recolors by name", async () => {
    const p = region("zone", "#0ea5e9")
    await openMenu(<RegionMenuItems {...p} />)
    expect(
      screen
        .getByRole("menuitemradio", { name: "Sky" })
        .getAttribute("aria-checked")
    ).toBe("true")
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Violet" }))
    expect(p.onRecolor).toHaveBeenCalledWith("#8b5cf6")
  })

  it("offers Danbyte's colour presets under More colors", async () => {
    const p = region("band", "#be185d")
    await openMenu(<RegionMenuItems {...p} />)
    fireEvent.click(screen.getByRole("menuitem", { name: "More colors" }))
    const pick = await screen.findByRole("menuitemradio", { name: "#be185d" })
    expect(pick.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(screen.getByRole("menuitemradio", { name: "#0d9488" }))
    expect(p.onRecolor).toHaveBeenCalledWith("#0d9488")
  })

  it("names a swatch on hover", async () => {
    await openMenu(<RegionMenuItems {...region("zone", null)} />)
    fireEvent.focus(screen.getByRole("menuitemradio", { name: "Amber" }))
    expect((await screen.findByRole("tooltip")).textContent).toBe("Amber")
  })

  it("sets a row's cable sides from a sub-menu", async () => {
    const onChange = vi.fn()
    await openMenu(
      <RegionMenuItems
        {...region("band", null)}
        exits={{ value: "v", onChange }}
      />
    )
    expect(rows()).toEqual([
      "Rename",
      "More colors",
      "Cables to other bands",
      "--",
      "Delete",
    ])
    fireEvent.click(
      screen.getByRole("menuitem", { name: "Cables to other bands" })
    )
    const up = await screen.findByRole("menuitemradio", { name: "Up and down" })
    expect(up.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(
      screen.getByRole("menuitemradio", { name: "Left and right" })
    )
    expect(onChange).toHaveBeenCalledWith("h")
  })

  it("sets a row's cards per row from a sub-menu", async () => {
    const onChange = vi.fn()
    await openMenu(
      <RegionMenuItems
        {...region("band", null)}
        perRow={{ value: undefined, onChange }}
      />
    )
    expect(rows()).toEqual([
      "Rename",
      "More colors",
      "Cards per row",
      "--",
      "Delete",
    ])
    fireEvent.click(screen.getByRole("menuitem", { name: "Cards per row" }))
    const auto = await screen.findByRole("menuitemradio", { name: "Auto" })
    expect(auto.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(
      screen.getByRole("menuitemradio", { name: "All on one line" })
    )
    expect(onChange).toHaveBeenLastCalledWith(200)
  })

  it("picks a count, and lists a saved count that is no preset", async () => {
    const onChange = vi.fn()
    await openMenu(
      <RegionMenuItems
        {...region("band", null)}
        perRow={{ value: 7, onChange }}
      />
    )
    fireEvent.click(screen.getByRole("menuitem", { name: "Cards per row" }))
    const seven = await screen.findByRole("menuitemradio", { name: "7" })
    expect(seven.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(screen.getByRole("menuitemradio", { name: "8" }))
    expect(onChange).toHaveBeenLastCalledWith(8)
  })

  it("aligns a row's cards Left, Center or Right, after Cards per row", async () => {
    const onChange = vi.fn()
    await openMenu(
      <RegionMenuItems
        {...region("band", null)}
        perRow={{ value: undefined, onChange: vi.fn() }}
        align={{ value: undefined, onChange }}
      />
    )
    expect(rows()).toEqual([
      "Rename",
      "More colors",
      "Cards per row",
      "Align",
      "--",
      "Delete",
    ])
    fireEvent.click(screen.getByRole("menuitem", { name: "Align" }))
    const auto = await screen.findByRole("menuitemradio", { name: "Auto" })
    expect(auto.getAttribute("aria-checked")).toBe("true")
    for (const name of ["Left", "Center", "Right"])
      expect(
        screen.getByRole("menuitemradio", { name }).getAttribute("aria-checked")
      ).toBe("false")
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Right" }))
    expect(onChange).toHaveBeenLastCalledWith("right")
  })

  it("shows a saved alignment checked, and goes back to Auto", async () => {
    const onChange = vi.fn()
    await openMenu(
      <RegionMenuItems
        {...region("band", null)}
        align={{ value: "left", onChange }}
      />
    )
    fireEvent.click(screen.getByRole("menuitem", { name: "Align" }))
    const left = await screen.findByRole("menuitemradio", { name: "Left" })
    expect(left.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Left" }))
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Auto" }))
    expect(onChange).toHaveBeenLastCalledWith(undefined)
  })

  it("sets a row's line from a Line sub-menu, after Align", async () => {
    const onChange = vi.fn()
    await openMenu(
      <RegionMenuItems
        {...region("band", null)}
        perRow={{ value: undefined, onChange: vi.fn() }}
        align={{ value: undefined, onChange: vi.fn() }}
        line={{ value: "default", onChange }}
      />
    )
    expect(rows()).toEqual([
      "Rename",
      "More colors",
      "Cards per row",
      "Align",
      "Line",
      "--",
      "Delete",
    ])
    fireEvent.click(screen.getByRole("menuitem", { name: "Line" }))
    const def = await screen.findByRole("menuitemradio", { name: "Default" })
    expect(def.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Elbow" }))
    expect(onChange).toHaveBeenLastCalledWith("elbow")
  })

  it("draws Delete as the destructive item", async () => {
    const p = region("band", null)
    await openMenu(<RegionMenuItems {...p} />)
    const del = screen.getByRole("menuitem", { name: "Delete" })
    expect(del.getAttribute("data-variant")).toBe("destructive")
    expect(del.querySelector("svg.lucide-trash-2")).not.toBeNull()
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }))
    expect(p.onRename).toHaveBeenCalledOnce()
  })
})

describe("PaneMenuItems", () => {
  const pane = (
    over: Partial<React.ComponentProps<typeof PaneMenuItems>> = {}
  ) => ({
    tab: "diagram" as const,
    builder: false,
    notesFull: false,
    onAddDevices: vi.fn(),
    onAddBand: vi.fn(),
    onAddZone: vi.fn(),
    onAddText: vi.fn(),
    onBackToFiltered: vi.fn(),
    ...over,
  })

  it("adds devices, a band, a zone and text on the Diagram", async () => {
    await openMenu(<PaneMenuItems {...pane()} />)
    expect(rows()).toEqual(["Add devices…", "Add band", "Add zone", "Add text"])
  })

  it("adds virtual chassis on the Diagram when the list offers them", async () => {
    const p = pane({ onAddChassis: vi.fn() })
    await openMenu(<PaneMenuItems {...p} />)
    expect(rows()).toEqual([
      "Add devices…",
      "Add virtual chassis…",
      "Add band",
      "Add zone",
      "Add text",
    ])
    fireEvent.click(
      screen.getByRole("menuitem", { name: "Add virtual chassis…" })
    )
    expect(p.onAddChassis).toHaveBeenCalledOnce()
  })

  it("adds devices from the list or a zone on Hierarchy", async () => {
    const p = pane({ tab: "hierarchy", onAddChassis: vi.fn() })
    await openMenu(<PaneMenuItems {...p} />)
    expect(rows()).toEqual(["Add devices…", "Add zone"])
    fireEvent.click(screen.getByRole("menuitem", { name: "Add devices…" }))
    expect(p.onAddDevices).toHaveBeenCalledOnce()
  })

  it("goes back to the filtered map from a hand-picked one", async () => {
    const p = pane({ builder: true })
    await openMenu(<PaneMenuItems {...p} />)
    expect(rows().slice(-2)).toEqual(["--", "Back to filtered map"])
    fireEvent.click(
      screen.getByRole("menuitem", { name: "Back to filtered map" })
    )
    expect(p.onBackToFiltered).toHaveBeenCalledOnce()
  })

  it("disables Add text once the map holds all the notes it can", async () => {
    const p = pane({ notesFull: true })
    await openMenu(<PaneMenuItems {...p} />)
    expect(
      screen
        .getByRole("menuitem", { name: "Add text" })
        .getAttribute("aria-disabled")
    ).toBe("true")
  })
})

describe("PointerMenu", () => {
  it("closes on Escape", async () => {
    const { onClose } = await openMenu(
      <PaneMenuItems
        tab="diagram"
        builder={false}
        notesFull={false}
        onAddDevices={vi.fn()}
        onAddBand={vi.fn()}
        onAddZone={vi.fn()}
        onAddText={vi.fn()}
        onBackToFiltered={vi.fn()}
      />
    )
    fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" })
    await waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it("keeps the browser's own menu shut while it is open", async () => {
    await openMenu(<GroupMenuItems onOpen={vi.fn()} onHide={vi.fn()} />)
    const ev = new MouseEvent("contextmenu", {
      bubbles: true,
      cancelable: true,
    })
    document.body.dispatchEvent(ev)
    expect(ev.defaultPrevented).toBe(true)
  })

  it("names the menu", async () => {
    await openMenu(<GroupMenuItems onOpen={vi.fn()} onHide={vi.fn()} />)
    expect(screen.getByRole("menu").getAttribute("aria-label")).toBe("Test")
  })
})

describe("menu shortcuts", () => {
  /** Card A is selected on the canvas (the page's H and Delete act on it)
   * and card B is right-clicked: its menu is open. */
  function Harness({
    a,
    b,
    onClose,
  }: {
    a: DeviceMenuProps
    b: DeviceMenuProps
    onClose: () => void
  }) {
    useHideKeys(a.onHide ?? null, () => undefined)
    useEffect(() => {
      const onKey = (e: KeyboardEvent) => {
        if (e.key === "Delete") a.onRemove()
      }
      window.addEventListener("keydown", onKey)
      return () => window.removeEventListener("keydown", onKey)
    }, [a])
    const [menu, setMenu] = useState<{ x: number; y: number } | null>({
      x: 40,
      y: 60,
    })
    return (
      <PointerMenu
        menu={menu}
        onClose={() => {
          onClose()
          setMenu(null)
        }}
        keys={() => deviceMenuKeys(b)}
      >
        {() => <DeviceMenuItems {...b} />}
      </PointerMenu>
    )
  }

  it.each([
    ["h", "onHide"],
    ["Delete", "onRemove"],
    ["Backspace", "onRemove"],
  ] as const)(
    "%s acts on the card right-clicked, not the selection",
    async (key, handler) => {
      const a = device({ deviceId: "a", builder: true })
      const b = device({ deviceId: "b", builder: true })
      const onClose = vi.fn()
      await inRouter(() => <Harness a={a} b={b} onClose={onClose} />)
      fireEvent.keyDown(screen.getByRole("menu"), { key })
      expect(b[handler]).toHaveBeenCalledOnce()
      expect(a.onHide).not.toHaveBeenCalled()
      expect(a.onRemove).not.toHaveBeenCalled()
      expect(onClose).toHaveBeenCalledOnce()
      await waitFor(() => expect(screen.queryByRole("menu")).toBeNull())
    }
  )

  it("leaves Del alone on a filtered map, and Shift+H to the page", () => {
    const b = device({ deviceId: "b", builder: false })
    const keys = deviceMenuKeys(b)
    expect(Object.keys(keys)).toEqual(["h"])
    const g = { onOpen: vi.fn(), onHide: vi.fn() }
    groupMenuKeys(g).h?.()
    expect(g.onHide).toHaveBeenCalledOnce()
  })

  it("passes Shift+H through to show everything", async () => {
    const a = device({ deviceId: "a", builder: true })
    const b = device({ deviceId: "b", builder: true })
    const onClose = vi.fn()
    await inRouter(() => <Harness a={a} b={b} onClose={onClose} />)
    fireEvent.keyDown(screen.getByRole("menu"), { key: "H", shiftKey: true })
    expect(b.onHide).not.toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
  })
})
