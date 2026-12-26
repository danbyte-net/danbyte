// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"

import type { SiteMapCableBundle, SiteMapConnection } from "@/lib/api"
import { BundleCables, bundleTitle } from "@/components/site-map/bundle-cables"
import { buildDrawnBundles } from "@/components/site-map/cable-geo-route"
import { useMapCables } from "@/components/site-map/use-map-lines"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (real) => ({
  ...(await real<object>()),
  api: apiMock,
}))
afterEach(cleanup)

const at = (id: string, lat: number) => ({
  site_id: id,
  name: id.toUpperCase(),
  lat,
  lng: 12,
})
const inside: SiteMapCableBundle = {
  id: "a:a",
  a: at("a", 55),
  z: at("a", 55),
  count: 1200,
}
const across: SiteMapCableBundle = { ...inside, id: "a:b", z: at("b", 56) }
const cable = {
  id: "c1",
  label: "C-1",
  a: { device_name: "sw1", port: "Gi1" },
  z: { device_name: "sw2", port: "Gi2" },
}
const wrapper = ({ children }: { children: React.ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>
    {children}
  </QueryClientProvider>
)

it("draws one line per bundle, with the speed of the sites' connection", () => {
  const capacity = { kbps: 1, label: "1G", source: "cable" }
  const edge = { id: "cable:a:b", capacity, links: [] } as unknown
  const [loop, line] = buildDrawnBundles(
    [inside, across],
    [edge as SiteMapConnection]
  )
  expect(loop.label).toBe("1,200 cables")
  expect(loop.path).toHaveLength(3)
  expect(loop.capacity).toBeUndefined()
  expect(line.capacity).toBe(capacity)
  expect(bundleTitle(inside)).toBe("1,200 cables in A")
  expect(bundleTitle(across)).toBe("1,200 cables, A ↔ B")
})

it("lists the cables when it is opened, and hands on the one picked", async () => {
  apiMock.mockResolvedValue({ cables: [cable] })
  const onPick = vi.fn()
  render(<BundleCables bundle={across} onPick={onPick} />, { wrapper })
  fireEvent.click(await screen.findByRole("button", { name: /C-1/ }))
  expect(onPick).toHaveBeenCalledWith("c1")
  expect(apiMock).toHaveBeenCalledWith(
    "/api/site-map/cables/?include=capacity&between=a,b"
  )
})

it("asks for a cable that is only counted, to follow it", async () => {
  apiMock.mockImplementation((path) =>
    Promise.resolve(
      path.includes("cable=c1")
        ? { cables: [cable] }
        : { cables: [], bundles: [inside] }
    )
  )
  const { result } = renderHook(() => useMapCables("c1"), { wrapper })
  await waitFor(() => expect(result.current.cables).toEqual([cable]))
  expect(result.current.bundles).toEqual([inside])
})
