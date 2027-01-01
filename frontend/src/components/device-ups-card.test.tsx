// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"

import type { DeviceUps } from "@/lib/api"

const UPS: DeviceUps = {
  kind: "ups",
  strings: 1,
  wh: 4400,
  batteries: [
    {
      device: { id: "u", name: "ups-1" },
      strings: 1,
      wh: 4400,
      incomplete: [],
    },
    {
      device: null,
      strings: 0,
      wh: 0,
      incomplete: [{ group: "String 2", fitted: 2, bays: 4 }],
    },
  ],
  replace_by: null,
  rated_kw: 20,
  frame_kw: 30,
  power_modules: 2,
  one_lost_kw: 10,
  load: {
    allocated_w: 12000,
    maximum_w: 12000,
    devices: 3,
    no_draw: 0,
    open_feeds: 0,
  },
  load_pct: 60,
  runtime: { minutes: 44, at_least: true },
  runtime_full: null,
  has_table: true,
  panels: [],
}

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: vi.fn(() => Promise.resolve({ ups: UPS })),
}))
vi.mock("@/lib/datetime", async (orig) => ({
  ...(await orig<object>()),
  useDateFormat: () => ({
    today: "2027-01-01",
    formatDate: (d: string) => d,
  }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))

afterEach(cleanup)

it("says what is left, and never names a hidden cabinet", async () => {
  const { DeviceUpsCard } = await import("@/components/device-ups-card")
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DeviceUpsCard deviceId="u" />
    </QueryClientProvider>
  )
  expect(await screen.findByText("20 kW, 2 power modules")).toBeTruthy()
  expect(screen.getByText("Less than the load")).toBeTruthy()
  expect(screen.getByText("at least 44 min at this load")).toBeTruthy()
  expect(screen.getByText("2 of 4 fitted")).toBeTruthy()
  expect(screen.getByText("in a hidden cabinet")).toBeTruthy()
  expect(screen.getByText("Hidden")).toBeTruthy()
})
