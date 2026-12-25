// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"

import { TooltipProvider } from "@/components/ui/tooltip"
import { SiteCertificateCard } from "./site-certificate-card"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { is_superuser: true } }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
}))

let watch = { on: false, alerts_enabled: true, days: [30, 7], tenant: "Acme" }

function show() {
  const status = () => ({
    host: "site.example",
    served: null,
    secret_store: false,
    source: "none",
    auto_renew: true,
    names: [],
    dropped_sha256: "",
    dropped_at: null,
    dropped_reason: "",
    allowed_hosts: [],
    apply: {
      unit_installed: true,
      writable: true,
      drop_dir: "/x",
      pending: false,
      applied: null,
    },
    acme: null,
    watch,
  })
  apiMock.mockImplementation((_path, init) => {
    if (init?.method === "POST")
      watch = { ...watch, ...JSON.parse(init.body as string) }
    return Promise.resolve(status())
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <SiteCertificateCard />
      </TooltipProvider>
    </QueryClientProvider>
  )
}

beforeEach(() => {
  apiMock.mockReset()
  watch = { on: false, alerts_enabled: true, days: [30, 7], tenant: "Acme" }
})
afterEach(cleanup)

it("shows the expiry alert as on after it is switched on", async () => {
  show()
  const sw = await screen.findByRole("switch", { name: "Expiry alert" })
  expect(sw.getAttribute("data-state")).toBe("unchecked")
  expect(screen.queryByText("30 and 7 days before")).toBeNull()
  fireEvent.click(sw)
  await waitFor(() =>
    expect(screen.getByText("30 and 7 days before")).toBeTruthy()
  )
  expect(
    screen
      .getByRole("switch", { name: "Expiry alert" })
      .getAttribute("data-state")
  ).toBe("checked")
})

it("says so when the tenant has certificate alerts off", async () => {
  watch = { ...watch, on: true, alerts_enabled: false }
  show()
  expect(await screen.findByText("off for Acme")).toBeTruthy()
  expect(screen.getByRole("link", { name: "Certificate alerts" })).toBeTruthy()
})
