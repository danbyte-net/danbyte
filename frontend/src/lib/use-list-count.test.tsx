// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, renderHook, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { useListCount } from "./use-list-count"

afterEach(cleanup)

const apiMock = vi.hoisted(() =>
  vi.fn<(path: string) => Promise<{ count: number }>>()
)
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))

function setup(url: string, enabled = true) {
  const qc = new QueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  )
  return {
    qc,
    hook: renderHook((on: boolean) => useListCount(["things", "a"], url, on), {
      wrapper,
      initialProps: enabled,
    }),
  }
}

beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockResolvedValue({ count: 7 })
})

describe("useListCount", () => {
  it("reads the total from one row, and nothing before that", async () => {
    const { hook } = setup("/api/things/?a=1")
    expect(hook.result.current).toBeUndefined()
    await waitFor(() => expect(hook.result.current).toBe(7))
    expect(apiMock).toHaveBeenCalledWith("/api/things/?a=1&page_size=1")
  })

  it("adds the first parameter to a plain address", async () => {
    const { hook } = setup("/api/things/")
    await waitFor(() => expect(hook.result.current).toBe(7))
    expect(apiMock).toHaveBeenCalledWith("/api/things/?page_size=1")
  })

  it("follows what refreshes the list", async () => {
    const { qc, hook } = setup("/api/things/")
    await waitFor(() => expect(hook.result.current).toBe(7))
    apiMock.mockResolvedValue({ count: 6 })
    void qc.invalidateQueries({ queryKey: ["things"] })
    await waitFor(() => expect(hook.result.current).toBe(6))
  })

  it("asks nothing and shows nothing while it is off", async () => {
    const { hook } = setup("/api/things/", false)
    expect(apiMock).not.toHaveBeenCalled()
    hook.rerender(true)
    await waitFor(() => expect(hook.result.current).toBe(7))
    hook.rerender(false)
    expect(hook.result.current).toBeUndefined()
  })
})
