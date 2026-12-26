// @vitest-environment jsdom
import type { ReactNode } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { DiscoveryFinding } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"

const calls: { url: string; body?: { ids: string[] } }[] = []
const answer = vi.hoisted(() => ({ accept: {} as unknown, all: 0 }))

vi.mock("@tanstack/react-router", async () => ({
  ...(await vi.importActual<object>("@tanstack/react-router")),
  Link: ({ children }: { children: ReactNode }) => <a href="#x">{children}</a>,
  useNavigate: () => () => undefined,
  useSearch: () => ({}),
}))
vi.mock("@/lib/api", async () => ({
  ...(await vi.importActual<object>("@/lib/api")),
  api: (url: string, init?: { body?: string }) => {
    calls.push({ url, body: init?.body ? JSON.parse(init.body) : undefined })
    if (url.includes("/accept/")) return Promise.resolve(answer.accept)
    if (url === "/api/discovery/findings/?page_size=1")
      return Promise.resolve({ results: [], count: answer.all })
    return Promise.resolve({ results: [], count: 0, perms: [] })
  },
}))
vi.mock("@/lib/use-url-tab", async () => {
  const { useState } = await import("react")
  return { useUrlTab: (first: string) => useState(first) }
})
const rows = vi.hoisted(() => ({ list: [] as unknown[] }))
vi.mock("@/lib/api-all", () => ({
  apiAll: () =>
    Promise.resolve({
      results: rows.list,
      count: rows.list.length,
      totals: {},
    }),
}))
vi.mock("@/components/table-filters", () => ({
  useUrlTableFilters: (columns: unknown, data: unknown) => ({
    rail: null,
    filteredRows: data,
    columns,
  }),
}))

import { FindingsPanel } from "./findings-panel"

const finding = (over: Partial<DiscoveryFinding>): DiscoveryFinding => ({
  id: "service:1",
  kind: "service",
  host: { kind: "device", id: "d1", name: "pc" },
  title: "Add service ssh (tcp/22)",
  proposal: { name: "ssh", protocol: "tcp", port: 22 },
  confidence: "high",
  ignored: false,
  can_accept: true,
  place: "software",
  evidence: [],
  ...over,
})

const show = (scope?: { profile?: string; run?: string }) =>
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TooltipProvider>
        <FindingsPanel scope={scope} />
      </TooltipProvider>
    </QueryClientProvider>
  )

beforeEach(() => {
  calls.length = 0
  rows.list = [
    finding({}),
    finding({
      id: "software:1",
      kind: "software",
      proposal: { application: null, application_name: "OpenSSH" },
    }),
  ]
})
afterEach(cleanup)

const tickAll = async () => {
  await screen.findByText("ssh")
  fireEvent.click(screen.getAllByRole("checkbox")[0])
}

describe("what was accepted", () => {
  it("is taken back after a question, and stays ignored", async () => {
    show()
    rows.list = [
      {
        id: "a1",
        kind: "service",
        title: "Add service http (tcp/80)",
        confidence: "high",
        host: { kind: "device", id: "d1", name: "pc" },
        automatic: true,
        profile: "Office ports",
        accepted_by: "ed",
        accepted_at: "2026-12-23T10:00:00Z",
      },
    ]
    fireEvent.click(screen.getByRole("button", { name: "Accepted" }))
    await screen.findByText("Office ports")
    expect(screen.getByText("Automatically")).toBeTruthy()
    fireEvent.click(screen.getAllByRole("checkbox")[0])
    fireEvent.click(await screen.findByRole("button", { name: "Take back 1" }))
    expect(calls.some((c) => c.url.includes("take-back"))).toBe(false)
    fireEvent.click(await screen.findByRole("button", { name: "Take back" }))
    await waitFor(() =>
      expect(calls.find((c) => c.url.includes("take-back"))?.body).toEqual({
        ids: ["a1"],
        ignore: true,
      })
    )
  })
})

describe("accepting what is ticked", () => {
  it("is off until something is ticked", async () => {
    show()
    // The first is the bar's, the others are the rows'.
    const [button] = await screen.findAllByRole("button", { name: "Accept" })
    expect((button as HTMLButtonElement).disabled).toBe(true)
  })

  it("takes different kinds in one go and keeps the refused ones ticked", async () => {
    answer.accept = {
      created: [{ finding: "service:1", kind: "service", accepted: "a1" }],
      already: [],
      refused: [
        {
          id: "software:1",
          title: "",
          reason: "You need permission to add installed software.",
        },
      ],
    }
    show()
    await tickAll()
    fireEvent.click(await screen.findByRole("button", { name: "Accept 2" }))
    await screen.findByText("You need permission to add installed software.")
    const sent = calls.filter((c) => c.url.includes("/accept/"))
    expect(sent).toHaveLength(1)
    expect(sent[0].body?.ids).toEqual(["service:1", "software:1"])
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Accept 1" })).toBeTruthy()
    )
  })

  it("counts only what the reader may accept", async () => {
    rows.list = [finding({}), finding({ id: "service:2", can_accept: false })]
    show()
    await screen.findAllByText("ssh")
    fireEvent.click(screen.getAllByRole("checkbox")[0])
    await screen.findByRole("button", { name: "Accept 1" })
  })
})

