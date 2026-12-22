// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRouter,
} from "@tanstack/react-router"
import type { ReactElement } from "react"
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/api"
import type { SitePlan, SitePlanPrefixRow } from "@/lib/api"
import { SiteAddSpaceDialog } from "./site-add-space-dialog"
import { SiteAddressMap, SiteAddressMapDialog } from "./site-address-map"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api-all", () => ({ apiAll: (path: string) => apiMock(path) }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))

const IT = { id: "r1", name: "IT", slug: "it", color: "#2563eb" } as never
const MGMT = { id: "r2", name: "Mgmt", slug: "m", color: "#fde047" } as never

const row = (
  id: string,
  cidr: string,
  patch: Partial<SitePlanPrefixRow> = {}
): SitePlanPrefixRow => ({
  kind: "prefix",
  id,
  cidr,
  family: 4,
  prefixlen: Number(cidr.split("/")[1]),
  vrf: null,
  site: null,
  site_id: "s1",
  role: null,
  status: null,
  vlan: null,
  description: "",
  used_pct: null,
  used_by: null,
  largest_free: null,
  reserved: false,
  prefixes: 0,
  empty: true,
  spans: [],
  permissions: { change: may, add_child: may },
  ...patch,
})

let may = true
const plan = (): SitePlan => ({
  site: { id: "s1", name: "North" },
  blocks_more: 0,
  unlabelled: true,
  totals: [
    { family: 4, size: "/18", split_pct: 50, free: "/20", reserved: "/20" },
  ],
  roles: [{ id: "r1", name: "IT", color: "#2563eb", size: "/19" }],
  groups: [
    {
      vrf: null,
      family: 4,
      first: "10.20.0.0",
      last: "10.20.79.255",
      size: "/18 + /20",
      blocks: ["b1", "b2"],
    },
  ],
  blocks: [
    {
      ...row("b1", "10.20.0.0/18", { empty: false, prefixes: 2 }),
      children: [
        row("it", "10.20.0.0/19", { role: IT, description: "Offices" }),
        {
          kind: "gap",
          cidr: "10.20.48.0/20",
          prefixlen: 20,
          family: 4,
          whole: false,
        },
      ],
      nested: [row("m", "10.20.1.0/24", { role: MGMT })],
      children_more: 0,
      gaps_more: 0,
    },
    {
      ...row("b2", "10.20.64.0/20", {
        reserved: true,
        permissions: { change: true, add_child: false },
      }),
      children: [],
      nested: [],
      children_more: 0,
      gaps_more: 0,
    },
  ],
})

let prefs: { values: Record<string, unknown>; user_set: string[] }

function show(ui: ReactElement) {
  const router = createRouter({
    routeTree: createRootRoute({ component: () => ui }),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
}

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Element.prototype.scrollIntoView = () => {}
  Element.prototype.hasPointerCapture = () => false
})
beforeEach(() => {
  may = true
  prefs = { values: { space_map_layout: "grid" }, user_set: [] }
  apiMock.mockReset()
  apiMock.mockImplementation((path) => {
    if (path.includes("/site-plan/")) return Promise.resolve(plan())
    if (path.includes("/me/prefs/")) return Promise.resolve(prefs)
    if (path.includes("/available/"))
      return Promise.resolve([{ cidr: "10.20.48.0/20" }])
    return Promise.resolve({ results: [] })
  })
})
afterEach(cleanup)

const band = (name: RegExp) => screen.findByRole("button", { name })
const open = (el: HTMLElement) =>
  fireEvent.keyDown(el, { key: "Enter", code: "Enter" })

it("joins touching blocks and names what is in them", async () => {
  show(<SiteAddressMap siteId="s1" />)
  expect(await screen.findByText("10.20.0.0 - 10.20.79.255")).toBeTruthy()
  await band(/^10\.20\.0\.0\/19, IT, Offices, Nothing in it yet$/)
  await band(/^10\.20\.1\.0\/24, Mgmt/)
  await band(/^10\.20\.48\.0\/20, Free, add prefix$/)
  await band(/^10\.20\.64\.0\/20, Reserved/)
  // A prefix the reader may not view: taken, not named.
  expect(
    screen.getByRole("img", { name: "10.20.32.0 - 10.20.47.255, In use" })
  ).toBeTruthy()
  expect(screen.getByText("IT /19")).toBeTruthy()
  expect(screen.getByText("/20 reserved")).toBeTruthy()
  // Aligned for someone who never chose, whatever the default is.
  expect(document.querySelector("[data-slot=address-bar]")).toBeTruthy()
})

