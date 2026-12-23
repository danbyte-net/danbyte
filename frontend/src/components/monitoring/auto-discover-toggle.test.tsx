// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { PrefixDiscovery } from "@/lib/api"
import {
  foundText,
  tookText,
  untilText,
  whyLong,
  whyShort,
} from "@/lib/next-discovery"
import { AutoDiscoverButton } from "@/components/monitoring/auto-discover-toggle"

const START = Date.parse("2026-12-23T12:00:00Z")
const at = (ms: number) => new Date(ms).toISOString()
const said: PrefixDiscovery = {
  now: at(START),
  on: true,
  through: { by: "prefix" },
  state: "planned",
  next_at: at(START + 3 * 60_000),
  why: null,
  by_hand: { why: null, asked: false },
  every_minutes: 30,
  last: null,
}
let answer: PrefixDiscovery
let asked: number
beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(START)
  answer = said
  asked = 0
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (!url.includes("/discovery/"))
        return Promise.resolve(new Response("{}", { status: 401 }))
      asked += 1
      return Promise.resolve(new Response(JSON.stringify(answer)))
    })
  )
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

// A second step: the answer to a question asked in the first is read by then.
const wait = async (ms: number) => {
  await act(() => vi.advanceTimersByTimeAsync(ms))
  await act(() => vi.advanceTimersByTimeAsync(10))
}
const show = async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AutoDiscoverButton prefixId="p1" initial />
    </QueryClientProvider>
  )
  await wait(10)
}
const reads = (text: string) =>
  expect(screen.getByRole("button", { name: text })).toBeTruthy()

it("counts down by itself and asks once when the time is over", async () => {
  await show()
  reads("Auto-discover · in 3 min")
  await wait(60_100)
  reads("Auto-discover · in 2 min")
  await wait(60_100)
  reads("Auto-discover · in 1 min")
  expect(asked).toBe(1)
  answer = { ...said, state: "running", next_at: null }
  await wait(63_000)
  expect(asked).toBe(2)
  reads("Discovering…")
  answer = {
    ...said,
    now: at(Date.now() + 5_000),
    next_at: at(START + 35 * 60_000),
  }
  await wait(5_000)
  reads("Auto-discover · in 32 min")
  expect(asked).toBe(3)
})

it("goes by the server's clock", async () => {
  // Ours is ten minutes ahead.
  vi.setSystemTime(START + 600_000)
  await show()
  reads("Auto-discover · in 3 min")
})

it("says it waits, is off, or can't run", async () => {
  answer = { ...said, state: "waiting", next_at: null }
  await show()
  reads("Auto-discover · waiting")
  cleanup()
  answer = { ...said, on: false, through: null, state: "off", next_at: null }
  await show()
  reads("Auto-discover: Off")
  cleanup()
  // On for a prefix around it: its own switch is still off.
  answer = { ...said, on: false, through: { by: "parent", cidr: "10.0.0.0/8" } }
  await show()
  reads("Auto-discover: Off")
  cleanup()
  answer = {
    ...said,
    state: "blocked",
    next_at: null,
    why: { code: "scheduler_down", at: null },
  }
  await show()
  reads("Auto-discover · scheduler not running")
})

it("has words for every reason", () => {
  const codes = [
    "off",
    "no_addresses",
    "too_large",
    "denied",
    "outpost_down",
    "outpost_ssh",
    "outpost_old",
    "scheduler_down",
    "job_off",
    "failing",
  ] as const
  const short = codes.map((code) => whyShort({ code }))
  const long = codes.map((code) =>
    whyLong({ code, at: "x", length: 16, limit: 22 }, "Edge", () => "noon")
  )
  expect(new Set(short).size).toBe(codes.length)
  expect(new Set(long).size).toBe(codes.length)
  expect(long[2]).toBe(
    "A /16 is too large to scan. The largest allowed is a /22."
  )
  expect(long[4]).toContain("last seen on noon")
})

it("writes times and results", () => {
  const min = 60_000
  expect(
    [
      1,
      12 * min,
      12 * min + 1,
      60 * min,
      185 * min,
      1440 * min,
      1500 * min,
    ].map(untilText)
  ).toEqual([
    "in 1 min",
    "in 12 min",
    "in 13 min",
    "in 1 h",
    "in 3 h 5 min",
    "in 1 d",
    "in 1 d 1 h",
  ])
  expect([0.3, 4.2, 80, 120].map(tookText)).toEqual([
    "under 1 s",
    "4 s",
    "1 min 20 s",
    "2 min",
  ])
  expect(foundText({ new: 2, gone: 1 })).toBe("2 new, 1 gone")
  expect(foundText({ new: 0, gone: 0 })).toBe("no changes")
})
