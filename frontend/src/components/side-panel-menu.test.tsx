// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { Server } from "lucide-react"
import type { ReactNode } from "react"

import { SidePanelMenu } from "./side-panel-menu"
import type { SidebarSection } from "./app-sidebar"
import { SidebarProvider } from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"
import { forgetSidePanel } from "@/lib/side-panel"
import type { SidebarLayout } from "@/lib/sidebar-layout"

const prefs = vi.hoisted((): { values: Record<string, unknown> } => ({
  values: {},
}))
vi.mock("@/lib/use-user-prefs", () => ({ useUserPrefs: () => prefs }))
vi.mock("@/components/site-switcher", () => ({ SiteSwitcher: () => null }))

const menu = vi.hoisted((): { sections: unknown[]; layout: unknown } => ({
  sections: [],
  layout: null,
}))
const save = vi.hoisted(() => vi.fn())
vi.mock("@/components/app-sidebar", async (load) => ({
  ...(await load<object>()),
  useSidebarModel: () => menu.sections,
  useSidebarLayout: () => ({ layout: menu.layout, saving: false, save }),
  TenantSwitcher: () => null,
  UserMenu: () => null,
  FavoritesSection: () => <p>favorite pages</p>,
}))

const section = (
  id: string,
  label: string,
  pages: string[],
  bottom = false
): SidebarSection => ({
  id,
  label,
  icon: Server,
  bottom,
  clusters: [
    {
      label: "Heading",
      items: pages.map((t) => ({
        id: `/${t.toLowerCase()}`,
        title: t,
        url: `/${t.toLowerCase()}`,
      })),
    },
  ],
})

beforeEach(() => {
  localStorage.clear()
  forgetSidePanel()
  save.mockClear()
  prefs.values = {}
  menu.layout = null
  menu.sections = [
    section("ipam", "IPAM", ["Prefixes", "VRFs"]),
    section("dcim", "DCIM", ["Devices", "Racks"]),
    section("admin", "Admin", ["Users"], true),
  ]
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: false,
    media: q,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
  vi.stubGlobal("scrollTo", () => {})
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
  )
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

async function open(path = "/devices") {
  const Shell = ({ children }: { children?: ReactNode }) => (
    <TooltipProvider>
      <SidebarProvider>
        <SidePanelMenu />
        <main>
          <button>on the page</button>
          {children}
        </main>
      </SidebarProvider>
    </TooltipProvider>
  )
  const root = createRootRoute({
    component: () => (
      <Shell>
        <Outlet />
      </Shell>
    ),
  })
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "$",
        component: () => null,
      }),
    ]),
    history: createMemoryHistory({ initialEntries: [path] }),
  })
  render(<RouterProvider router={router} />)
  await screen.findByRole("navigation", { name: "Sections" })
  return router
}

const row = (name: string) => screen.getByRole("button", { name })
const pages = (name: string) => screen.queryByRole("navigation", { name })

describe("side panel menu (#589)", () => {
  it("shows the pages of the section the page is in", async () => {
    await open()
    expect(within(pages("DCIM")!).getByText("Racks")).toBeTruthy()
    expect(pages("IPAM")).toBeNull()
    expect(row("DCIM").getAttribute("aria-expanded")).toBe("true")
  })

  it("shows another section without leaving the page, and follows it", async () => {
    const router = await open()
    fireEvent.click(row("IPAM"))
    expect(pages("DCIM")).toBeNull()
    expect(router.state.location.pathname).toBe("/devices")
    fireEvent.click(within(pages("IPAM")!).getByText("VRFs"))
    await waitFor(() => expect(router.state.location.pathname).toBe("/vrfs"))
    await act(() => router.navigate({ to: "/racks" as never }))
    await waitFor(() => expect(pages("DCIM")).toBeTruthy())
  })

  it("remembers that it was folded, and never opens on hover", async () => {
    await open()
    fireEvent.click(row("Fold pages away"))
    expect(pages("DCIM")).toBeNull()
    cleanup()
    forgetSidePanel()
    await open()
    expect(pages("DCIM")).toBeNull()
    fireEvent.pointerEnter(row("IPAM"))
    fireEvent.mouseOver(row("IPAM"))
    expect(pages("IPAM")).toBeNull()
  })

  it("folded, opens on a click and closes on a pick, Escape or a click away", async () => {
    const router = await open()
    fireEvent.click(row("Fold pages away"))
    fireEvent.click(row("IPAM"))
    fireEvent.click(within(pages("IPAM")!).getByText("VRFs"))
    await waitFor(() => expect(pages("IPAM")).toBeNull())
    await waitFor(() => expect(router.state.location.pathname).toBe("/vrfs"))

    fireEvent.click(row("DCIM"))
    fireEvent.keyDown(screen.getByText("Racks"), { key: "Escape" })
    expect(pages("DCIM")).toBeNull()
    expect(document.activeElement).toBe(row("DCIM"))

    fireEvent.click(row("DCIM"))
    fireEvent.pointerDown(screen.getByText("on the page"))
    expect(pages("DCIM")).toBeNull()

    fireEvent.click(row("DCIM"))
    fireEvent.click(row("DCIM"))
    expect(pages("DCIM")).toBeNull()
  })

  it("keeps sections beside each other, but not with one open at a time", async () => {
    await open()
    fireEvent.click(row("Keep open"))
    expect(row("Stop keeping open").getAttribute("aria-pressed")).toBe("true")
    fireEvent.click(row("IPAM"))
    expect(pages("DCIM")).toBeTruthy()
    expect(pages("IPAM")).toBeTruthy()
    cleanup()
    prefs.values = { nav_one_open: true }
    await open("/vrfs")
    expect(pages("IPAM")).toBeTruthy()
    expect(pages("DCIM")).toBeNull()
    expect(screen.queryByRole("button", { name: "Keep open" })).toBeNull()
  })

  it("puts the bottom where it ships or was put, and hides what is hidden", async () => {
    menu.layout = {
      v: 1,
      order: [],
      hidden: ["ipam"],
      items: {},
      bottom: ["/racks"],
    } satisfies SidebarLayout
    await open()
    const bottom = document.querySelector<HTMLElement>(
      '[data-sidebar="bottom"]'
    )!
    expect(
      [...bottom.querySelectorAll('[data-sidebar="menu-button"]')].map(
        (b) => b.textContent
      )
    ).toEqual(["Admin", "Racks"])
    expect(screen.queryByRole("button", { name: "IPAM" })).toBeNull()
    expect(within(pages("DCIM")!).queryByText("Racks")).toBeNull()
  })

  it("moves with the arrows in a column and between them", async () => {
    await open()
    row("IPAM").focus()
    fireEvent.keyDown(row("IPAM"), { key: "ArrowDown" })
    expect(document.activeElement).toBe(row("DCIM"))
    fireEvent.keyDown(row("DCIM"), { key: "ArrowRight" })
    await waitFor(() =>
      expect(document.activeElement?.textContent).toBe("Devices")
    )
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" })
    expect(document.activeElement?.textContent).toBe("Racks")
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" })
    expect(document.activeElement).toBe(row("DCIM"))
  })
})
