// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { Cabinet, FloorPlanTile } from "@/lib/api"
import { CabinetLinkField } from "./cabinet-link-field"

// The tile inspector's Cabinet link: the cabinet picker for the plan's site,
// an offer to fit the tile to the cabinet's footprint, and the cabinet's
// name on a link picked but not saved yet.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))

const cabinet = (patch: Partial<Cabinet> = {}): Cabinet => ({
  id: "c1",
  numid: 7,
  name: "Test cabinet",
  facility_id: "",
  site: { id: "s1", name: "København HQ" },
  location: null,
  role: null,
  cabinet_type: null,
  status: null,
  rails: [],
  ducts: [],
  holes: [],
  description: "",
  document_count: 0,
  device_count: 0,
  tags: [],
  custom_fields: {},
  inner_width_mm: 500,
  inner_height_mm: 600,
  outer_width_mm: 550,
  outer_height_mm: 650,
  outer_depth_mm: 200,
  created_at: "",
  updated_at: "",
  ...patch,
})

const tile = (patch: Partial<FloorPlanTile> = {}): FloorPlanTile =>
  ({
    id: "t1",
    x: 2,
    y: 3,
    width: 1,
    height: 1,
    orientation: 0,
    tile_type: null,
    role_type: null,
    label: "",
    color: "",
    status: "",
    link_kind: "cabinet",
    linked: { kind: "cabinet", id: "c1", name: "", route: "" },
    ...patch,
  }) as FloorPlanTile

let detail: Cabinet
beforeEach(() => {
  detail = cabinet()
  apiMock.mockReset()
  apiMock.mockImplementation((path: string) => {
    if (path.startsWith("/api/cabinets/?picker=1"))
      return Promise.resolve({
        count: 1,
        results: [{ id: "c1", name: "Test cabinet", site: detail.site }],
      })
    if (path === "/api/cabinets/c1/") return Promise.resolve(detail)
    return new Promise(() => undefined)
  })
})
afterEach(cleanup)

describe("CabinetLinkField", () => {
  it("picks among the cabinets at the plan's site", async () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <CabinetLinkField
          tile={tile({ link_kind: "cabinet", linked: null })}
          siteId="s1"
          onPick={vi.fn()}
        />
      </QueryClientProvider>
    )
    expect(screen.getByText("Cabinet")).toBeTruthy()
    await vi.waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/api/cabinets/?picker=1&site=s1")
    )
  })
})
