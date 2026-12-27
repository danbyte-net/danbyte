// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { VirtChange, VirtualizationSource } from "@/lib/api"
import { powerDiffers } from "@/components/cells/power-badge"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"
import { SourceDialog } from "@/routes/virtualization-sources.index"
import { AzureNetworks } from "./azure-networks"
import { AzureSubscriptions } from "./azure-subscriptions"
import { factRows } from "./provider-facts"
import { VirtChangesPanel } from "./virt-changes-dialog"
import { VirtPlaces } from "./virt-places"
import { syncResult } from "./virt-sync-state"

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
  name: "Azure",
  kind: "azure",
  sync_mode: "review",
  enabled: true,
  services_chosen: 0,
  directory_id: "dir",
  client_id: "app",
  sync_nat: true,
  last_sync_counts: {},
  unplaced: [] as VirtualizationSource["unplaced"],
} as VirtualizationSource

const subscription = (id: string, name: string, chosen: boolean | null) => ({
  id,
  name,
  chosen,
  state: "Enabled",
  gone: false,
  networks: 0,
  machines: 0,
})

let listed: unknown[]
let results: unknown[]
let places: unknown[]
const sent = (path: string, method = "POST") =>
  apiMock.mock.calls
    .filter(([p, init]) => p.endsWith(path) && init?.method === method)
    .map(([, init]) => JSON.parse(String(init?.body)) as unknown)
const noop = () => {}

beforeEach(() => {
  listed = []
  results = []
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (path.endsWith("/test/"))
      listed = [subscription("a", "Prod", null), subscription("b", "Lab", null)]
    if (path.endsWith("/services/") && !init)
      return Promise.resolve({ results: listed })
    if (path.endsWith("/places/"))
      return Promise.resolve({
        results: places,
        may_answer: true,
        may_create: true,
      })
    if (/virt-(changes|networks)\/\?/.test(path))
      return Promise.resolve({ results, count: results.length })
    if (path === "/api/integrations/enabled/") return Promise.resolve({})
    return Promise.resolve({ results: [], count: 0, id: "new" })
  })
})
afterEach(cleanup)

describe("the subscriptions", () => {
  it("are listed by themselves, with none switched on", async () => {
    const saved = vi.fn()
    mountWithRouter(() => (
      <AzureSubscriptions source={SOURCE} onChosen={saved} />
    ))
    const boxes = await screen.findAllByRole("switch")
    expect(boxes.map((b) => b.getAttribute("aria-checked"))).toEqual([
      "false",
      "false",
    ])
    expect(sent("/services/")).toEqual([])
    fireEvent.click(screen.getByRole("switch", { name: "Sync Prod" }))
    fireEvent.click(screen.getByRole("button", { name: "Save and sync" }))
    await waitFor(() => expect(saved).toHaveBeenCalled())
    expect(sent("/services/")).toEqual([{ chosen: ["a"], seen: ["a", "b"] }])
    expect(sent("/sync/")).toHaveLength(1)
  })
})

it("doesn't say the state of a subscription without access", async () => {
  listed = [
    subscription("a", "Prod", true),
    { ...subscription("b", "Lab", true), state: "", gone: true },
  ]
  mountWithRouter(() => <AzureSubscriptions source={SOURCE} onChosen={noop} />)
  const row = (await screen.findByText("No access")).closest("tr")
  expect(row?.textContent).toContain("Lab")
  expect(row?.textContent).not.toContain("Enabled")
  expect(screen.getByText("-").closest("tr")).toBe(row)
})

describe("a virtual network in the change list", () => {
  const change = (more: Partial<VirtChange>): Partial<VirtChange> => ({
    id: "x",
    kind: "new_prefix",
    kind_display: "New network",
    vm: null,
    vmid: null,
    node: "",
    network: "n1",
    network_known: false,
    guest_key: "sub/1",
    vm_name: "hub-vnet",
    candidates: [],
    ...more,
  })
  const vrf = { id: null, name: "Global", new: false }
  const prefixes = [{ cidr: "10.0.0.0/16" }, { cidr: "10.0.1.0/24" }]

  it("says its ranges and VRF, and is added at one press", async () => {
    results = [change({ detail: { prefixes, vrf } })]
    mountWithRouter(() => <VirtChangesPanel source={SOURCE} />)
    expect(await screen.findByText("10.0.0.0/16, 10.0.1.0/24")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Add network" }))
    await waitFor(() => expect(sent("/accept/")).toEqual([{}]))
  })

  it("asks when its range is recorded already", async () => {
    results = [
      change({
        kind: "match_prefix",
        detail: {
          prefixes,
          vrf,
          same: true,
          reason: "10.0.1.0/24 is in Global already",
        },
      }),
    ]
    mountWithRouter(() => <VirtChangesPanel source={SOURCE} />)
    fireEvent.click(await screen.findByRole("button", { name: "Choose…" }))
    const add = await screen.findByRole("button", { name: "Add network" })
    expect(add).toHaveProperty("disabled", true)
    fireEvent.keyDown(screen.getByRole("combobox", { name: /VRF/ }), {
      key: "Enter",
    })
    fireEvent.click(
      await screen.findByRole("option", {
        name: "Global: it is the same network",
      })
    )
    fireEvent.click(add)
    await waitFor(() => expect(sent("/accept/")).toEqual([{ vrf_id: null }]))
  })

  it("adds prefixes to a network that is in Danbyte", async () => {
    const more = { network_known: true }
    results = [
      change({ ...more, id: "1", detail: { prefixes, vrf } }),
      change({ ...more, id: "2", detail: { prefixes: [prefixes[0]], vrf } }),
      change({
        ...more,
        id: "3",
        guest_key: "public",
        detail: { prefixes: [{ cidr: "20.0.0.1/32" }], vrf },
      }),
      change({
        ...more,
        id: "4",
        kind: "match_prefix",
        detail: { prefixes: [prefixes[0]], vrf },
      }),
    ]
    mountWithRouter(() => <VirtChangesPanel source={SOURCE} />)
    for (const name of ["Add prefixes", "Add prefix", "Add address"])
      expect(await screen.findByRole("button", { name })).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Add network" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Choose…" }))
    await screen.findByRole("dialog")
    expect(screen.getByRole("button", { name: "Add prefix" })).toBeTruthy()
  })

  it("is never offered as the same when another one has the range", async () => {
    results = [
      change({
        kind: "match_prefix",
        detail: { prefixes, vrf, reason: "It is used by lab-vnet in Global" },
      }),
    ]
    mountWithRouter(() => <VirtChangesPanel source={SOURCE} />)
    fireEvent.click(await screen.findByRole("button", { name: "Choose…" }))
    fireEvent.keyDown(await screen.findByRole("combobox", { name: /VRF/ }), {
      key: "Enter",
    })
    await screen.findByRole("option", { name: /A new VRF/ })
    expect(screen.queryByRole("option", { name: /same network/ })).toBeNull()
  })
})

