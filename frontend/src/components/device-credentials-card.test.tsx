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

import type { ConnectHost } from "@/lib/connect-host"
import type { LoginChoice, LoginsHere } from "@/lib/logins"
import { TooltipProvider } from "@/components/ui/tooltip"
import { DeviceCredentialsCard } from "./device-credentials-card"

// The Logins tab: the machine's own logins, the shared ones and the reader's.

const { grants, apiMock, lists } = vi.hoisted(() => {
  const rights: Record<string, string[]> = {}
  const rows: Record<"device" | "shared", unknown[]> = {
    device: [],
    shared: [],
  }
  return { grants: rights, apiMock: vi.fn(), lists: rows }
})

vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { username: "ada", secret_store: "local" },
    canManageDeployment: false,
    canDo: (type: string, action: string) =>
      (grants[type] ?? []).includes(action),
  }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/api-all", () => ({
  apiAll: async (url: string) => ({
    results: url.includes("device-credentials")
      ? lists.device
      : url.includes("shared-credentials")
        ? lists.shared
        : [],
  }),
}))
vi.mock("@/components/host-connect-menu", () => ({
  HostTerminal: ({ open, as }: { open: boolean; as?: string }) =>
    open ? <p>terminal as {as}</p> : null,
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useRouterState: () => ({}),
  Link: ({ children }: { children?: ReactNode }) => <a>{children}</a>,
}))

// Radix measures its checkbox; jsdom has nothing to measure with.
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)

const HOST: ConnectHost = {
  kind: "device",
  id: "d1",
  name: "sw1",
  address: "10.0.0.1",
}

const login = (over: Partial<LoginChoice>): LoginChoice => ({
  choice: "personal:p1",
  source: "personal",
  name: "AD admin",
  username: "adm-ada",
  kind: "ssh_password",
  port: 22,
  problem: "",
  rule: "",
  ...over,
})

let here: LoginsHere
let client: QueryClient

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client = qc
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <DeviceCredentialsCard host={HOST} />
      </TooltipProvider>
    </QueryClientProvider>
  )
}
const part = (name: string) => screen.findByRole("region", { name })

beforeEach(() => {
  for (const k of Object.keys(grants)) delete grants[k]
  lists.device = []
  lists.shared = []
  here = {
    logins: [],
    best: "",
    why: "",
    own: true,
    may_connect: true,
    may_give: true,
    may_save: true,
    keys_only: false,
  }
  apiMock.mockReset()
  apiMock.mockImplementation(async (_url: string, init?: RequestInit) => {
    if (init?.method === "PUT")
      here = {
        ...here,
        logins: here.logins.map((l) => ({ ...l, rule: "picked" as const })),
        best: "personal:p1",
        why: "picked",
      }
    if (init?.method === "DELETE")
      here = {
        ...here,
        logins: here.logins.map((l) => ({ ...l, rule: "" as const })),
        best: "",
        why: "",
      }
    return here
  })
})
afterEach(() => cleanup())

