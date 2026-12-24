// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"

import type * as ApiModule from "@/lib/api"
import type { DiscoveryFinding } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { FoundHint, FoundPlatformHint, WithFound } from "./found-value"

const calls: [string, string, unknown][] = []
let mayAdd = true
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof ApiModule>()),
  api: (path: string, init?: RequestInit) => {
    // Only what is written.
    if (init?.method)
      calls.push([
        init.method,
        path,
        init.body ? JSON.parse(String(init.body)) : null,
      ])
    return Promise.resolve(
      path === "/api/platforms/"
        ? { id: "p9", name: "Windows 11 26H2" }
        : { created: [], already: [], refused: [], done: [] }
    )
  },
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { datetime: null }, canDo: () => mayAdd }),
}))

const at = "2026-12-24T00:00:00Z"
const platform = (over: Partial<DiscoveryFinding["proposal"]> = {}) =>
  ({
    id: "platform:device:d1",
    kind: "platform",
    place: "platform",
    host: { kind: "device", id: "d1", name: "pc" },
    title: "Set platform to Windows 11 26H2",
    proposal: {
      platform: null,
      platform_name: "Windows 11 26H2",
      eol: { product: "windows", cycle: "11-26h2-w" },
      manufacturer_id: "m1",
      ...over,
    },
    os: { os_id: "windows", version_id: "", pretty_name: "", collected_at: at },
    confidence: "high",
    ignored: false,
    can_accept: true,
    evidence: [],
  }) as DiscoveryFinding
const serial = {
  ...platform(),
  id: "serial:device:d1:x",
  kind: "serial",
  place: "serial_number",
  os: undefined,
  proposal: {
    value: "ABC1",
    current: "MINE",
    sources: [{ source: "zabbix", label: "Zabbix", seen_at: at }],
  },
} as DiscoveryFinding

function show(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>{ui}</TooltipProvider>
    </QueryClientProvider>
  )
}

afterEach(() => {
  cleanup()
  calls.length = 0
  mayAdd = true
})

describe("beside a recorded value", () => {
  it("shows both, with the source, and accepts only on a press", async () => {
    show(
      <WithFound findings={[serial, platform()]} place="serial_number">
        MINE
      </WithFound>
    )
    screen.getByText("MINE")
    screen.getByText("ABC1")
    screen.getByText(/^Zabbix/)
    expect(screen.queryByText("Windows 11 26H2")).toBeNull()
    expect(calls).toEqual([])
    fireEvent.click(screen.getByRole("button", { name: "Accept" }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0][2]).toMatchObject({ ids: ["serial:device:d1:x"] })
  })

  it("says which login follows the platform", () => {
    show(
      <WithFound
        findings={[{ ...platform(), logins: ["Windows PCs"] }]}
        place="platform"
      >
        -
      </WithFound>
    )
    screen.getByText("Danbyte will then sign in to this host with Windows PCs")
  })
})

describe("in the edit form", () => {
  it("fills the field, and goes once the value is there", () => {
    const use = vi.fn()
    show(
      <FoundHint
        findings={[serial]}
        place="serial_number"
        value="MINE"
        onUse={use}
      />
    )
    fireEvent.click(screen.getByRole("button", { name: "Use" }))
    expect(use).toHaveBeenCalledWith("ABC1")
    expect(calls).toEqual([])
    cleanup()
    show(
      <FoundHint
        findings={[serial]}
        place="serial_number"
        value="ABC1"
        onUse={use}
      />
    )
    expect(screen.queryByText("ABC1")).toBeNull()
  })

  it("picks a platform that is there without writing", () => {
    const use = vi.fn()
    show(
      <FoundPlatformHint
        findings={[platform({ platform: { id: "p1", name: "Windows 11" } })]}
        value={null}
        onUse={use}
      />
    )
    fireEvent.click(screen.getByRole("button", { name: "Use" }))
    expect(use).toHaveBeenCalledWith("p1")
    expect(calls).toEqual([])
  })

  it("adds a missing platform with its dates, then picks it", async () => {
    const use = vi.fn()
    show(
      <FoundPlatformHint
        findings={[platform()]}
        value={null}
        scope={{ owning_site_id: "s1" }}
        onUse={use}
      />
    )
    fireEvent.click(screen.getByRole("button", { name: "Add and use" }))
    await waitFor(() => expect(use).toHaveBeenCalledWith("p9"))
    expect(calls).toEqual([
      [
        "POST",
        "/api/platforms/",
        {
          owning_site_id: "s1",
          name: "Windows 11 26H2",
          manufacturer_id: "m1",
        },
      ],
      [
        "PUT",
        "/api/eol/platforms/p9/",
        { source: "endoflife_date", product: "windows", cycle: "11-26h2-w" },
      ],
    ])
  })

  it("says what is missing to a user who may not add platforms", () => {
    mayAdd = false
    show(
      <FoundPlatformHint findings={[platform()]} value={null} onUse={vi.fn()} />
    )
    screen.getByText("You need permission to add this platform.")
    expect(screen.queryByRole("button")).toBeNull()
  })
})
