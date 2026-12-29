// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"

import type {
  InventoryHostResult,
  InventoryProfile,
  InventoryScopeHost,
  PendingHostKey,
} from "@/lib/api"
import {
  buildInventoryHostResultColumns,
  buildInventoryScopeHostColumns,
  buildPendingHostKeyColumns,
} from "@/components/columns/inventory-columns"
import { ProfileDialog } from "@/components/discovery/profile-dialog"
import { TooltipProvider } from "@/components/ui/tooltip"

const apiMock = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", async (orig) => ({
  ...(await orig<object>()),
  useMe: () => ({ canDo: () => false, me: {} }),
}))
vi.mock("@/lib/save-object", async (orig) => ({
  ...(await orig<object>()),
  usePlanTarget: () => null,
}))
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)

const saved = (over: Partial<InventoryProfile>) =>
  ({
    id: "p1",
    name: "Cloud",
    kinds: ["inventory"],
    runs_on: "server",
    use_public_address: false,
    authorisation: "Change 43",
    authorised: true,
    ports: [],
    scope: {
      sites: [],
      prefixes: [],
      devices: [],
      virtual_machines: [{ id: "v1", name: "vm-one" }],
      regions: [],
      vrfs: [],
      platforms: [],
      device_types: [],
      device_roles: [],
      global: false,
    },
    ...over,
  }) as unknown as InventoryProfile

const open = (over: Partial<InventoryProfile> = {}) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <ProfileDialog open onOpenChange={() => {}} profile={saved(over)} />
      </TooltipProvider>
    </QueryClientProvider>
  )

const box = () =>
  screen.getByRole<HTMLButtonElement>("checkbox", {
    name: /^Use the public address/,
  })

const save = async () => {
  fireEvent.click(screen.getByRole("button", { name: "Save" }))
  const call = () =>
    apiMock.mock.calls.find(
      ([, o]) => (o as RequestInit | undefined)?.method === "PATCH"
    )
  await waitFor(() => expect(call()).toBeTruthy())
  return JSON.parse((call()![1] as RequestInit).body as string) as Record<
    string,
    unknown
  >
}

beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockImplementation((url: string) =>
    Promise.resolve(
      url.includes("settings")
        ? { logins: true, nmap: { enabled: false } }
        : { results: [], count: 0 }
    )
  )
})
afterEach(cleanup)

describe("the switch in the profile", () => {
  it("is off, and says that turning it on needs a new authorisation", async () => {
    open()
    expect(box().getAttribute("aria-checked")).toBe("false")
    expect(screen.queryByText(/doesn't run until you do/)).toBeNull()
    fireEvent.click(box())
    expect(screen.getByText(/doesn't run until you do/)).toBeTruthy()
    expect((await save()).use_public_address).toBe(true)
  })

  it("is off on an Outpost, with the reason", async () => {
    open({ runs_on: "host", use_public_address: true })
    expect(box().disabled).toBe(true)
    expect(box().getAttribute("aria-checked")).toBe("false")
    expect(screen.getByText(/Only when it runs on the server/)).toBeTruthy()
    expect((await save()).use_public_address).toBe(false)
  })
})

describe("the address that is used", () => {
  function cell<T>(columns: ColumnDef<T, unknown>[], id: string, row: unknown) {
    const col = columns.find((c) => c.id === id)!
    const draw = col.cell as (ctx: unknown) => React.ReactNode
    return render(
      <TooltipProvider>{draw({ row: { original: row } })}</TooltipProvider>
    )
  }
  const tables = {
    results: () => buildInventoryHostResultColumns() as ColumnDef<unknown>[],
    scope: () => buildInventoryScopeHostColumns() as ColumnDef<unknown>[],
    keys: () => buildPendingHostKeyColumns() as ColumnDef<unknown>[],
  }

  it.each(Object.keys(tables) as (keyof typeof tables)[])(
    "is marked as the public one in the table of %s",
    async (name) => {
      const row: Partial<
        InventoryHostResult & InventoryScopeHost & PendingHostKey
      > = { address: "203.0.113.9", inside_address: "10.0.0.4" }
      cell(tables[name](), "address", row)
      expect(screen.getByText("203.0.113.9")).toBeTruthy()
      fireEvent.focus(screen.getByText("NAT"))
      await waitFor(() =>
        expect(
          screen.getAllByText("The public address of 10.0.0.4").length
        ).toBeGreaterThan(0)
      )
      cleanup()
      cell(tables[name](), "address", {
        address: "10.0.0.4",
        inside_address: "",
      })
      expect(screen.queryByText("NAT")).toBeNull()
    }
  )

  it("comes with the whole reason why a host isn't read", () => {
    const message =
      "The SSH host key is not accepted for the public address. Accept it under Host keys, then run again."
    cell(tables.results(), "message", { message, can_accept_key: "root" })
    expect(screen.getByText(/then run again/).className).not.toContain("clamp")
    cleanup()
    cell(tables.scope(), "message", { message })
    expect(screen.getByText(message)).toBeTruthy()
  })
})
