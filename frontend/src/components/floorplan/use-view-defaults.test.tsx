// @vitest-environment jsdom
import { act, renderHook, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ReactNode } from "react"
import { beforeEach, describe, expect, it, vi } from "vitest"

import type { FloorPlan } from "@/lib/api"

import { useViewDefaults } from "./use-plan-mutations"
import { usePlanViewPrefs } from "./use-plan-view-prefs"

// A plan's view defaults (#574, #572): a toggle sends only its key, the
// plan in the cache takes the server's merged state, and the 3D scene is
// neither invalidated nor fetched again.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: apiMock,
}))
vi.mock("@/lib/api-toast", () => ({ apiErrorToast: vi.fn() }))

const PLAN = {
  id: "p1",
  state: { detail: "auto", shell_3d: "solid", show_3d_ceiling: false },
} as unknown as FloorPlan

function setup() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  qc.setQueryData(["floor-plan", "p1"], PLAN)
  qc.setQueryData(["floor-plan-scene", "p1"], { tiles: [] })
  const invalidate = vi.spyOn(qc, "invalidateQueries")
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  )
  const { result } = renderHook(() => useViewDefaults("p1"), { wrapper })
  const state = () =>
    qc.getQueryData<FloorPlan>(["floor-plan", "p1"])?.state ?? {}
  return { qc, invalidate, save: result.current, state }
}

function deferred<T>() {
  let resolve!: (v: T) => void
  const promise = new Promise<T>((r) => (resolve = r))
  return { promise, resolve }
}

beforeEach(() => apiMock.mockReset())

describe("useViewDefaults", () => {
  it("sends only the key and takes the server's merged state", async () => {
    const answer = deferred<unknown>()
    apiMock.mockReturnValueOnce(answer.promise)
    const { save, state, invalidate } = setup()
    act(() => save({ show_3d_ceiling: true }))
    // At once, before the server answers.
    expect(state().show_3d_ceiling).toBe(true)
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/api/floor-plans/p1/view-defaults/",
        { method: "PATCH", body: JSON.stringify({ show_3d_ceiling: true }) }
      )
    )
    // Another editor chose X-ray meanwhile: the answer carries it.
    await act(async () =>
      answer.resolve({
        state: { detail: "auto", shell_3d: "xray", show_3d_ceiling: true },
      })
    )
    await waitFor(() => expect(state().shell_3d).toBe("xray"))
    expect(state().show_3d_ceiling).toBe(true)
    for (const [filters] of invalidate.mock.calls)
      expect(filters?.queryKey?.[0]).not.toBe("floor-plan-scene")
    expect(apiMock).toHaveBeenCalledTimes(1)
  })

  it("an earlier answer does not undo a later click", async () => {
    const first = deferred<unknown>()
    const second = deferred<unknown>()
    apiMock
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)
    const { save, state } = setup()
    act(() => save({ show_3d_ceiling: true }))
    act(() => save({ shell_3d: "xray" }))
    await act(async () =>
      first.resolve({
        state: { detail: "auto", shell_3d: "solid", show_3d_ceiling: true },
      })
    )
    expect(state().shell_3d).toBe("xray")
    await act(async () =>
      second.resolve({
        state: { detail: "auto", shell_3d: "xray", show_3d_ceiling: true },
      })
    )
    expect(state()).toEqual({
      detail: "auto",
      shell_3d: "xray",
      show_3d_ceiling: true,
    })
  })

  it("a refused save reads the plan again", async () => {
    apiMock.mockRejectedValueOnce(new Error("no"))
    const { save, invalidate } = setup()
    act(() => save({ show_3d_ceiling: true }))
    await waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({
        queryKey: ["floor-plan", "p1"],
      })
    )
  })
})

describe("usePlanViewPrefs", () => {
  it("an editor's view follows the plan's saved state", () => {
    const saveDefaults = vi.fn()
    const { result, rerender } = renderHook(
      ({ plan }: { plan: FloorPlan }) =>
        usePlanViewPrefs({ id: "p1", plan, canEdit: true, saveDefaults }),
      { initialProps: { plan: PLAN } }
    )
    act(() => result.current.setViewPref("shell_3d", "cutaway"))
    expect(saveDefaults).toHaveBeenCalledWith({ shell_3d: "cutaway" })
    expect(result.current.shell3d).toBe("cutaway")
    // Another editor's choice, read on a refetch, shows through.
    rerender({ plan: { ...PLAN, state: { ...PLAN.state, shell_3d: "xray" } } })
    expect(result.current.shell3d).toBe("xray")
  })

  it("a viewer's choice stays theirs", () => {
    const { result, rerender } = renderHook(
      ({ plan }: { plan: FloorPlan }) =>
        usePlanViewPrefs({ id: "p1", plan, canEdit: false }),
      { initialProps: { plan: PLAN } }
    )
    act(() => result.current.setViewPref("show_3d_ceiling", true))
    rerender({ plan: { ...PLAN, state: { ...PLAN.state } } })
    expect(result.current.show3dCeiling).toBe(true)
  })
})
