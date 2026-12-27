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
import { PatternField } from "./pattern-field"
import { factRows } from "./provider-facts"
import { VirtPlaces } from "./virt-places"
import { syncResult, syncStateText } from "./virt-sync-state"
import { VirtChangesPanel } from "./virt-changes-dialog"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/api-all", () => ({
  apiAll: (path: string) => apiMock(path),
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
  enabled: true,
  services_chosen: 0,
  unplaced: [] as VirtualizationSource["unplaced"],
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
  state: kind ? "off" : "other",
  power_state: "",
  record: null,
  product: kind ? "KVM Server" : "Gameserver",
  expires: 0,
  gone: false,
})

let services: DatalixService[]
let changes: Partial<VirtChange>[]
let places: unknown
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
    if (path.endsWith("/places/") && !init) return Promise.resolve(places)
    if (path.includes("/names/"))
      return Promise.resolve({
        total: 5,
        found: {
          cluster: [
            { name: "New Epyc", count: 1, covered: false },
            { name: "Old Xeon v2", count: 4, covered: true },
          ],
        },
        ...(path.includes("pattern=Old")
          ? { matches: { count: 4, names: ["web-01"] } }
          : path.includes("pattern=")
            ? { matches: { count: 0, names: [] } }
            : {}),
      })
    if (path === "/api/sites/" && init)
      return Promise.resolve({ id: "new-site", name: "Frankfurt am Main" })
    if (path.startsWith("/api/sites/?"))
      return Promise.resolve({ results: [{ id: "f", name: "FRA1" }], count: 1 })
    if (path.startsWith("/api/virt-changes/?"))
      return Promise.resolve({ results: changes, count: changes.length })
    return Promise.resolve({ results: [], count: 0 })
  })
})
afterEach(cleanup)

const noop = () => {}
const mountServices = (source = SOURCE, onChosen = noop) =>
  mountWithRouter(() => (
    <DatalixServices source={source} onChosen={onChosen} onReview={noop} />
  ))

describe("the services of a Datalix account", () => {
  it("are listed first, with nothing switched on", async () => {
    mountServices()
    const boxes = await screen.findAllByRole("switch")
    expect(boxes.map((b) => b.getAttribute("aria-checked"))).toEqual([
      "false",
      "false",
    ])
    expect(screen.getByText("Not a server")).toBeTruthy()
    expect(screen.getByText("Switch on a server first")).toBeTruthy()
    expect(sent("/services/")).toEqual([])
    expect(sent("/sync/")).toEqual([])
  })

  it("send only what was switched on, also while a sync waits", async () => {
    const saved = vi.fn()
    mountServices(
      { ...SOURCE, syncing: { state: "waiting", done: null, of: null } },
      saved
    )
    fireEvent.click(
      await screen.findByRole("switch", { name: "web-01 in Danbyte" })
    )
    fireEvent.click(screen.getByRole("button", { name: "Save and sync" }))
    await waitFor(() => expect(saved).toHaveBeenCalled())
    expect(sent("/services/")).toEqual([
      { chosen: ["a"], seen: ["a", "b", "c"] },
    ])
    expect(sent("/sync/")).toHaveLength(1)
  })
})

describe("a place nobody said the site of", () => {
  const place = {
    scope: "datacenter",
    name: "Frankfurt am Main",
    count: 2,
  }
  const ask = (similar: { id: string; name: string }[], may_create = true) => {
    places = {
      results: [{ ...place, label: place.name, similar }],
      may_answer: true,
      may_create,
    }
    mountWithRouter(() => (
      <VirtPlaces source={{ ...SOURCE, unplaced: [place] }} />
    ))
  }

  it("can become a site at one press", async () => {
    ask([])
    expect(
      await screen.findByText("2 servers wait for the answer.")
    ).toBeTruthy()
    fireEvent.click(
      screen.getByRole("button", { name: "Create site “Frankfurt am Main”" })
    )
    await waitFor(() => expect(sent("/places/")).toHaveLength(1))
    expect(sent("/api/sites/")).toEqual([
      { name: "Frankfurt am Main", gateway_policy: "first" },
    ])
    expect(sent("/places/")[0]).toMatchObject({
      name: "Frankfurt am Main",
      site_id: "new-site",
    })
  })

  it("offers the site that sounds like it first", async () => {
    ask([{ id: "f", name: "FRA1" }])
    fireEvent.click(await screen.findByRole("button", { name: "Use FRA1" }))
    await waitFor(() => expect(sent("/places/")).toHaveLength(1))
    expect(sent("/places/")[0]).toMatchObject({ site_id: "f" })
    expect(sent("/api/sites/")).toEqual([])
  })

  it("offers no new site without the right to add one", async () => {
    ask([], false)
    await screen.findByText("Where is Frankfurt am Main?")
    expect(screen.queryByRole("button", { name: /Create/ })).toBeNull()
  })
})

describe("the pattern of a placement rule", () => {
  const mount = (value: string) =>
    mountWithRouter(() => (
      <PatternField
        source={SOURCE}
        scope="cluster"
        value={value}
        onChange={noop}
        live={["Empty cluster"]}
      />
    ))

  it("offers the names that were found, uncovered first", async () => {
    mount("")
    const field = await screen.findByRole("combobox")
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    fireEvent.click(field)
    await screen.findByText("1 server, no rule yet")
    const names = screen
      .getAllByRole("button")
      .map((b) => b.textContent)
      .filter((t) => /cluster|Xeon|Epyc/.test(t))
    expect(names).toEqual([
      "New Epyc1 server, no rule yet",
      "Old Xeon v24 servers",
      "Empty cluster",
    ])
  })

  it("says what it matches now", async () => {
    mount("Old*")
    expect(await screen.findByText("Matches 4 of 5: web-01, …")).toBeTruthy()
  })

  it("says plainly that it matches nothing", async () => {
    mount("Lab*")
    expect(
      await screen.findByText("Matches none of the 5 servers.")
    ).toBeTruthy()
  })
})

it("says what a sync is doing and what came of it", () => {
  expect(syncStateText({ state: "waiting", done: null, of: null })).toBe(
    "Waiting to start…"
  )
  expect(syncStateText({ state: "running", done: 1, of: 2 })).toBe(
    "Reading 1 of 2…"
  )
  expect(
    syncResult({
      ...SOURCE,
      services_chosen: 2,
      pending_count: 1,
      last_sync_counts: { vms: 2, hosts: 0 },
      unplaced: [{ scope: "datacenter", name: "X", count: 1 }],
    })
  ).toBe("2 servers read, 1 to review, 1 waits for a site.")
})

it("lists the provider's facts, and only those it was given", () => {
  const rows = factRows({
    node: "vhost16",
    uplink: 1000,
    maxuplink: 10000,
    port: 2222,
    autorenew: false,
  })
  expect(rows.map((r) => [r.label, r.value])).toEqual([
    ["Host", "vhost16"],
    ["Uplink", "1 Gbps, up to 10 Gbps"],
    ["SSH port", "2222"],
    ["Renews by itself", "No"],
  ])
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

it("is not a preview any more", () => {
  const card = INTEGRATION_CARDS.find((c) => c.key === "virt_datalix_enabled")
  expect(card).toBeTruthy()
  expect(card?.preview).toBeFalsy()
})