describe("an application without an end-of-life product", () => {
  it("says which product, for what and on how many hosts", async () => {
    const eol = (id: string, name: string, label: string, over = {}) =>
      finding({
        id,
        kind: "eol",
        host: null,
        proposal: {
          application: { id: "a", name },
          product: { source: "endoflife_date", name: "x", label },
          hosts: 1200,
        },
        ...over,
      })
    rows.list = [
      eol("eol:1", "nginx", "nginx"),
      eol("eol:2", "httpd", "Apache HTTP Server", {
        packages: [
          {
            kind: "device",
            id: "d1",
            name: "web1",
            package: "httpd",
            version: "2.4",
          },
        ],
      }),
    ]
    show()
    await screen.findByText("nginx")
    screen.getByText("httpd: Apache HTTP Server")
    expect(screen.getAllByText("Set end-of-life product")).toHaveLength(2)
    expect(screen.getAllByText(/1,?200 hosts/)).toHaveLength(2)
    expect(screen.getAllByText("Installed software")).toHaveLength(2)
  })
})

describe("a host that runs an Outpost", () => {
  it("says where the Outpost calls from", async () => {
    rows.list = [
      finding({
        id: "software:outpost:device:d1",
        kind: "software",
        proposal: {
          application: null,
          application_name: "Danbyte Outpost",
          version: "0.10.1",
        },
        outpost: {
          address: "10.0.0.1",
          hostname: "a",
          last_seen: "2026-12-26T00:00:00Z",
        },
        evidence: [],
      }),
    ]
    show()
    await screen.findByText("Danbyte Outpost 0.10.1")
    screen.getByText("Add software · new application")
    screen.getByText("Outpost")
    screen.getByText("Calls from 10.0.0.1")
  })
})

describe("a profile's own findings", () => {
  it("say how many more there are elsewhere", async () => {
    answer.all = 13
    show({ profile: "p1" })
    await screen.findByText(/^11 more from other profiles and sources/)
    screen.getByText("Show all findings")
  })

  it("lead to the others when there are none", async () => {
    answer.all = 11
    rows.list = []
    show({ run: "r1" })
    await screen.findByText("Nothing to review")
    await screen.findByText(/^11 more from other runs and sources/)
  })

  it("say nothing when these are all, or on the whole list", async () => {
    answer.all = 2
    show({ profile: "p1" })
    await screen.findByText("ssh")
    await waitFor(() =>
      expect(calls.some((c) => c.url.endsWith("?page_size=1"))).toBe(true)
    )
    expect(screen.queryByText(/more from other/)).toBeNull()
    cleanup()
    calls.length = 0
    show()
    await screen.findByText("ssh")
    expect(calls.some((c) => c.url.endsWith("?page_size=1"))).toBe(false)
  })
})

describe("platforms that bring shared logins", () => {
  const platform = (n: number, logins: string[]) =>
    finding({
      id: `platform:device:${n}`,
      kind: "platform",
      host: { kind: "device", id: `${n}`, name: `pc${n}` },
      proposal: { platform: { id: "p1", name: "Windows 11 26H2" } },
      logins,
    })

  it("ask once for all, each login with its hosts", async () => {
    answer.accept = { created: [], already: [], refused: [] }
    rows.list = Array.from({ length: 60 }, (_, n) =>
      platform(n, n < 20 ? ["Windows PCs", ""] : ["Windows PCs"])
    )
    show()
    await screen.findByText("pc0")
    expect(screen.queryByText(/will then sign in/)).toBeNull()
    // The page first, then all pages.
    fireEvent.click(screen.getAllByRole("checkbox")[0])
    fireEvent.click(
      await screen.findByRole("button", { name: "Select all 60" })
    )
    fireEvent.click(await screen.findByRole("button", { name: "Accept 60" }))
    await screen.findByText("Accept 60 findings?")
    expect(screen.getAllByText("Windows PCs")).toHaveLength(1)
    screen.getByText("60 hosts")
    screen.getByText("A login you may not see")
    screen.getByText("20 hosts")
    expect(calls.some((c) => c.url.includes("/accept/"))).toBe(false)
    const buttons = screen.getAllByRole("button", { name: "Accept" })
    fireEvent.click(buttons[buttons.length - 1])
    await waitFor(() =>
      expect(
        calls.find((c) => c.url.includes("/accept/"))?.body?.ids
      ).toHaveLength(60)
    )
  })
})
