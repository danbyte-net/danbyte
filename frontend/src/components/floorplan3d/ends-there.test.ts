// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ENDS_MOST_MS, ENDS_QUIET_MS, useEndsThere } from "./ends-there"

const PORTS = ["sw|Gi1/0/1", "panel|1"]

describe("useEndsThere", () => {
  beforeEach(() => void vi.useFakeTimers())
  afterEach(() => void vi.useRealTimers())

  const start = (have: string[], loading = () => false) => {
    const there = new Set(have)
    const cords = {
      get: (d: string, p: string) =>
        there.has(`${d}|${p}`) ? ({} as never) : null,
    }
    const hook = renderHook(
      ({ version, wanted }) =>
        useEndsThere(PORTS, cords, version, wanted, loading),
      { initialProps: { version: "0", wanted: true } }
    )
    return { ...hook, there }
  }
  const wait = (ms: number) => act(() => void vi.advanceTimersByTime(ms))

  it("is ready at once when every port has its plug", () => {
    expect(start(PORTS).result.current).toBe(true)
  })

  it("waits for the last plug, and stays ready when one goes", () => {
    const { result, rerender, there } = start(PORTS.slice(0, 1))
    expect(result.current).toBe(false)
    there.add(PORTS[1])
    rerender({ version: "1", wanted: true })
    expect(result.current).toBe(true)
    there.delete(PORTS[1])
    rerender({ version: "2", wanted: true })
    expect(result.current).toBe(true)
  })

  it("stops waiting for a port without a plug, counted from the last change", () => {
    const { result, rerender } = start([])
    wait(ENDS_QUIET_MS - 100)
    rerender({ version: "1", wanted: true })
    wait(ENDS_QUIET_MS - 100)
    expect(result.current).toBe(false)
    wait(200)
    expect(result.current).toBe(true)
  })

  it("counts again from the last thing that loaded", () => {
    let busy = true
    const { result } = start([], () => busy)
    wait(ENDS_QUIET_MS)
    busy = false
    wait(ENDS_QUIET_MS - 200)
    expect(result.current).toBe(false)
    wait(400)
    expect(result.current).toBe(true)
  })

  it("waits for models that load, but not for ever", () => {
    const { result } = start([], () => true)
    wait(ENDS_MOST_MS - 100)
    expect(result.current).toBe(false)
    wait(200)
    expect(result.current).toBe(true)
  })

  it("waits again after it was not wanted", () => {
    const { result, rerender, there } = start(PORTS)
    there.clear()
    rerender({ version: "1", wanted: false })
    expect(result.current).toBe(true)
    rerender({ version: "1", wanted: true })
    expect(result.current).toBe(false)
  })
})