it("keeps the layout someone chose", async () => {
  prefs.user_set = ["space_map_layout"]
  show(<SiteAddressMap siteId="s1" />)
  await waitFor(() =>
    expect(document.querySelector("[data-slot=address-grid]")).toBeTruthy()
  )
  await band(/^10\.20\.0\.0\/19, IT/)
})

it("offers Open, Zoom and Add child, but no child in reserved space", async () => {
  show(<SiteAddressMap siteId="s1" />)
  open(await band(/^10\.20\.0\.0\/19, IT/))
  const items = (await screen.findAllByRole("menuitem")).map(
    (i) => i.textContent
  )
  expect(items).toEqual(["Open", "Zoom", "Add child"])
  const zoom = screen.getByRole("menuitem", { name: "Zoom" })
  expect(zoom.getAttribute("href")).toBe("/prefixes/it?tab=map")
  fireEvent.keyDown(zoom, { key: "Escape" })
  await waitFor(() => expect(screen.queryByRole("menuitem")).toBeNull())
  open(await band(/^10\.20\.64\.0\/20, Reserved/))
  await screen.findByRole("menuitem", { name: "Open" })
  expect(screen.queryByRole("menuitem", { name: "Add child" })).toBeNull()
})

it("adds a prefix where the free space was pressed", async () => {
  show(<SiteAddressMap siteId="s1" />)
  fireEvent.click(await band(/^10\.20\.48\.0\/20, Free/))
  const dialog = await screen.findByRole("dialog")
  expect(within(dialog).getByText(/10\.20\.0\.0\/18/)).toBeTruthy()
  const asked = apiMock.mock.calls.find(([p]) => p.includes("/available/"))![0]
  expect(decodeURIComponent(asked)).toContain("scope=10.20.48.0/20")
})

it("offers a reader no way to add", async () => {
  may = false
  show(<SiteAddressMap siteId="s1" />)
  await screen.findByRole("img", { name: "10.20.48.0/20, Free" })
  open(await band(/^10\.20\.0\.0\/19, IT/))
  await screen.findByRole("menuitem", { name: "Open" })
  expect(screen.queryByRole("menuitem", { name: "Add child" })).toBeNull()
})

it("links from the dialog to the site's own map", async () => {
  show(
    <SiteAddressMapDialog
      site={{ id: "s1", name: "North" }}
      onClose={() => {}}
    />
  )
  const link = await screen.findByRole("link", { name: "Open full page" })
  expect(link.getAttribute("href")).toBe("/sites/s1?tab=prefixes&view=map")
})

it("previews a range, then creates it with the fields", async () => {
  const onClose = vi.fn()
  const base = apiMock.getMockImplementation()!
  apiMock.mockImplementation((path, init) => {
    if (!path.includes("/site-space/")) return base(path, init)
    const body = JSON.parse(init!.body as string)
    if (body.space === "bad")
      return Promise.reject(
        new ApiError(400, { space: ["That range is 46 prefixes."] })
      )
    return Promise.resolve({
      cidrs: ["10.20.64.0/19", "10.20.96.0/20"],
      size: "/19 + /20",
      dry_run: body.dry_run,
      created: body.dry_run
        ? []
        : [
            { id: "1", cidr: "10.20.64.0/19" },
            { id: "2", cidr: "10.20.96.0/20" },
          ],
    })
  })
  show(<SiteAddSpaceDialog siteId="s1" onClose={onClose} />)
  const input = await screen.findByLabelText("Prefix or range")
  const create = screen.getByRole("button", { name: "Create" })
  expect(create.hasAttribute("disabled")).toBe(true)
  fireEvent.change(input, { target: { value: "bad" } })
  expect(await screen.findByText("That range is 46 prefixes.")).toBeTruthy()
  expect(create.hasAttribute("disabled")).toBe(true)
  fireEvent.change(input, {
    target: { value: "10.20.64.0 - 10.20.111.255" },
  })
  expect(await screen.findByText("10.20.96.0/20")).toBeTruthy()
  fireEvent.click(create)
  await waitFor(() => expect(onClose).toHaveBeenCalled())
  const sent = apiMock.mock.calls
    .filter(([p]) => p.includes("/site-space/"))
    .map(([, init]) => JSON.parse(init!.body as string))
  expect(sent.at(-1)).toMatchObject({
    site_id: "s1",
    space: "10.20.64.0 - 10.20.111.255",
    dry_run: false,
  })
  expect(sent.slice(0, -1).every((b) => b.dry_run)).toBe(true)
})
