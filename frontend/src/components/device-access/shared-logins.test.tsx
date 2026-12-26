// @vitest-environment jsdom
import type { ReactNode } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { TooltipProvider } from "@/components/ui/tooltip"
import { SharedLogins } from "./shared-logins"

// Where a shared login says which hosts it is for.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(url: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { prefs: {} }, canDo: () => true, isLoading: false }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/api-all", () => ({
  apiAll: async (url: string) => ({
    results: url.includes("device-roles")
      ? [{ id: "r1", name: "Core", color: "" }]
      : url.includes("/api/devices/")
        ? [{ id: "d1", name: "sw1" }]
        : [],
  }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useRouterState: () => ({}),
  Link: ({ children }: { children?: ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/components/list-page-shell", () => ({
  ListPageShell: (p: { add?: ReactNode; children?: ReactNode }) => (
    <div>
      {p.add}
      {p.children}
    </div>
  ),
}))
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)
Element.prototype.scrollIntoView = () => {}

const SCOPE = {
  roles: [],
  device_types: [],
  platforms: [],
  sites: [],
  tags: [],
}
const LOGIN = {
  id: "s1",
  name: "ops key",
  kind: "ssh_key",
  username: "ops",
  port: null,
  secret_set: true,
  secret_provider: "",
  enabled: true,
  weight: 100,
  fall_through: false,
  description: "",
  applies_to_devices: true,
  applies_to_vms: true,
  all_hosts: false,
  scope: SCOPE,
  named_hosts: 0,
  hosts: { count: 0, hidden: 0 },
}

let rows: object[]
const bodies = (part: string) =>
  apiMock.mock.calls
    .filter(([url, init]) => url.endsWith(part) && init?.body)
    .map(
      ([, init]) => JSON.parse(init!.body as string) as Record<string, unknown>
    )

beforeEach(() => {
  rows = [LOGIN]
  apiMock.mockReset()
  apiMock.mockImplementation(async (url, init) => {
    if (url.endsWith("/preview/")) {
      const b = JSON.parse(init!.body as string) as Record<string, string[]>
      const count = b.device_ids.length + b.role_ids.length
      return {
        count,
        sample: count ? [{ kind: "device", id: "d1", name: "sw1" }] : [],
      }
    }
    if (url.endsWith("/hosts/"))
      return { hosts: [{ kind: "device", id: "d1", name: "sw1" }] }
    if (init?.method) return LOGIN
    return { count: rows.length, results: rows }
  })
})
afterEach(() => cleanup())

function show() {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TooltipProvider>
        <SharedLogins />
      </TooltipProvider>
    </QueryClientProvider>
  )
}

describe("A shared login's hosts", () => {
  it("says None until something is chosen, and Any for the rest of a rule", async () => {
    show()
    fireEvent.click(await screen.findByRole("button", { name: "Add hosts" }))
    const box = within(await screen.findByRole("dialog"))
    expect(
      await box.findByText(
        "Not used on any host yet. Choose hosts above, or All hosts."
      )
    ).toBeTruthy()
    expect(box.getAllByText("None")).toHaveLength(7)
    expect(box.queryByText("Any")).toBeNull()

    fireEvent.click(box.getByLabelText("Roles"))
    fireEvent.click(await screen.findByRole("option", { name: "Core" }))
    fireEvent.click(screen.getByRole("button", { name: /^Add/ }))
    await waitFor(() => expect(box.getAllByText("Any")).toHaveLength(4))
    expect(box.getAllByText("None")).toHaveLength(2)
    expect(box.getAllByText("Add more")).toHaveLength(1)
    fireEvent.click(await box.findByRole("button", { name: "1 host" }))
    expect(await screen.findByText("sw1")).toBeTruthy()
  })

  it("keeps the hosts it was set on by hand when it is saved", async () => {
    rows = [{ ...LOGIN, named_hosts: 1 }]
    show()
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }))
    const box = within(await screen.findByRole("dialog"))
    expect(await box.findByRole("button", { name: "Remove sw1" })).toBeTruthy()
    fireEvent.click(box.getByRole("button", { name: "Save" }))
    await waitFor(() => expect(bodies("/s1/")).toHaveLength(1))
    expect(bodies("/s1/")[0]).toMatchObject({
      device_ids: ["d1"],
      virtual_machine_ids: [],
    })
  })

  it("starts with the number of hosts, then what decides it", async () => {
    rows = [
      {
        ...LOGIN,
        named_hosts: 2,
        hosts: { count: 3, hidden: 0 },
        scope: { ...SCOPE, roles: [{ id: "r1", name: "Core", color: "" }] },
      },
    ]
    show()
    const count = await screen.findByText("3 hosts")
    expect(count.tagName).toBe("A")
    expect(count.closest("td")!.textContent).toBe("3 hostsCore2 set by hand")
  })
})