it("lists the networks without the row of public addresses", async () => {
  results = [
    {
      id: "1",
      name: "hub-vnet",
      ext_key: "a/1",
      state: "here",
      vrf: null,
      prefixes: [{ id: "p", cidr: "10.0.0.0/16" }],
      facts: { region: "westeurope" },
      region_name: "West Europe",
    },
    { id: "2", name: "Public addresses", ext_key: "public", state: "here" },
  ]
  mountWithRouter(() => <AzureNetworks sourceId="s1" onReview={noop} />)
  expect(await screen.findByText("10.0.0.0/16")).toBeTruthy()
  expect(screen.getByText("Global")).toBeTruthy()
  expect(screen.getByText("West Europe")).toBeTruthy()
  expect(screen.queryByText("Public addresses")).toBeNull()
})

it.each([
  [3, 2, "1 VM and 2 networks have no site yet."],
  [3, 1, "2 VMs and 1 network have no site yet."],
  [2, 2, "2 networks have no site yet."],
  [1, 1, "1 network has no site yet."],
  [1, 0, "1 VM has no site yet."],
  [4, 0, "4 VMs have no site yet."],
  [3, undefined, "VMs or networks there have no site yet."],
])("says what has no site: %s, networks %s", async (count, networks, text) => {
  const place = { scope: "datacenter", name: "westeurope", count, networks }
  places = [{ ...place, label: "West Europe", similar: [] }]
  mountWithRouter(() => (
    <VirtPlaces source={{ ...SOURCE, unplaced: [place] }} />
  ))
  expect(await screen.findByText(text)).toBeTruthy()
})

it("asks for a region by its name and answers with its code", async () => {
  const place = { scope: "datacenter", name: "westeurope", count: 1 }
  places = [{ ...place, networks: 0, label: "West Europe", similar: [] }]
  mountWithRouter(() => (
    <VirtPlaces source={{ ...SOURCE, unplaced: [place] }} />
  ))
  expect(await screen.findByText("Where is West Europe?")).toBeTruthy()
  fireEvent.click(
    screen.getByRole("button", { name: "Create site “West Europe”" })
  )
  await waitFor(() => expect(sent("/places/")).toHaveLength(1))
  expect(sent("/api/sites/")).toEqual([
    { name: "West Europe", gateway_policy: "first" },
  ])
  expect(sent("/places/")[0]).toMatchObject({ name: "westeurope" })
})

it("asks for the secret again when the application changes", async () => {
  mountWithRouter(() => <SourceDialog source={SOURCE} onOpenChange={noop} />)
  const save = await screen.findByRole("button", { name: "Save" })
  expect(save).toHaveProperty("disabled", false)
  fireEvent.change(screen.getByLabelText(/Application ID/), {
    target: { value: "other" },
  })
  expect(save).toHaveProperty("disabled", true)
  fireEvent.change(screen.getByLabelText(/Client secret/), {
    target: { value: "s" },
  })
  fireEvent.click(save)
  await waitFor(() =>
    expect(sent("/api/virtualization-sources/s1/", "PATCH")).toHaveLength(1)
  )
  expect(sent("/api/virtualization-sources/s1/", "PATCH")[0]).toMatchObject({
    kind: "azure",
    directory_id: "dir",
    client_id: "other",
    secret: "s",
    sync_nat: true,
    vrf_per_network: false,
  })
})

it("says what a sync read", () => {
  expect(syncResult(SOURCE)).toBe("No subscription is chosen yet.")
  expect(
    syncResult({
      ...SOURCE,
      services_chosen: 1,
      pending_count: 2,
      last_sync_counts: { networks: 1, vms: 3 },
    })
  ).toBe("1 virtual network and 3 VMs read, 2 to review.")
})

it("shows what Azure says about a VM", () => {
  expect(
    factRows({ size: "Standard_B1ls", region_name: "West Europe" }).map((r) => [
      r.label,
      r.value,
    ])
  ).toEqual([
    ["Region", "West Europe"],
    ["Size", "Standard_B1ls"],
  ])
  const active = { slug: "active", name: "Active" } as never
  expect(powerDiffers("deallocated", active)).toContain("off")
})
