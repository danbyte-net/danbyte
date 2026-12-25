// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import type { Application, ApplicationEolDetail, Platform } from "@/lib/api"
import { ApplicationEolCard, EolCard } from "./eol-card"

// The application's End of life card (#436): the product linked to the
// source's page, every cycle with the installs on it linked to the Installed
// on tab, the unmapped installs, the idle cycles behind a toggle, and a plain
// line when the product does not fit.

const { apiMock, meMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  meMock: vi.fn(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({ useMe: meMock }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({
    children,
    search,
    hash,
    to,
  }: {
    children?: ReactNode
    search?: Record<string, string>
    hash?: string
    to?: string
  }) => (
    <a
      data-to={to}
      data-search={search ? JSON.stringify(search) : undefined}
      data-hash={hash}
    >
      {children}
    </a>
  ),
  useNavigate: () => () => {},
  useRouterState: () => ({}),
}))

const APP = {
  id: "app-1",
  name: "Java",
  eol: { source: "endoflife_date", product: "java", cycles: [] },
} as unknown as Application

function detail(
  patch: Partial<ApplicationEolDetail> = {}
): ApplicationEolDetail {
  return {
    source: "endoflife_date",
    product: "java",
    cycles: [
      {
        cycle: "8",
        status: "ending",
        release_date: "2014-03-18",
        eol_date: "2030-12-31",
        lts: true,
        latest_version: "8u412",
        install_count: 3,
      },
    ],
    other_cycles: [
      { cycle: "21", status: "supported", lts: true, install_count: 0 },
    ],
    unmapped_installs: 2,
    in_catalog: true,
    source_label: "endoflife.date",
    product_label: "Java",
    product_url: "https://endoflife.date/java",
    ...patch,
  }
}

function renderCard(d: ApplicationEolDetail, manage = false) {
  meMock.mockReturnValue({
    me: {},
    canDo: () => true,
    canManageDeployment: manage,
  })
  apiMock.mockImplementation(async (path: string) => {
    if (path === "/api/eol/settings/")
      return { enabled: true, warning_days: 180 }
    if (path === "/api/applications/app-1/eol/") return d
    throw new Error(path)
  })
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  render(
    <QueryClientProvider client={qc}>
      <ApplicationEolCard application={APP} canEdit />
    </QueryClientProvider>
  )
}

beforeEach(() => {
  apiMock.mockReset()
  meMock.mockReset()
})
afterEach(cleanup)

describe("ApplicationEolCard", () => {
  it("links the product and the installs on each cycle", async () => {
    renderCard(detail(), true)
    const product = await screen.findByRole("link", { name: /Java/ })
    expect(product.getAttribute("href")).toBe("https://endoflife.date/java")
    expect(product.getAttribute("target")).toBe("_blank")
    expect(screen.getByText("endoflife.date").getAttribute("data-hash")).toBe(
      "end-of-life-data"
    )
    const three = screen.getByText("3")
    expect(JSON.parse(three.getAttribute("data-search")!)).toEqual({
      tab: "installs",
      cycle: "8",
    })
    expect(screen.getByText("Unmapped")).toBeTruthy()
    expect(
      JSON.parse(screen.getByText("2").getAttribute("data-search")!)
    ).toEqual({ tab: "installs", cycle: "none" })
    expect(screen.getByText("8u412")).toBeTruthy()
    expect(screen.getByRole("button", { name: /Change product/ })).toBeTruthy()
    expect(screen.getByRole("button", { name: /Refresh now/ })).toBeTruthy()
  })

  it("keeps the idle cycles behind a toggle", async () => {
    renderCard(detail())
    await screen.findByText("8u412")
    expect(screen.queryByText("21")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: /All cycles/ }))
    expect(screen.getByText("21")).toBeTruthy()
    // Only a deployment manager refreshes the catalog.
    expect(screen.queryByRole("button", { name: /Refresh now/ })).toBeNull()
  })

  it("says plainly when the product does not fit", async () => {
    renderCard(
      detail({
        product: "php",
        product_label: "PHP",
        cycles: [],
        other_cycles: [],
        unmapped_installs: 4,
      })
    )
    expect(
      await screen.findByText(
        "No install's version matches a cycle of this product."
      )
    ).toBeTruthy()
    cleanup()
    renderCard(
      detail({
        product: "php",
        in_catalog: false,
        product_label: null,
        cycles: [],
        other_cycles: [],
      })
    )
    expect(await screen.findByText("Not in the cached catalog.")).toBeTruthy()
  })
})

