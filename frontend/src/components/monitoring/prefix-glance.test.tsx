// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { AddressState, MonitoringBoard } from "@/lib/api"
import { PrefixMonitoringGlance } from "@/components/monitoring/prefix-glance"

const { go, state } = vi.hoisted(() => ({
  go: vi.fn(),
  state: { used: true, prefs: {} as object },
}))
vi.mock("@tanstack/react-router", async (real) => ({
  ...(await real<object>()),
  useNavigate: () => go,
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { monitoring_used: state.used },
    can: () => false,
    canDo: () => false,
  }),
}))
vi.mock("@/lib/use-user-prefs", () => ({
  useUserPrefs: () => ({ values: state.prefs }),
}))

const row = (n: number) => ({
  id: String(n),
  ip_address: `10.0.4.${n}`,
  name: "",
  status: "down" as AddressState,
  since: null,
})
let board: MonitoringBoard
beforeEach(() => {
  state.used = true
  state.prefs = {}
  go.mockClear()
  board = {
    kind: "addresses",
    network: "10.0.4.0/24",
    size: 256,
    cells: [[1, "1", "down", "", null, ["down"]]],
    problems: [1, 2, 3, 4, 5].map(row),
    problem_count: 7,
    checked: 9,
    up: 2,
    total: 9,
    fine_since: null,
    counts: { down: 7, up: 2 },
  }
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(new Response(JSON.stringify(board))))
  )
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})
const show = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PrefixMonitoringGlance prefixId="p1" />
    </QueryClientProvider>
  )
const asked = () =>
  vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes("glance"))

it("has the counts, three problems and the squares, all with a way on", async () => {
  show()
  await screen.findByText("Monitoring")
  expect(screen.getAllByText(/^10\.0\.4\.\d$/)).toHaveLength(3)
  fireEvent.click(screen.getByRole("button", { name: "4 more" }))
  fireEvent.click(screen.getByRole("button", { name: /^Up\s*2$/ }))
  fireEvent.click(screen.getByRole("button", { name: "10.0.4.1, down" }))
  expect(go.mock.calls.map(([to]) => [to.to, to.search])).toEqual([
    ["/prefixes/$id", { tab: "monitoring", state: "problem" }],
    ["/prefixes/$id", { tab: "monitoring", state: "up" }],
    ["/ips/$id", { tab: "monitoring" }],
  ])
})

it("leaves out the squares for who hid them, and says what stopped discovery", async () => {
  state.prefs = { monitoring_board: false }
  board = { ...board, discovery: { why: { code: "job_off" }, engine: null } }
  show()
  await screen.findByText("Monitoring")
  expect(screen.queryByRole("button", { name: "10.0.4.1, down" })).toBeNull()
  expect(screen.getByText(/Ask your administrator/)).toBeTruthy()
})

it("is not there when nothing is monitored, and then doesn't ask", async () => {
  board = { ...board, checked: 0 }
  const { container } = show()
  await waitFor(() => expect(asked()).toHaveLength(1))
  expect(container.innerHTML).toBe("")
  cleanup()
  state.used = false
  show()
  await new Promise((r) => setTimeout(r, 20))
  expect(asked()).toHaveLength(1)
})
