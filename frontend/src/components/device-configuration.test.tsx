// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import {
  ConfigRuleLines,
  FoundLines,
} from "@/components/compliance/config-lines"
import { lineSearch } from "@/components/compliance/use-config-marks"
import { VmConfigBackups } from "@/components/oxidized/device-config-backups"
import { ApiError } from "@/lib/api"

import { DeviceConfiguration, partsInOrder } from "./device-configuration"

const api = vi.hoisted(() => vi.fn())
const may = vi.hoisted(() => ({ config: true }))
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), api }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { username: "x" },
    canDo: (_type: string, action: string) =>
      action !== "view_config" || may.config,
  }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useSearch: () => ({}),
  Link: ({
    children,
    to,
    search,
  }: {
    children: ReactNode
    to: string
    search: object
  }) => <a href={`${to}?${JSON.stringify(search)}`}>{children}</a>,
}))

const LINK = { id: "l", connection_name: "O", full_name: "sw1" }
const VERSION = {
  id: "v",
  source: "manual",
  created_at: "2026-01-01T00:00:00Z",
  created_by_name: "",
  file_name: "",
  note: "",
  size: 1,
}

function answers({
  oxidized = true,
  link = true,
  stored = true,
  checked = "",
}) {
  api.mockImplementation((url: string) => {
    if (url.includes("/integrations/enabled/"))
      return Promise.resolve({ oxidized })
    if (url.includes("config-marks"))
      return Promise.resolve({
        text_id: "",
        source: checked,
        why: "",
        rules: [
          {
            id: "r",
            extra: [9],
            under: [[4, [0]]],
            other: [],
            top: [],
            texts: [],
          },
        ],
        unknown: 0,
      })
    if (url.includes("config-lines"))
      return Promise.resolve({
        source: "oxidized",
        config_at: "2026-01-01T00:00:00Z",
        missing: [],
        missing_count: 0,
        extra: [{ in: [], line: "ip http server", n: 9 }],
        extra_count: 1,
      })
    if (/oxidized\/[a-z-]+\/d\/$/.test(url))
      return Promise.resolve({ links: link ? [LINK] : [] })
    if (url.includes("/versions/"))
      return Promise.resolve({ results: [], history: false })
    if (url.includes("/oxidized/"))
      return Promise.resolve({ config: "hostname sw1", lines: 1, text_id: "a" })
    if (url.endsWith("/stored-configs/"))
      return Promise.resolve({ results: stored ? [VERSION] : [], count: 0 })
    if (url.includes("/stored-configs/"))
      return Promise.resolve({ ...VERSION, config: "x", text_id: "b" })
    return Promise.reject(new ApiError(404, "x", ""))
  })
}

const wrap = (node: ReactNode) =>
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      {node}
    </QueryClientProvider>
  )
const titles = () =>
  screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)
async function open(with_: Parameters<typeof answers>[0]) {
  answers(with_)
  wrap(<DeviceConfiguration deviceId="d" deviceName="sw1" />)
  await screen.findByText("Config drift")
}

beforeEach(() => {
  may.config = true
  Range.prototype.getClientRects = () => [] as unknown as DOMRectList
  Range.prototype.getBoundingClientRect = () => new DOMRect()
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("the order", () => {
  it("has the one that is checked first", () => {
    const both = new Set(["oxidized", "stored"] as const)
    expect(partsInOrder("", both)).toEqual(["oxidized", "stored", "report"])
    expect(partsInOrder("stored", both)[0]).toBe("stored")
    expect(partsInOrder("report", both)).toEqual([
      "report",
      "oxidized",
      "stored",
    ])
    expect(partsInOrder("", new Set(["stored"] as const))[0]).toBe("stored")
    expect(partsInOrder("", new Set(["report"] as const))[0]).toBe("report")
    expect(partsInOrder("", new Set(["stored", "report"] as const))).toEqual([
      "stored",
      "oxidized",
      "report",
    ])
  })

  it("is the same on the page", async () => {
    await open({ checked: "stored" })
    expect(titles()).toEqual([
      "Stored config· 1",
      "Config backup",
      "Config drift",
    ])
  })
})

describe("without a configuration", () => {
  it("is one line with Add config", async () => {
    await open({ link: false, stored: false })
    expect(titles()).toEqual(["Configuration", "Config drift"])
    screen.getByText(
      "No configuration yet. No Oxidized node is linked to this device."
    )
    screen.getByRole("button", { name: "Add config" })
  })

  it("says nothing of Oxidized where it is off", async () => {
    await open({ oxidized: false, stored: false })
    screen.getByText("No configuration yet.")
  })

  it("keeps Add config under a backup", async () => {
    await open({ stored: false })
    expect(titles()).toEqual(["Config backup", "Stored config", "Config drift"])
    screen.getByRole("button", { name: "Add config" })
  })

  it("is one line on a VM too", async () => {
    answers({ link: false })
    wrap(<VmConfigBackups vmId="d" />)
    await screen.findByText(
      "No Oxidized node is linked to this virtual machine."
    )
  })
})

it("reads no configuration without the right", async () => {
  may.config = false
  await open({})
  expect(titles()).toEqual(["Config drift"])
  expect(api.mock.calls.map(([url]) => url as string).join()).not.toMatch(
    /oxidized|stored-configs|marks/
  )
})

it.each([
  ["device", "/devices/$id"],
  ["virtualmachine", "/virtual-machines/$id"],
] as const)("links the lines of a rule to the tab (%s)", async (type, to) => {
  answers({})
  wrap(<ConfigRuleLines ruleId="r" type={type} id="d" />)
  const href = (line: number) =>
    `${to}?${JSON.stringify({ tab: "config", line })}`
  expect((await screen.findByText("9")).getAttribute("href")).toBe(href(9))
  await vi.waitFor(() =>
    expect(screen.getByText("Show in configuration").getAttribute("href")).toBe(
      href(4)
    )
  )
})

it("takes only a line number from the address", () => {
  expect(lineSearch("12")).toEqual({ line: 12 })
  for (const bad of [undefined, "x", 0, -1, 1.5])
    expect(lineSearch(bad)).toEqual({})
})

it("says what a line must be, once for a line", () => {
  const line = (n: number, now: string, want: string) => ({
    in: ["line vty 0 4"],
    line: want,
    now,
    n,
  })
  wrap(
    <FoundLines
      of={{ type: "device", id: "d" }}
      found={{
        state: "failed",
        detail: "",
        source: "oxidized",
        config_at: null,
        missing: [
          line(3, "transport input telnet ssh", "transport input ssh"),
          line(4, "exec-timeout 0 0", "exec-timeout 5 0"),
        ],
        missing_count: 2,
        extra: [
          { in: ["line vty 0 4"], line: "transport input telnet ssh", n: 3 },
        ],
        extra_count: 1,
        absent: [],
        blocks: null,
      }}
    />
  )
  const list = (title: string) =>
    screen.getByRole("heading", { name: title }).parentElement!.parentElement!
      .textContent
  expect(list("Missing")).not.toContain("Must be")
  expect(list("Another value")).toContain(
    "4 exec-timeout 0 0Must be exec-timeout 5 0"
  )
  expect(list("Another value")).not.toContain("transport")
  expect(list("Not allowed")).toContain("Must be transport input ssh")
})
