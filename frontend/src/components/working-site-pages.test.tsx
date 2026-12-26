// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ReactNode } from "react"

import type * as Api from "@/lib/api"
import type * as Router from "@tanstack/react-router"
import { ListPageShell } from "./list-page-shell"
import { ObjectSiteNote } from "./object-site-note"

const { apiMock, route } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  route: { pathname: "/" },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<typeof Router>()),
  useRouterState: ({ select }: { select: (s: unknown) => unknown }) =>
    select({ location: route, matches: [] }),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))

const ID = "11111111-1111-4111-8111-111111111111"
const A = { id: "a", name: "Aarhus" }
const B = { id: "b", name: "Billund" }

function show(ui: ReactNode, over: object = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(["working-site"], {
    site: A,
    locked: false,
    count: 2,
    sites: [A, B],
    types: ["device"],
    ...over,
  })
  render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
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
  apiMock.mockReset()
  apiMock.mockImplementation((url: string) =>
    url.includes("/object/")
      ? Promise.resolve({ site: B })
      : new Promise(() => {})
  )
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("an empty list", () => {
  const list = (count: number) => (
    <ListPageShell title="Devices" count={count}>
      rows
    </ListPageShell>
  )

  it("names the working site and leads back to all of them", () => {
    route.pathname = "/devices"
    show(list(0))
    expect(screen.getByText("Nothing at Aarhus")).toBeTruthy()
    expect(screen.getByRole("button", { name: "Show all sites" })).toBeTruthy()
    expect(screen.queryByText("rows")).toBeNull()
  })

  it("is the page's own without a site, or where a site narrows nothing", () => {
    route.pathname = "/devices"
    show(list(0), { site: null })
    expect(screen.getByText("rows")).toBeTruthy()
    cleanup()
    route.pathname = "/device-types"
    show(list(0))
    expect(screen.getByText("rows")).toBeTruthy()
  })

  it("stays out of the way of rows", () => {
    route.pathname = "/devices"
    show(list(3))
    expect(screen.getByText("rows")).toBeTruthy()
  })
})

describe("ObjectSiteNote", () => {
  it("names the other site an object is at", async () => {
    route.pathname = `/devices/${ID}`
    show(<ObjectSiteNote />)
    expect(await screen.findByText("Billund")).toBeTruthy()
  })

  it("says nothing at the working site, or with none chosen", async () => {
    route.pathname = `/devices/${ID}`
    show(<ObjectSiteNote />, { site: B })
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r))
    expect(screen.queryByText("Billund")).toBeNull()
    cleanup()
    apiMock.mockClear()
    show(<ObjectSiteNote />, { site: null })
    expect(apiMock).not.toHaveBeenCalled()
  })
})
