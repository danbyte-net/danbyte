// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { BackgroundRun, Tenant } from "@/lib/api"
import { TenantDeleteDialog } from "./tenant-delete-dialog"
import { TenantDeletingGate } from "./tenant-deleting"

// A large tenant is deleted in the background (#623): the dialog goes on to
// show how far it is, and whoever is in the tenant is told.

const { apiMock, me } = vi.hoisted(() => {
  const mine: Record<string, unknown> = {}
  return { apiMock: vi.fn(), me: mine }
})
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
  backgroundRuns: (q: string) => apiMock(`/api/background-runs/${q}`),
  backgroundRun: (id: string) => apiMock(`/api/background-runs/${id}/`),
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me }) }))

const TENANT = {
  id: "t1",
  name: "Acme",
  slug: "acme",
  is_active: true,
  site_count: 2,
  prefix_count: 3,
  vlan_count: 0,
  ip_count: 4,
} as Tenant
const run = (over: Partial<BackgroundRun>) =>
  ({
    id: "r1",
    kind: "tenant_delete",
    title: "Acme",
    object_id: "t1",
    state: "running",
    done: 100,
    total: 20000,
    counts: {},
    issues: [],
    detail: "",
    ...over,
  }) as BackgroundRun

let now: BackgroundRun
let answer: unknown
beforeEach(() => {
  now = run({})
  answer = { run: now }
  for (const key of Object.keys(me)) delete me[key]
  apiMock.mockReset()
  apiMock.mockImplementation(async (path: string, init?: RequestInit) => {
    if (init?.method === "DELETE") return answer
    if (path.startsWith("/api/background-runs/r1")) return now
    if (path.startsWith("/api/background-runs/")) return [now]
    if (path.startsWith("/api/tenants/?picker=1"))
      return { count: 1, results: [{ ...TENANT, id: "t2", name: "Other" }] }
    throw new Error(`unexpected ${path}`)
  })
})
afterEach(cleanup)

const shown = (ui: React.ReactNode) => (
  <QueryClientProvider
    client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
  >
    {ui}
  </QueryClientProvider>
)

describe("TenantDeleteDialog", () => {
  function del(onOpenChange = vi.fn()) {
    render(
      shown(<TenantDeleteDialog tenant={TENANT} onOpenChange={onOpenChange} />)
    )
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Acme" } })
    fireEvent.click(screen.getByRole("button", { name: "Delete tenant" }))
    return onOpenChange
  }

  it("shows how far a large one is, and stays until it is closed", async () => {
    const onOpenChange = del()
    await screen.findByText("100 of 20,000")
    expect(onOpenChange).not.toHaveBeenCalled()
    fireEvent.click(screen.getAllByRole("button", { name: "Close" })[0])
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it("closes when a small one is gone at once", async () => {
    answer = undefined
    const onOpenChange = del()
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it("opens on the run of one that is being deleted", async () => {
    render(
      shown(
        <TenantDeleteDialog
          tenant={{ ...TENANT, deleting: true }}
          onOpenChange={vi.fn()}
        />
      )
    )
    await screen.findByText("100 of 20,000")
  })
})

describe("TenantDeletingGate", () => {
  const gate = (pathname: string) => (
    <TenantDeletingGate pathname={pathname}>
      <p>the page</p>
    </TenantDeletingGate>
  )

  it("tells who is in it, and keeps saying so when it is gone", async () => {
    me.tenant_deleting = { id: "t1", name: "Acme" }
    const qc = new QueryClient()
    const at = (path: string) => (
      <QueryClientProvider client={qc}>{gate(path)}</QueryClientProvider>
    )
    const { rerender } = render(at("/devices"))
    screen.getByText("Acme is being deleted.")
    expect(screen.queryByText("the page")).toBeNull()
    rerender(at("/tenants"))
    screen.getByText("the page")
    me.tenant_deleting = null
    me.active_tenant = { id: "t2", name: "Other", slug: "other" }
    rerender(at("/devices"))
    screen.getByText("Acme was deleted.")
    // Open again: it was not deleted.
    me.active_tenant = { id: "t1", name: "Acme", slug: "acme" }
    rerender(at("/devices"))
    screen.getByText("the page")
  })

  it("is not there otherwise", () => {
    me.active_tenant = { id: "t1", name: "Acme", slug: "acme" }
    render(shown(gate("/devices")))
    screen.getByText("the page")
  })
})
