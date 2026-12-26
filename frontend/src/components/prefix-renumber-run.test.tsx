// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { Prefix } from "@/lib/api"
import { PrefixRenumberDialog } from "@/components/prefix-renumber-dialog"

vi.mock("@/components/data-table", () => ({ DataTable: () => null }))

const run = {
  id: "r1",
  kind: "renumber",
  title: "10.0.0.0/16 to 10.9.0.0/16",
  object_id: "p1",
  state: "running",
  total: 6600,
  done: 1200,
  counts: {},
  issues: [],
}
const preview = {
  prefix: { id: "p1", cidr: "10.0.0.0/16" },
  new_prefix: "10.9.0.0/16",
  dry_run: true,
  applied: false,
  counts: [{ kind: "ipaddress", label: "IP addresses", count: 6600 }],
  total: 6600,
  truncated: true,
  changes: [],
  unchanged_counts: [],
  unchanged_total: 0,
  unchanged: [],
  linked: [],
  hidden_total: 0,
}
let going: object[]
let now: object
let refuse: string | null
const asked: Record<string, unknown>[] = []
beforeEach(() => {
  going = []
  now = run
  refuse = null
  asked.length = 0
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const json = (body: object, status = 200) =>
        Promise.resolve(new Response(JSON.stringify(body), { status }))
      if (url.includes("/renumber/")) {
        const body = JSON.parse(init!.body as string)
        asked.push(body)
        if (refuse) return json({ new_prefix: [refuse] }, 400)
        return body.dry_run ? json(preview) : json({ run }, 202)
      }
      return json(url.includes("?") ? { results: going } : now)
    })
  )
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PrefixRenumberDialog
        prefix={{ id: "p1", cidr: "10.0.0.0/16" } as Prefix}
        onOpenChange={() => {}}
      />
    </QueryClientProvider>
  )
const type = () => {
  fireEvent.change(screen.getByLabelText(/New prefix/), {
    target: { value: "10.9.0.0/16" },
  })
  fireEvent.click(screen.getByRole("button", { name: "Preview" }))
}

it("shows a large one on its way", async () => {
  show()
  type()
  await screen.findByText(/IP addresses 6600/)
  fireEvent.click(screen.getByRole("button", { name: "Renumber" }))
  await screen.findByText("6,600 objects move in one change.")
  fireEvent.click(screen.getAllByRole("button", { name: "Renumber" }).at(-1)!)
  expect(await screen.findByText("1,200 of 6,600")).toBeTruthy()
  expect(asked.at(-1)).toEqual({
    new_prefix: "10.9.0.0/16",
    dry_run: false,
    background: true,
  })
})

it("finds it again when it is opened anew", async () => {
  going = [run]
  show()
  expect(await screen.findByText("1,200 of 6,600")).toBeTruthy()
  // Cancelled: it is no longer among those going on, and still said.
  going = []
  now = {
    ...run,
    state: "cancelled",
    done: 0,
    can_continue: true,
    starts_over: true,
  }
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
  expect(await screen.findByText("Nothing was changed")).toBeTruthy()
  expect(screen.getByRole("button", { name: "Start again" })).toBeTruthy()
})

it("keeps on the page what is in the way", async () => {
  refuse = "10.9.1.0/24 already exists inside 10.9.0.0/16."
  show()
  type()
  expect((await screen.findByRole("alert")).textContent).toBe(refuse)
})
