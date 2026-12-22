// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type React from "react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import { ApiError } from "@/lib/api"
import type { Device, Station, StationMember } from "@/lib/api"
import type { StationPlate } from "@/lib/stations"
import { StationView } from "./station-view"

// The station page's 3D view: the cabinet where all its modules hang in one,
// else - in none, in several, or in one that can't be read - the station by
// itself on a rail.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/lib/use-url-tab", () => ({ useUrlTab: () => ["3d", vi.fn()] }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => () => {},
  Link: ({ children }: { children?: React.ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/components/cabinet-scene", () => ({
  default: (p: { cabinet: { name: string }; only: Set<string> }) => (
    <div data-testid="cabinet">{`${p.cabinet.name}: ${[...p.only].join()}`}</div>
  ),
}))
vi.mock("@/components/station-scene", () => ({
  default: (p: { plate: StationPlate }) => (
    <div data-testid="station">
      {p.plate.devices.map((d) => `${d.name}@${d.din_offset_mm}`).join()}
    </div>
  ),
}))

const member = (id: string, slot: number, cabinet: string | null) =>
  ({
    id,
    name: id,
    slot,
    is_controller: slot === 1,
    device_type: null,
    cabinet: cabinet && { id: cabinet, name: cabinet },
    din_rail: cabinet && { id: `r-${cabinet}`, label: "A" },
    din_offset_mm: cabinet && slot * 40,
  }) as unknown as StationMember

function show(members: StationMember[]) {
  const cabinets = new Set(members.flatMap((m) => m.cabinet?.id ?? [])).size
  const station = {
    id: "s1",
    name: "Line 2",
    members,
    layout: {
      placed: members.filter((m) => m.din_rail).length,
      rails: cabinets,
      cabinets,
      loose: 0,
      order: true,
      rail: null,
    },
  } as unknown as Station
  apiMock.mockImplementation((path) => {
    if (path.startsWith("/api/devices/"))
      return Promise.resolve({
        results: members.map(
          (m) =>
            ({ id: m.id, name: m.name, device_type: null }) as unknown as Device
        ),
      })
    if (path === "/api/cabinets/k1/")
      return Promise.resolve({ id: "k1", name: "K1" })
    return Promise.reject(new ApiError(404, null))
  })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StationView station={station} canEdit={false} />
    </QueryClientProvider>
  )
}

afterEach(cleanup)

describe("a station in 3D", () => {
  it("is its cabinet, cut to its modules, where all hang in one", async () => {
    show([member("cpu", 1, "k1"), member("di", 2, "k1")])
    expect((await screen.findByTestId("cabinet")).textContent).toBe(
      "K1: cpu,di"
    )
  })

  it("is drawn by itself without a cabinet, an empty slot as a gap", async () => {
    show([member("cpu", 1, null), member("di", 3, null)])
    expect((await screen.findByTestId("station")).textContent).toBe(
      "cpu@15,di@70"
    )
  })

  it("is drawn by itself across cabinets, or with one module loose", async () => {
    show([member("cpu", 1, "k1"), member("di", 2, "k2")])
    expect(await screen.findByTestId("station")).toBeTruthy()
    cleanup()
    show([member("cpu", 1, "k1"), member("di", 2, null)])
    expect(await screen.findByTestId("station")).toBeTruthy()
  })

  it("is drawn by itself where its cabinet can't be read", async () => {
    show([member("cpu", 1, "k9")])
    expect(await screen.findByTestId("station")).toBeTruthy()
  })
})
