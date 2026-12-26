// @vitest-environment jsdom
import type { ReactNode } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { SharedCredential } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { SharedLoginHostsTab } from "./shared-login-hosts"
import { ruleInWords } from "./why-here"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(url: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { prefs: {} }, canDo: () => true }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useRouterState: () => ({}),
  Link: ({ children }: { children?: ReactNode }) => <a>{children}</a>,
}))
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)

const LOGIN = {
  id: "s1",
  name: "ops",
  kind: "ssh_key",
  all_hosts: false,
  applies_to_devices: true,
  applies_to_vms: true,
  scope: { roles: [], device_types: [], platforms: [], sites: [], tags: [] },
} as unknown as SharedCredential
const host = (over: object) => ({
  id: "d1",
  kind: "device",
  name: "sw1",
  address: "10.0.0.1",
  role: null,
  site: null,
  platform: null,
  why: [{ by: "host", name: "", color: "" }],
  by_hand: true,
  may_change: true,
  last_used_at: null,
  times_used: 0,
  key: "not_accepted",
  ...over,
})
let answer: object

beforeEach(() => {
  answer = {
    count: 2,
    total: 2,
    hidden: 4,
    page: 1,
    results: [
      host({}),
      host({
        id: "d2",
        name: "sw2",
        why: [{ by: "role", name: "Core", color: "" }],
        by_hand: false,
        key: "accepted",
      }),
    ],
    facets: { kind: [], site: [], role: [] },
  }
  apiMock.mockReset()
  apiMock.mockImplementation(async (_u, init) =>
    init?.method ? { changed: 1 } : answer
  )
})
afterEach(() => cleanup())
const show = () =>
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TooltipProvider>
        <SharedLoginHostsTab login={LOGIN} onAdd={() => {}} />
      </TooltipProvider>
    </QueryClientProvider>
  )

describe("the hosts of a shared login", () => {
  it("says why, counts the ones out of sight, and stops the ones set by hand", async () => {
    show()
    expect(await screen.findByText("Set on this device")).toBeTruthy()
    expect(screen.getByText("By role Core")).toBeTruthy()
    expect(screen.getByText("and 4 you can't see")).toBeTruthy()
    expect(screen.getByText("Not accepted")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Stop using here" }))
    await waitFor(() =>
      expect(
        apiMock.mock.calls.find(([, init]) => init?.method === "POST")
      ).toEqual([
        "/api/monitoring/shared-credentials/s1/hosts/",
        { method: "POST", body: '{"device_ids":["d1"],"remove":true}' },
      ])
    )
  })

  it("has a way to add hosts when there are none", async () => {
    answer = { ...answer, count: 0, total: 0, hidden: 0, results: [] }
    show()
    expect(await screen.findByText("Not used on any host yet")).toBeTruthy()
    expect(screen.getByRole("button", { name: "Add hosts" })).toBeTruthy()
  })

  it("puts the rule in words", () => {
    const one = (name: string) => ({ id: name, name, color: "" })
    expect(ruleInWords(LOGIN)).toBe("")
    expect(
      ruleInWords({ ...LOGIN, all_hosts: true, applies_to_vms: false })
    ).toBe("All hosts, devices only")
    expect(
      ruleInWords({
        ...LOGIN,
        scope: {
          ...LOGIN.scope,
          roles: [one("Core"), one("Access")],
          sites: [one("HQ")],
        },
      })
    ).toBe("Role Core or Access, and site HQ")
  })
})
