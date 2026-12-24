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
const answer = vi.hoisted(() => ({ accept: {} as unknown }))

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

const show = () =>
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TooltipProvider>
        <FindingsPanel />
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