describe("The Logins tab", () => {
  it("picks one of your own for this machine and takes it away again", async () => {
    here.logins = [login({})]
    show()
    const yours = within(await part("Yours"))
    fireEvent.click(yours.getByRole("button", { name: "Use here" }))
    expect(await yours.findByText("picked for it")).toBeTruthy()
    const [url, init] = apiMock.mock.calls.find(
      (c) => (c[1] as RequestInit | undefined)?.method === "PUT"
    ) as [string, RequestInit]
    expect(url).toBe("/api/me/logins/here/?device=d1")
    expect(init.body).toBe('{"login":"p1"}')
    fireEvent.click(yours.getByRole("button", { name: "Stop using here" }))
    expect(await yours.findByRole("button", { name: "Use here" })).toBeTruthy()
  })

  it("connects from the row, and not with one that can't be used", async () => {
    here.logins = [
      login({}),
      login({ choice: "personal:p2", name: "old", problem: "It is too old." }),
    ]
    show()
    const yours = within(await part("Yours"))
    const buttons = yours.getAllByRole("button", { name: "Connect" })
    expect(buttons).toHaveLength(1)
    fireEvent.click(buttons[0])
    expect(await screen.findByText("terminal as personal:p1")).toBeTruthy()
  })

  it("shows what Connect offers to who may not look the lists up", async () => {
    here.logins = [
      login({ choice: "device:c1", source: "device", name: "netadmin" }),
      login({ choice: "shared:s1", source: "shared", name: "ops" }),
    ]
    show()
    expect(within(await part("This device")).getByText("netadmin")).toBeTruthy()
    expect(within(await part("Shared")).getByText("ops")).toBeTruthy()
    expect(within(await part("Yours")).queryByRole("table")).toBeNull()
  })

  it("doesn't mind that the Connect menu was refused the list", async () => {
    here.logins = [login({})]
    show()
    await part("Yours")
    await client.prefetchQuery({
      queryKey: ["device-credentials", "d1"],
      queryFn: () => Promise.reject(new Error("no")),
    })
    expect(await part("Yours")).toBeTruthy()
    expect(screen.queryByText("no")).toBeNull()
  })

  it("lists each login once, and few of many", async () => {
    grants.devicecredential = ["view"]
    lists.device = [
      { id: "c1", name: "netadmin", kind: "ssh_key", username: "n" },
      { id: "c2", name: "web", kind: "https_login", username: "w" },
    ]
    here.logins = [
      login({ choice: "device:c1", source: "device", name: "netadmin" }),
      ...Array.from({ length: 8 }, (_, i) =>
        login({ choice: `personal:p${i}`, name: `login ${i}` })
      ),
    ]
    here.best = "personal:p7"
    here.why = "site"
    show()
    const device = within(await part("This device"))
    expect(device.getAllByText("netadmin")).toHaveLength(1)
    // The web login opens no terminal.
    expect(device.getAllByRole("button", { name: "Connect" })).toHaveLength(1)
    const yours = within(await part("Yours"))
    // The one offered first leads, whatever its name.
    expect(yours.getAllByRole("row")[1].textContent).toContain("login 7")
    expect(yours.getAllByRole("row")).toHaveLength(6)
    fireEvent.click(yours.getByRole("button", { name: "Show all 8" }))
    await waitFor(() => expect(yours.getAllByRole("row")).toHaveLength(9))
  })

  it("has no part for your own where they can't be used", async () => {
    here = { ...here, own: false, may_connect: false, may_save: false }
    show()
    expect(await screen.findByText("No logins you can use here")).toBeTruthy()
    expect(screen.queryByRole("region", { name: "Yours" })).toBeNull()
  })

  it("adds one with this machine picked", async () => {
    show()
    const yours = within(await part("Yours"))
    fireEvent.click(yours.getByRole("button", { name: "Add login" }))
    const dialog = within(await screen.findByRole("dialog"))
    expect(dialog.getByRole("button", { name: "Remove sw1" })).toBeTruthy()
  })

  it("sets a shared login on this host, says why each is here, and stops", async () => {
    grants.sharedcredential = ["view", "change"]
    grants.device = ["change"]
    const shared = (over: object) => ({
      id: "s1",
      name: "ops key",
      kind: "ssh_key",
      username: "ops",
      port: null,
      why: [{ by: "host", name: "", color: "" }],
      ...over,
    })
    lists.shared = [
      shared({}),
      shared({
        id: "s2",
        name: "backup",
        why: [
          { by: "role", name: "Core", color: "" },
          { by: "site", name: "HQ", color: "" },
        ],
      }),
    ]
    show()
    const part2 = within(await part("Shared"))
    expect(part2.getByText("Set on this device")).toBeTruthy()
    expect(part2.getByText("By role Core, site HQ")).toBeTruthy()
    expect(
      part2.getAllByRole("button", { name: "Stop using here" })
    ).toHaveLength(1)
    fireEvent.click(part2.getByRole("button", { name: "Stop using here" }))
    await waitFor(() => {
      const [url, init] = apiMock.mock.calls.find(
        (c) => (c[1] as RequestInit | undefined)?.method === "POST"
      ) as [string, RequestInit]
      expect([url, init.body]).toEqual([
        "/api/monitoring/shared-credentials/s1/hosts/",
        '{"device_ids":["d1"],"remove":true}',
      ])
    })
    fireEvent.click(part2.getByRole("button", { name: "Use a shared login" }))
    fireEvent.click(await screen.findByRole("combobox"))
    // The one that is only here by its rule can still be set by hand.
    expect(await screen.findByRole("option", { name: /backup/ })).toBeTruthy()
    expect(screen.queryByRole("option", { name: /ops key/ })).toBeNull()
  })

  it("offers no shared login to who may not change the host", async () => {
    grants.sharedcredential = ["view", "change"]
    grants.device = ["change"]
    here.may_give = false
    show()
    const shared = within(await part("Shared"))
    expect(shared.getByText(/None is used here yet/)).toBeTruthy()
    expect(shared.queryByRole("button")).toBeNull()
  })
})
