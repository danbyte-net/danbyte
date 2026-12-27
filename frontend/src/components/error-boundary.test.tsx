// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { buildIsWhole, mayReloadAgain } from "@/lib/lazy-chunk"
import { ErrorBoundary } from "./error-boundary"

const STALE = "Failed to fetch dynamically imported module: /assets/a-1.js"
const PAGE = '<script src="/assets/index-2.js"></script>'

function Broken({ message }: { message: string }): never {
  throw new Error(message)
}

beforeEach(() => {
  sessionStorage.clear()
  vi.spyOn(console, "error").mockImplementation(() => {})
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const answer = (page: boolean, script: boolean) =>
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init?: RequestInit) =>
      Promise.resolve(
        init?.method === "HEAD"
          ? new Response(null, { status: script ? 200 : 404 })
          : new Response(PAGE, { status: page ? 200 : 502 })
      )
    )
  )

it("waits for the new build when an update took the files away", async () => {
  vi.useFakeTimers()
  answer(true, false)
  render(
    <ErrorBoundary>
      <Broken message={STALE} />
    </ErrorBoundary>
  )
  screen.getByText("Danbyte is being updated")
  await act(() => vi.advanceTimersByTimeAsync(10_000))
  // Asked again and again, and not reloaded into a build that isn't whole.
  expect(vi.mocked(fetch).mock.calls.length).toBeGreaterThan(4)
  expect(sessionStorage.getItem("danbyte:stale-build-reloads")).toBeNull()
})

it("shows any other error, and one that stays after three reloads", () => {
  render(
    <ErrorBoundary>
      <Broken message="x is undefined" />
    </ErrorBoundary>
  )
  screen.getByText("This view hit a rendering error")
  cleanup()
  const now = Date.now()
  sessionStorage.setItem(
    "danbyte:stale-build-reloads",
    JSON.stringify([now, now, now])
  )
  expect(mayReloadAgain()).toBe(false)
  expect(mayReloadAgain(now + 6 * 60_000)).toBe(true)
  render(
    <ErrorBoundary>
      <Broken message={STALE} />
    </ErrorBoundary>
  )
  screen.getByText("This view hit a rendering error")
})

it("knows a whole build from half of one", async () => {
  answer(true, true)
  expect(await buildIsWhole("/x")).toBe(true)
  answer(true, false)
  expect(await buildIsWhole("/x")).toBe(false)
  answer(false, true)
  expect(await buildIsWhole("/x")).toBe(false)
})
