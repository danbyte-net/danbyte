// @vitest-environment jsdom
import { renderHook, waitFor } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"

import { keptFor, readKept, signedOut } from "@/lib/kept-here"
import { MAP_KEY, useOldMap } from "./old-map"

const asked = vi.fn()
const toastInfo = vi.fn()
vi.mock("@/lib/api", async (real) => ({
  ...(await real<object>()),
  api: (url: string) => asked(url) as unknown,
}))
vi.mock("sonner", () => ({ toast: { info: (m: string) => toastInfo(m) } }))

const styleOf = (v: unknown) => (typeof v === "string" ? v : "diagram")
const sees = (...ids: string[]) =>
  asked.mockImplementation((url: string) => {
    const ids_ = new URL(url, "http://x").searchParams.get("ids")!.split(",")
    return Promise.resolve(
      Object.fromEntries(
        ids_.filter((i) => ids.includes(i)).map((i) => [i, {}])
      )
    )
  })
const zone = { id: "z", label: "Secret room", x: 0, y: 0, w: 1, h: 1 }
const old = {
  positions_by_style: { diagram: { "dev:a": [1, 2], "dev:b": [3, 4] } },
  zones_by_style: { diagram: [zone] },
  notes: [],
  filters: { site: "Harbour", diagram: { mode: "simple" } },
}
const open = async (user: number, tenant: string) => {
  signedOut()
  keptFor(user, tenant)
  const { result } = renderHook(() => useOldMap(styleOf))
  await waitFor(() => expect(result.current).toBe(true))
}
interface Kept {
  filters?: object
  positions_by_style?: Record<string, object>
  zones_by_style?: Record<string, unknown[]>
}

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  asked.mockReset()
  toastInfo.mockReset()
  localStorage.setItem(MAP_KEY, JSON.stringify(old))
})

it("goes whole to somebody who sees every device on it", async () => {
  sees("a", "b")
  await open(1, "t")
  const got = readKept<Kept>(MAP_KEY)!
  expect(got.positions_by_style).toEqual(old.positions_by_style)
  expect(got.zones_by_style).toEqual(old.zones_by_style)
  expect(localStorage.getItem(MAP_KEY)).toBeNull()
  expect(toastInfo).not.toHaveBeenCalled()
  asked.mockClear()
  await open(1, "t")
  expect(asked).not.toHaveBeenCalled()
})

it("waits for its own tenant", async () => {
  sees()
  await open(1, "other")
  expect(JSON.stringify(readKept(MAP_KEY))).not.toContain("Secret")
  expect(localStorage.getItem(MAP_KEY)).toContain("Secret")
  asked.mockClear()
  await open(1, "other")
  expect(asked).not.toHaveBeenCalled()
  sees("a", "b")
  await open(1, "t")
  expect(readKept<Kept>(MAP_KEY)!.zones_by_style!.diagram).toHaveLength(1)
})

it("gives only the places of what they see, and says so", async () => {
  sees("b")
  await open(1, "t")
  const got = readKept<Kept>(MAP_KEY)!
  expect(got.positions_by_style).toEqual({ diagram: { "dev:b": [3, 4] } })
  expect(JSON.stringify({ ...localStorage })).not.toContain("Secret")
  expect(toastInfo).toHaveBeenCalledOnce()
})

it("stays when the server doesn't answer", async () => {
  asked.mockRejectedValue(new Error("down"))
  await open(1, "t")
  expect(localStorage.getItem(MAP_KEY)).toContain("Secret")
  sees("a", "b")
  await open(1, "t")
  expect(readKept(MAP_KEY)).not.toBeNull()
})

it("drops one that has no device to tell by", async () => {
  localStorage.setItem(
    MAP_KEY,
    JSON.stringify({ ...old, positions_by_style: {} })
  )
  await open(1, "t")
  expect(localStorage.getItem(MAP_KEY)).toBeNull()
  expect(JSON.stringify(readKept(MAP_KEY))).not.toContain("Secret")
  expect(readKept<Kept>(MAP_KEY)!.filters).toEqual({
    diagram: { mode: "simple" },
  })
  expect(toastInfo).toHaveBeenCalledOnce()
})

it("reads the arrangement of still older pages", async () => {
  localStorage.clear()
  localStorage.setItem(
    "danbyte-topology-positions",
    JSON.stringify({ diagram: { "dev:a": [1, 2] } })
  )
  localStorage.setItem(
    "danbyte-topology-zones",
    JSON.stringify({ diagram: [zone] })
  )
  sees("a")
  await open(1, "t")
  expect(readKept<Kept>(MAP_KEY)!.positions_by_style).toEqual({
    diagram: { "dev:a": [1, 2] },
  })
  expect(Object.keys(localStorage)).toEqual([MAP_KEY + ":1:t"])
})
