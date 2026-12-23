// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { PrefixDiscovery } from "@/lib/api"
import { PrefixScanGroup } from "@/components/monitoring/auto-discover-button"

const { toast } = vi.hoisted(() => ({
  toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
}))
vi.mock("sonner", () => ({ toast }))

const off: PrefixDiscovery = {
  now: new Date().toISOString(),
  on: false,
  through: null,
  state: "off",
  next_at: null,
  why: null,
  by_hand: { why: null, asked: false },
  every_minutes: 30,
  engine: "Edge",
  last: null,
}
let said: PrefixDiscovery
let answer: object
beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  said = off
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const body = url.includes("/discovery/")
        ? said
        : init?.method === "POST"
          ? answer
          : null
      return Promise.resolve(
        new Response(JSON.stringify(body ?? {}), { status: body ? 200 : 401 })
      )
    })
  )
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
const wait = async (ms: number) => {
  await act(() => vi.advanceTimersByTimeAsync(ms))
  await act(() => vi.advanceTimersByTimeAsync(10))
}
const show = async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PrefixScanGroup prefixId="p1" />
    </QueryClientProvider>
  )
  await wait(10)
}
const button = (name: string) =>
  screen.getByRole<HTMLButtonElement>("button", { name })

it("waits for the Outpost, and says what it found", async () => {
  await show()
  answer = { queued_on_outpost: true, engine: { id: "e", name: "Edge" } }
  said = { ...off, state: "waiting", by_hand: { why: null, asked: true } }
  fireEvent.click(button("Discover now"))
  await wait(50)
  expect(button("Waiting for Edge").disabled).toBe(true)
  said = { ...off, state: "running" }
  await wait(5_000)
  expect(button("Edge discovers…").disabled).toBe(true)
  said = {
    ...off,
    last: {
      at: "2026-12-23T12:00:00Z",
      took: 4,
      hosts: 254,
      responders: 12,
      new: 2,
      gone: 0,
    },
  }
  await wait(5_000)
  expect(button("Discover now").disabled).toBe(false)
  expect(toast.success).toHaveBeenCalledWith("Edge: 2 new, 12 answered")
})

it("can't be pressed when the Outpost is too old", async () => {
  said = {
    ...off,
    by_hand: { why: { code: "outpost_old", release: "0.2.0" }, asked: false },
  }
  await show()
  expect(button("Discover now").disabled).toBe(true)
})
