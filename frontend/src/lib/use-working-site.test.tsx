// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, renderHook } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { ReactNode } from "react"

import { typesForPath } from "./object-routes"
import {
  WORKING_SITE_KEY,
  urlAfterSiteChange,
  useDefaultSite,
  useListSite,
  useWorkingSiteSync,
} from "./use-working-site"

const A = { id: "a", name: "Aarhus" }
function setup(over: object = {}) {
  const qc = new QueryClient()
  qc.setQueryData(WORKING_SITE_KEY, {
    site: A,
    locked: false,
    count: 2,
    sites: [A],
    types: ["device", "cable", "interface"],
    ...over,
  })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  )
  return { qc, wrapper }
}
afterEach(cleanup)

describe("working site", () => {
  it("knows the lists it narrows", () => {
    const { wrapper } = setup()
    const at = (p: string) =>
      renderHook(() => useListSite(p), { wrapper }).result.current?.name
    expect(at("/devices")).toBe("Aarhus")
    expect(at("/cables")).toBe("Aarhus")
    expect(at("/macs")).toBe("Aarhus")
    // Shared by every site, or the sites themselves.
    expect(at("/device-types")).toBeUndefined()
    expect(at("/sites")).toBeUndefined()
    expect(typesForPath("/devices/")).toEqual(["device"])
  })

  it("narrows nothing for a one-site user", () => {
    const { wrapper } = setup({ locked: true })
    const r = renderHook(() => useListSite("/devices"), { wrapper })
    expect(r.result.current).toBeNull()
  })

  it("fills an empty site field once", () => {
    const { wrapper } = setup()
    const set = vi.fn()
    const r = renderHook(
      (p: { site: string | null }) =>
        useDefaultSite(p.site, set, [A, { id: "b" }], false),
      { wrapper, initialProps: { site: null as string | null } }
    )
    expect(set).toHaveBeenCalledWith("a")
    r.rerender({ site: "a" })
    r.rerender({ site: null })
    expect(set).toHaveBeenCalledTimes(1)
  })

  it("leaves a named site, an edit and a site it can't write to alone", () => {
    const { wrapper } = setup()
    const set = vi.fn()
    renderHook(() => useDefaultSite("b", set, [A], false), { wrapper })
    renderHook(() => useDefaultSite(null, set, [A], true), { wrapper })
    renderHook(() => useDefaultSite(null, set, [{ id: "b" }], false), {
      wrapper,
    })
    expect(set).not.toHaveBeenCalled()
  })

  it("drops the page and the site facet from the address", () => {
    expect(urlAfterSiteChange("http://x/devices?page=2&site=b&q=sw")).toBe(
      "http://x/devices?q=sw"
    )
  })

  it("reads everything again when another tab changes it", () => {
    const { qc, wrapper } = setup()
    const spy = vi.spyOn(qc, "invalidateQueries")
    renderHook(() => useWorkingSiteSync(), { wrapper })
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: "other" }))
    })
    expect(spy).not.toHaveBeenCalled()
    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", { key: "danbyte-working-site" })
      )
    })
    expect(spy).toHaveBeenCalled()
  })
})
