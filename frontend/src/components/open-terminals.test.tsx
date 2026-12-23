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

import { OpenTerminals } from "@/components/open-terminals"

vi.mock("@tanstack/react-router", async (real) => ({
  ...(await real<object>()),
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { active_tenant: { id: "t1" } }, canDo: () => true }),
}))

const row = {
  ref: "r1",
  user_id: 7,
  user: "ann",
  tenant_id: "t1",
  tenant: "One",
  site: "HQ",
  host: { kind: "device", id: "d1", name: "sw1" },
  login: "Personal login",
  username: "",
  since: "2026-12-23T10:00:00Z",
  last_input: null,
  waiting: false,
}
let rows: object[]
let status = 200
const calls: [string, RequestInit | undefined][] = []
beforeEach(() => {
  rows = [row]
  status = 200
  calls.length = 0
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      calls.push([url, init])
      const body = url.endsWith("/end/")
        ? { ended: true }
        : { count: rows.length, results: rows }
      return Promise.resolve(new Response(JSON.stringify(body), { status }))
    })
  )
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const show = (userId?: number) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <OpenTerminals
        userId={userId}
        heading={(title, table) => (
          <section>
            <h2>{title}</h2>
            {table}
          </section>
        )}
      />
    </QueryClientProvider>
  )

it("ends one with the reason that was typed", async () => {
  show()
  expect(await screen.findByText("Personal login")).toBeTruthy()
  expect(screen.queryByText("Tenant")).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: "Close" }))
  fireEvent.change(await screen.findByLabelText(/Reason/), {
    target: { value: "Maintenance" },
  })
  fireEvent.click(screen.getByRole("button", { name: "Close terminal" }))
  await waitFor(() =>
    expect(calls.some(([u]) => u === "/api/terminal-sessions/r1/end/")).toBe(
      true
    )
  )
  const [, init] = calls.find(([u]) => u.endsWith("/end/"))!
  expect(JSON.parse(init!.body as string)).toEqual({ reason: "Maintenance" })
})

it("names the tenant when there is another one", async () => {
  rows = [{ ...row, tenant_id: "t2", tenant: "Globex" }]
  show()
  expect(await screen.findByText("Globex")).toBeTruthy()
})

it("asks for one person, and shows nothing to who may not see it", async () => {
  status = 403
  const { container } = show(7)
  await waitFor(() => expect(calls).toHaveLength(1))
  expect(calls[0][0]).toBe("/api/terminal-sessions/?user=7")
  expect(container.textContent).toBe("")
})