describe("the clear suggestion", () => {
  const nginx = {
    source: "endoflife_date",
    name: "nginx",
    label: "nginx",
    score: 18,
    cycle: "",
    clear: true,
  }
  const ubuntu = { ...nginx, name: "ubuntu", label: "Ubuntu", cycle: "24.04" }
  const app = {
    id: "app-1",
    name: "nginx",
    eol: { source: null, product: null, cycles: [] },
  } as unknown as Application
  const platform = {
    id: "p1",
    name: "Ubuntu 24.04",
    eol: { status: "unknown" },
  } as unknown as Platform

  function show(card: ReactNode, suggestions: object[]) {
    meMock.mockReturnValue({ me: {}, canDo: () => true })
    apiMock.mockImplementation(async (path: string, init?: RequestInit) => {
      if (init?.method === "PUT") return {}
      if (path.startsWith("/api/eol/products/?"))
        return { results: [], suggestions }
      if (path === "/api/applications/app-1/eol/")
        return detail({ product: null, cycles: [], other_cycles: [] })
      return { releases: [{ name: "24.04" }] }
    })
    render(
      <QueryClientProvider
        client={
          new QueryClient({ defaultOptions: { queries: { retry: false } } })
        }
      >
        {card}
      </QueryClientProvider>
    )
  }
  const puts = () =>
    apiMock.mock.calls
      .filter(([, init]) => init?.method === "PUT")
      .map(([path, init]) => [path, JSON.parse(String(init!.body))])

  it("is used in one click", async () => {
    show(<ApplicationEolCard application={app} canEdit />, [nginx])
    fireEvent.click(await screen.findByRole("button", { name: "Use" }))
    await vi.waitFor(() =>
      expect(puts()).toEqual([
        [
          "/api/applications/app-1/eol/",
          { source: "endoflife_date", product: "nginx" },
        ],
      ])
    )
    cleanup()
    apiMock.mockReset()
    show(<EolCard platform={platform} canEdit />, [ubuntu])
    fireEvent.click(await screen.findByRole("button", { name: "Use" }))
    await vi.waitFor(() =>
      expect(puts()).toEqual([
        [
          "/api/eol/platforms/p1/",
          { source: "endoflife_date", product: "ubuntu", cycle: "24.04" },
        ],
      ])
    )
  })

  it("is not shown when unsure, or to one who may not edit", async () => {
    show(<ApplicationEolCard application={app} canEdit />, [
      { ...nginx, clear: false },
    ])
    await vi.waitFor(() =>
      expect(apiMock.mock.calls.some(([p]) => p.includes("limit=1&"))).toBe(
        true
      )
    )
    await screen.findByText("Not mapped")
    expect(screen.queryByText("Suggested")).toBeNull()
    cleanup()
    apiMock.mockReset()
    show(<EolCard platform={platform} canEdit={false} />, [ubuntu])
    expect(screen.getByText("Not mapped")).toBeTruthy()
    expect(apiMock).not.toHaveBeenCalled()
  })

  it("is what the dialog starts with", async () => {
    show(<EolCard platform={platform} canEdit />, [ubuntu])
    fireEvent.click(screen.getByRole("button", { name: "Map" }))
    const dialog = await screen.findByRole("dialog")
    await vi.waitFor(() => {
      expect(dialog.textContent).toContain("Ubuntu")
      expect(dialog.textContent).toContain("24.04")
    })
    fireEvent.click(screen.getByRole("button", { name: "Save mapping" }))
    await vi.waitFor(() =>
      expect(puts().at(0)?.at(1)).toEqual({
        source: "endoflife_date",
        product: "ubuntu",
        cycle: "24.04",
      })
    )
  })
})
