// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"

import type * as Api from "@/lib/api"
import { SidebarProvider } from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"
import { SiteSwitcher, SiteSwitcherChip } from "./site-switcher"

const { apiMock, screenSize } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  screenSize: { mobile: false },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => screenSize.mobile }))

const site = (n: number) => ({ id: `s${n}`, name: `Site ${n}` })
const state = (over: object = {}) => ({
  site: null,
  locked: false,
  count: 2,
  home: null,
  sites: [site(1), site(2)],
  types: ["device"],
  ...over,
})

const reload = vi.fn()
const realLocation = window.location

function show(ui = <SiteSwitcher />, open = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <SidebarProvider open={open}>{ui}</SidebarProvider>
      </TooltipProvider>
    </QueryClientProvider>
  )
  return qc
}

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
  )
  Element.prototype.scrollIntoView = vi.fn()
  screenSize.mobile = false
  Object.defineProperty(window, "location", {
    configurable: true,
    value: { href: "http://localhost/devices?page=3&status=a", reload },
  })
  window.history.replaceState = vi.fn()
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
  Object.defineProperty(window, "location", {
    configurable: true,
    value: realLocation,
  })
})

describe("SiteSwitcher", () => {
  it("says All sites, and picks one", async () => {
    apiMock.mockResolvedValue(state())
    show()
    fireEvent.click(await screen.findByRole("button", { name: /All sites/ }))
    expect(screen.queryByPlaceholderText("Search sites…")).toBeNull()
    fireEvent.click(await screen.findByText("Site 2"))
    await waitFor(() => expect(reload).toHaveBeenCalled())
    const put = apiMock.mock.calls.find((c) => c[1]?.method === "PUT")!
    expect(put[0]).toBe("/api/working-site/")
    expect(JSON.parse(put[1].body)).toEqual({ site: "s2" })
    // The old list's page number goes with its rows.
    expect(window.history.replaceState).toHaveBeenCalledWith(
      null,
      "",
      "http://localhost/devices?status=a"
    )
  })

  it("goes back to every site", async () => {
    apiMock.mockResolvedValue(state({ site: site(1) }))
    show()
    fireEvent.click(await screen.findByRole("button", { name: /Site 1/ }))
    fireEvent.click(await screen.findByText("All sites"))
    await waitFor(() => expect(reload).toHaveBeenCalled())
    const put = apiMock.mock.calls.find((c) => c[1]?.method === "PUT")!
    expect(JSON.parse(put[1].body)).toEqual({ site: null })
  })

  it("is not there with one site to see", async () => {
    apiMock.mockResolvedValue(state({ count: 1, sites: [site(1)] }))
    show()
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r))
    expect(screen.queryByText("All sites")).toBeNull()
  })

  it("shows a one-site user their site, with nothing to pick", async () => {
    apiMock.mockResolvedValue(
      state({ site: site(1), locked: true, count: 1, sites: [site(1)] })
    )
    show()
    expect(await screen.findByText("Site 1")).toBeTruthy()
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("searches the loaded sites, or the server when there are more", async () => {
    const many = Array.from({ length: 9 }, (_, i) => site(i + 1))
    apiMock.mockImplementation((url: string) =>
      Promise.resolve(
        url.includes("?q=")
          ? state({ count: 300, sites: [{ id: "far", name: "Far site" }] })
          : state({ count: 300, sites: many })
      )
    )
    show()
    fireEvent.click(await screen.findByRole("button", { name: /All sites/ }))
    fireEvent.change(await screen.findByPlaceholderText("Search sites…"), {
      target: { value: "far" },
    })
    expect(await screen.findByText("Far site")).toBeTruthy()
    expect(apiMock).toHaveBeenCalledWith("/api/working-site/?q=far")
  })

  it("keeps the chosen site in the top bar, one click from all sites", async () => {
    apiMock.mockResolvedValue(state())
    show(<SiteSwitcherChip />)
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r))
    expect(screen.queryByText("Site 1")).toBeNull()
    cleanup()
    apiMock.mockResolvedValue(state({ site: site(1) }))
    show(<SiteSwitcherChip />)
    expect(await screen.findByText("Site 1")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Show all sites" }))
    await waitFor(() => expect(reload).toHaveBeenCalled())
    const put = apiMock.mock.calls.find((c) => c[1]?.method === "PUT")!
    expect(JSON.parse(put[1].body)).toEqual({ site: null })
  })

  it("shows a locked site in the top bar with nothing to click", async () => {
    apiMock.mockResolvedValue(
      state({ site: site(1), locked: true, count: 1, sites: [site(1)] })
    )
    show(<SiteSwitcherChip />, false)
    expect(await screen.findByText("Site 1")).toBeTruthy()
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("marks the home site and sets it without switching", async () => {
    apiMock.mockImplementation((_url: string, init?: { body?: string }) =>
      Promise.resolve(
        init?.body?.includes("home")
          ? state({ site: site(2), home: site(2) })
          : state({ site: site(2), home: site(1) })
      )
    )
    show()
    fireEvent.click(await screen.findByRole("button", { name: /Site 2/ }))
    expect(await screen.findByLabelText("Home site")).toBeTruthy()
    fireEvent.click(await screen.findByText("Set as home site"))
    await waitFor(() =>
      expect(
        apiMock.mock.calls.some((c) => c[1]?.body === '{"home":"s2"}')
      ).toBe(true)
    )
    expect(reload).not.toHaveBeenCalled()
  })

  it("offers All sites as the start when a home site is set", async () => {
    apiMock.mockResolvedValue(state({ home: site(1) }))
    show()
    fireEvent.click(await screen.findByRole("button", { name: /All sites/ }))
    fireEvent.click(await screen.findByText("Start at All sites"))
    await waitFor(() =>
      expect(
        apiMock.mock.calls.some((c) => c[1]?.body === '{"home":null}')
      ).toBe(true)
    )
  })
})
