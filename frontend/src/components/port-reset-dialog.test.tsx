// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { PortResetDialog } from "./port-reset-dialog"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (orig) => ({ ...(await orig()), api }))

const change = { field: "mtu", label: "MTU", old: "9000", new: "" }
let plan: object[]
const done = vi.fn()
const bodies = () =>
  api.mock.calls
    .filter((c) => c[0] === "/api/interfaces/reset/")
    .map((c) => JSON.parse((c[1] as { body: string }).body))

function show(ports: { id: string; name: string }[]) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PortResetDialog
        ports={ports}
        invalidate={[]}
        onClose={() => {}}
        onDone={done}
      />
    </QueryClientProvider>
  )
}

beforeEach(() => {
  api.mockReset()
  done.mockReset()
  api.mockImplementation((url: string, init: { body: string }) =>
    // What the table asks for itself stays unanswered.
    url !== "/api/interfaces/reset/"
      ? new Promise(() => {})
      : Promise.resolve(
          JSON.parse(init.body).dry_run ? { ports: plan } : { updated: 1 }
        )
  )
})
afterEach(cleanup)

describe("reset interfaces", () => {
  it("shows what changes, and resets only the ports that change", async () => {
    plan = [
      { id: "a", name: "Gi1", device: "sw", error: "", changes: [change] },
      { id: "b", name: "Po1", device: "sw", error: "no", changes: [] },
      { id: "c", name: "Gi2", device: "sw", error: "", changes: [] },
    ]
    show([
      { id: "a", name: "Gi1" },
      { id: "b", name: "Po1" },
      { id: "c", name: "Gi2" },
    ])
    expect(await screen.findByText("9000")).toBeTruthy()
    expect(screen.getByText(/stay as they are: Po1/)).toBeTruthy()
    expect(bodies()).toEqual([{ ids: ["a", "b", "c"], dry_run: true }])
    fireEvent.click(screen.getByRole("button", { name: "Reset" }))
    await vi.waitFor(() => expect(done).toHaveBeenCalled())
    expect(bodies()[1]).toEqual({ ids: ["a"], dry_run: false })
  })

  it("has nothing to press when the type doesn't have the port", async () => {
    plan = [{ id: "b", name: "Po1", device: "sw", error: "no", changes: [] }]
    show([{ id: "b", name: "Po1" }])
    expect(await screen.findByText(/can't be reset/)).toBeTruthy()
    const button = screen.getByRole("button", { name: "Reset" })
    expect((button as HTMLButtonElement).disabled).toBe(true)
  })
})
