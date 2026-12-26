// @vitest-environment jsdom
import type { ReactNode } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRouter,
} from "@tanstack/react-router"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { PlannedRow } from "@/lib/api"
import { PlannedWidget } from "./widget-planned"

const { apiMock, denied } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
  denied: new Set<string>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: {},
    isLoading: false,
    canDo: (type: string) => !denied.has(type),
  }),
  objCan: () => true,
}))

const ROW: PlannedRow = {
  kind: "delivery",
  id: "dl1",
  date: "2026-12-18",
  late: true,
  title: "Delivery 4",
  state: { name: "Sent", color: "" },
  site: { id: "s1", name: "Aarhus" },
  person: null,
  delivery: { numid: 4, state: "sent", from_name: "HQ", to_name: "Aarhus" },
}

beforeEach(() => {
  denied.clear()
  apiMock.mockReset()
  apiMock.mockResolvedValue({
    count: 1,
    late: 1,
    kinds: { change: 0, delivery: 1, maintenance: 0, task: 0 },
    page: 1,
    page_size: 25,
    results: [ROW],
  })
})
afterEach(cleanup)

function show(ui: ReactNode) {
  const root = createRootRoute({ component: () => <>{ui}</> })
  const router = createRouter({
    routeTree: root,
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
}

const calls = () => apiMock.mock.calls.map(([p]) => p)

describe("Planned at my sites", () => {
  it("lists this week and the late rows", async () => {
    show(<PlannedWidget />)
    expect(await screen.findByRole("link", { name: "Delivery 4" })).toBeTruthy()
    expect(screen.getByText("Late")).toBeTruthy()
    expect(screen.getByText("Aarhus")).toBeTruthy()
    const url = calls()[0]
    expect(url).toMatch(/^\/api\/planning\/planned\/\?end=\d{4}-\d\d-\d\d/)
    expect(url).not.toContain("start=")
    expect(url).not.toContain("site=")
  })

  it("follows a named board's single site", async () => {
    show(<PlannedWidget scope="site=s9&frame=30d" />)
    await screen.findByRole("link", { name: "Delivery 4" })
    expect(calls()[0]).toContain("site=s9")
  })

  it("says so without any planning rights", async () => {
    for (const t of ["plannedchange", "task", "delivery", "maintenanceevent"])
      denied.add(t)
    show(<PlannedWidget />)
    expect(await screen.findByText("No access")).toBeTruthy()
    expect(apiMock).not.toHaveBeenCalled()
  })
})
