// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { act, cleanup, renderHook } from "@testing-library/react"

import type { PresencePayload } from "@/lib/api"
import { usePresence } from "@/lib/use-presence"

class Socket {
  static all: Socket[] = []
  static OPEN = 1
  readyState = 0
  sent: string[] = []
  onopen?: () => void
  onclose?: (e: { code: number }) => void
  onmessage?: (e: { data: string }) => void
  constructor(public url: string) {
    Socket.all.push(this)
  }
  send(s: string) {
    this.sent.push(s)
  }
  close(code = 1006) {
    this.readyState = 3
    this.onclose?.({ code })
  }
  open() {
    this.readyState = 1
    this.onopen?.()
  }
  says(p: Partial<PresencePayload>) {
    this.onmessage?.({ data: JSON.stringify({ present: [], ...p }) })
  }
}

let answer = 200
const posts: { url: string; client: string }[] = []
beforeEach(() => {
  vi.useFakeTimers()
  Socket.all = []
  posts.length = 0
  answer = 200
  vi.stubGlobal("WebSocket", Socket)
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit) => {
      posts.push({ url, client: JSON.parse(init.body as string).client })
      return Promise.resolve(new Response('{"present":[]}', { status: answer }))
    })
  )
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const saved = (at: number) => ({
  at,
  version: `"${at}"`,
  you: false,
  by: { id: 1, name: "Anna" },
})

it("tells of a save made while the page is open, not of an older one", () => {
  const { result } = renderHook(() =>
    usePresence("api.device", "d1", "editing")
  )
  const ws = Socket.all[0]
  act(() => ws.open())
  act(() => ws.says({ saved: saved(1) }))
  expect(result.current.saved).toBeNull()
  act(() => ws.says({ saved: saved(2) }))
  expect(result.current.saved?.at).toBe(2)
})

it("polls while the socket is gone, and goes back to it", () => {
  const { unmount } = renderHook(() => usePresence("api.device", "d1"))
  act(() => Socket.all[0].open())
  expect(posts).toEqual([])
  act(() => Socket.all[0].close())
  expect(posts.map((p) => p.url)).toEqual(["/api/presence/heartbeat/"])
  // Down for a while: every try that fails is followed by another.
  act(() => vi.advanceTimersByTime(10_000))
  act(() => Socket.all[1].close())
  act(() => vi.advanceTimersByTime(10_000))
  act(() => Socket.all[2].open())
  const leave = posts.at(-1)!
  expect(leave.url).toBe("/api/presence/leave/")
  // It leaves as the page that polled, or it would take the socket along.
  expect(leave.client).toBe(posts[0].client)
  const n = posts.length
  act(() => vi.advanceTimersByTime(60_000))
  unmount()
  expect(posts).toHaveLength(n)
})

it("doesn't keep trying a socket that never worked", () => {
  renderHook(() => usePresence("api.device", "d1"))
  act(() => Socket.all[0].close())
  act(() => vi.advanceTimersByTime(60_000))
  expect(Socket.all).toHaveLength(1)
  expect(posts.length).toBeGreaterThan(3)
})

const anna = {
  id: 1,
  name: "Anna",
  avatar: null,
  mode: "viewing",
} as unknown as PresencePayload["present"][number]
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

it("stops for good when the right to see it is gone", async () => {
  const { result } = renderHook(() => usePresence("api.device", "d1"))
  act(() => Socket.all[0].open())
  act(() => Socket.all[0].says({ present: [anna] }))
  expect(result.current.present).toHaveLength(1)
  act(() => Socket.all[0].close(4403))
  expect(result.current.present).toEqual([])
  await wait(120_000)
  expect(Socket.all).toHaveLength(1)
  expect(posts).toEqual([])
})

it("asks once after a sign-out, and stops", async () => {
  renderHook(() => usePresence("api.device", "d1"))
  act(() => Socket.all[0].open())
  answer = 401
  act(() => Socket.all[0].close(4401))
  await wait(120_000)
  expect(Socket.all).toHaveLength(1)
  expect(posts).toHaveLength(1)
})

it("comes back when only the session was a new one, but not in a loop", async () => {
  renderHook(() => usePresence("api.device", "d1"))
  act(() => Socket.all[0].open())
  act(() => Socket.all[0].close(4401))
  await wait(0)
  expect(Socket.all).toHaveLength(2)
  act(() => Socket.all[1].close(4401))
  await wait(120_000)
  expect(Socket.all).toHaveLength(2)
})

it("stops polling at a no", async () => {
  answer = 403
  renderHook(() => usePresence("api.device", "d1"))
  act(() => Socket.all[0].close())
  await wait(120_000)
  expect(posts).toHaveLength(1)
})
