// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react"
import { useState } from "react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import type { PaletteEntry } from "./canvas-geometry"
import { usePlaceInHand } from "./use-place-in-hand"

const { apiMock, nav, info } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  nav: vi.fn(),
  info: vi.fn(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@tanstack/react-router", () => ({ useNavigate: () => nav }))
vi.mock("sonner", () => ({ toast: { info, error: vi.fn() } }))

const onEdit = vi.fn()
const onAlready = vi.fn()
const ROW = { kind: "device", id: "d1", name: "ap-1", role: null }

beforeEach(() => {
  vi.clearAllMocks()
  apiMock.mockResolvedValue({ results: [ROW] })
})
afterEach(cleanup)

const setup = (onFloor = new Map<string, string>()) =>
  renderHook(() => {
    const [armed, setArmed] = useState<PaletteEntry | null>(null)
    const hand = usePlaceInHand({
      planId: "p1",
      place: "d1",
      mount: "ceiling",
      ready: true,
      armed,
      setArmed,
      onFloor,
      onEdit,
      onAlready,
    })
    return { armed, setArmed, hand }
  })

it("opens Edit with the device in hand, and hands it over once", async () => {
  const { result, unmount } = setup()
  await waitFor(() => expect(result.current.armed?.name).toBe("ap-1"))
  expect(onEdit).toHaveBeenCalled()
  expect(result.current.armed?.defaultMount).toBe("ceiling")
  act(() => {
    expect(result.current.hand.take()).toMatchObject({
      id: "d1",
      mount: "ceiling",
    })
  })
  expect(result.current.armed).toBeNull()
  unmount()
  expect(info).not.toHaveBeenCalled()
})

it("says the device isn't placed when it is put down", async () => {
  const { result } = setup()
  await waitFor(() => expect(result.current.armed).not.toBeNull())
  act(() => result.current.setArmed(null))
  expect(info).toHaveBeenCalledWith("ap-1 isn't placed on a floor plan.")
  expect(result.current.hand.take()).toBeNull()
})

it("says so when the plan is left", async () => {
  const { result, unmount } = setup()
  await waitFor(() => expect(result.current.armed).not.toBeNull())
  unmount()
  expect(info).toHaveBeenCalledWith("ap-1 isn't placed on a floor plan.")
})

it("shows its tile when it is on the plan already", async () => {
  setup(new Map([["device:d1", "t9"]]))
  await waitFor(() => expect(onAlready).toHaveBeenCalledWith("t9"))
  expect(apiMock).not.toHaveBeenCalled()
})
