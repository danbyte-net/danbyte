// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type {
  DatalixService,
  VirtChange,
  VirtualizationSource,
} from "@/lib/api"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"
import { INTEGRATION_CARDS } from "@/components/settings/integration-catalog"
import { DatalixServices } from "./datalix-services"
import { VirtChangesPanel } from "./virt-changes-dialog"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true, humanIds: false }),
}))
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false

const SOURCE = {
  id: "s1",
  name: "Datalix",
  kind: "datalix",
  sync_mode: "review",
} as VirtualizationSource

const service = (
  id: string,
  name: string,
  kind: DatalixService["kind"],
  chosen: boolean | null
): DatalixService => ({
  id,
  name,
  kind,
  chosen,
  product: kind ? "KVM Server" : "Gameserver",
  expires: 0,
  gone: false,
})

let services: DatalixService[]
let changes: Partial<VirtChange>[]
const sent = (path: string) =>
  apiMock.mock.calls
    .filter(([p, init]) => p.endsWith(path) && init?.method === "POST")
    .map(([, init]) => JSON.parse(String(init?.body)) as unknown)

beforeEach(() => {
  services = []
  changes = []
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (path.endsWith("/test/"))
      services = [
        service("a", "web-01", "kvm", null),
        service("b", "prod", "kvm", null),
        service("c", "minecraft", "", null),
      ]
    if (path.endsWith("/services/") && !init)
      return Promise.resolve({ results: services })
    if (path.startsWith("/api/virt-changes/?"))
      return Promise.resolve({ results: changes, count: changes.length })
    return Promise.resolve({ results: [], count: 0 })
  })
})
afterEach(cleanup)

describe("the services of a Datalix account", () => {
  it("are listed first, with nothing chosen", async () => {
    mountWithRouter(() => <DatalixServices source={SOURCE} />)
    const boxes = await screen.findAllByRole("checkbox", { name: /Bring in/ })
    expect(boxes.map((b) => b.getAttribute("aria-checked"))).toEqual([
      "false",
      "false",
    ])
    expect(screen.getByText("Not imported")).toBeTruthy()
    expect(sent("/services/")).toEqual([])
    expect(sent("/sync/")).toEqual([])
  })

  it("send only what was ticked, then sync", async () => {
    mountWithRouter(() => <DatalixServices source={SOURCE} />)
    fireEvent.click(
      await screen.findByRole("checkbox", { name: "Bring in web-01" })
    )
    fireEvent.click(screen.getByRole("button", { name: "Save and sync" }))
    await waitFor(() => expect(sent("/sync/")).toHaveLength(1))
    expect(sent("/services/")).toEqual([
      { chosen: ["a"], seen: ["a", "b", "c"] },
    ])
  })
})

describe("a server that may be a device you have", () => {
  it("is asked about", async () => {
    changes = [
      {
        id: "x",
        kind: "match_device",
        kind_display: "Which device is it?",
        vm: null,
        vmid: null,
        node: "",
        guest_key: "g",
        vm_name: "root-01",
        detail: { reason: "Its address is on a device with another name" },
        candidates: [{ id: "d1", name: "fra-hv" }],
      },
    ]
    mountWithRouter(() => <VirtChangesPanel source={SOURCE} />)
    fireEvent.click(await screen.findByRole("button", { name: "Choose…" }))
    fireEvent.click(await screen.findByRole("button", { name: "Link" }))
    await waitFor(() => expect(sent("/accept/")).toEqual([{ device_id: "d1" }]))
  })
})

it("is marked as a preview", () => {
  expect(
    INTEGRATION_CARDS.find((c) => c.key === "virt_datalix_enabled")?.preview
  ).toBe(true)
})
