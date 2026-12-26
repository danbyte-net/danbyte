// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { FavoritesSection, activeFavorite } from "@/components/app-sidebar"
import { SidebarProvider } from "@/components/ui/sidebar"

const mine = vi.hoisted((): { bookmarks: unknown[]; folders: unknown[] } => ({
  bookmarks: [],
  folders: [],
}))
vi.mock("@/lib/use-bookmarks", () => ({ useBookmarks: () => mine }))
const at = vi.hoisted(() => ({ pathname: "/", searchStr: "" }))
vi.mock("@tanstack/react-router", async (load) => ({
  ...(await load<object>()),
  useLocation: () => at,
  Link: ({ to, children, ...props }: { to: string; children: ReactNode }) => (
    <a href={to} {...props}>
      {children}
    </a>
  ),
}))

beforeEach(() => {
  localStorage.clear()
  Object.assign(at, { pathname: "/", searchStr: "" })
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as never
  mine.folders = [{ id: "f", name: "Core", parent: null }]
  mine.bookmarks = [
    { id: "a", label: "Active", url: "/prefixes?status=active", folder: null },
    { id: "b", label: "Wiki", url: "https://example.com", folder: null },
    { id: "c", label: "Racks", url: "/racks", folder: "f" },
  ]
})
afterEach(cleanup)

const show = (props: Parameters<typeof FavoritesSection>[0] = {}) =>
  render(
    <SidebarProvider>
      <FavoritesSection {...props} />
    </SidebarProvider>
  )

describe("favorites in the menu", () => {
  it("are menu rows, inside and outside Danbyte", () => {
    show()
    for (const name of ["Active", "Wiki"])
      expect(
        screen.getByRole("link", { name }).getAttribute("data-sidebar")
      ).toBe("menu-button")
    expect(screen.getByRole("link", { name: "Wiki" })).toHaveProperty(
      "target",
      "_blank"
    )
  })

  it("keep a folder open", () => {
    show()
    expect(screen.queryByRole("link", { name: "Racks" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Core" }))
    cleanup()
    show()
    expect(
      screen.getByRole("link", { name: "Racks" }).getAttribute("data-sidebar")
    ).toBe("menu-button")
  })

  it("fold like a section in the list menu", () => {
    const onOpenChange = vi.fn()
    show({ open: false, onOpenChange })
    expect(screen.queryByRole("link", { name: "Active" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Favorites" }))
    expect(onOpenChange).toHaveBeenCalledWith(true)
  })

  it("mark the one of the page", () => {
    Object.assign(at, { pathname: "/prefixes", searchStr: "?status=active" })
    show()
    const marked = (name: string) =>
      screen.getByRole("link", { name }).getAttribute("data-active")
    expect([marked("Active"), marked("Wiki")]).toEqual(["true", "false"])
  })

  it("take the saved address before the page", () => {
    const urls = ["/prefixes", "/prefixes?status=active", "/"]
    const on = (path: string, search = "") => activeFavorite(path, search, urls)
    expect(on("/prefixes", "?status=active")).toBe("/prefixes?status=active")
    expect(on("/prefixes")).toBe("/prefixes")
    expect(on("/prefixes", "?group=site")).toBe("/prefixes")
    expect(on("/prefixes/3f2a")).toBe("/prefixes")
    expect(on("/")).toBe("/")
    expect(on("/vlans")).toBeNull()
  })

  it("say when there are none", () => {
    mine.folders = []
    mine.bookmarks = []
    show()
    expect(screen.getByText("No favorites")).toBeTruthy()
  })
})
