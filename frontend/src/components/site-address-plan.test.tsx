// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRouter,
} from "@tanstack/react-router"
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest"

import type { SitePlan, SitePlanBlock, SitePlanPrefixRow } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import {
  SiteAddressPlan,
  SiteAddressPlanDialog,
  childLengths,
} from "./site-address-plan"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api-all", () => ({ apiAll: (path: string) => apiMock(path) }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))

const row = (
  id: string,
  cidr: string,
  may: boolean,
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
  used_pct: 50,
  used_by: "prefixes",
  largest_free: "/19",
  reserved: false,
  empty: true,
  permissions: { change: may, add_child: may },
  ...patch,
})

const IT = { id: "r1", name: "IT", slug: "it", color: "#2563eb" } as never
const block = (
  r: SitePlanPrefixRow,
  children: SitePlanBlock["children"] = []
): SitePlanBlock => ({ ...r, children, children_more: 0, gaps_more: 0 })
const gap = (cidr: string, whole = false) => ({
  kind: "gap" as const,
  cidr,
  prefixlen: Number(cidr.split("/")[1]),
  family: 4 as const,
  whole,
  depth: 1 as const,
})
const group = (first: string, last: string, ...blocks: string[]) => ({
  vrf: null,
  family: 4 as const,
  first,
  last,
  size: "/18",
  free: "/19",
  blocks,
})

const plan = (may: boolean): SitePlan => ({
  site: { id: "s1", name: "Aarhus" },
  unlabelled: true,
  totals: [
    { family: 4, size: "/18", split_pct: 50, free: "/19", reserved: "/20" },
  ],
  roles: [],
  blocks_more: more,
  groups: [group("10.20.0.0", "10.20.63.255", "p1"), ...extra.groups],
  blocks: [
    block(row("p1", "10.20.0.0/18", may), [
      {
        ...row("p2", "10.20.0.0/19", may, { role: IT, description: "Offices" }),
        depth: 1,
      },
      { ...row("p5", "10.20.1.0/24", may, { empty: false }), depth: 2 },
      {
        ...row("p4", "10.20.48.0/24", may, {
          site: { id: "s2", name: "Odense" },
          site_id: "s2",
        }),
        depth: 1,
      },
      gap("10.20.49.0/24"),
      gap("10.20.50.0/23"),
      gap("10.20.52.0/22"),
      gap("10.20.56.0/21"),
    ]),
    ...extra.blocks,
  ],
})

let extra: Pick<SitePlan, "groups" | "blocks"> = { groups: [], blocks: [] }
let may = true
let more = 0
let picker: () => Promise<unknown> = () => Promise.resolve({ results: [] })

function show(ui = <SiteAddressPlan siteId="s1" />) {
  const root = createRootRoute({ component: () => ui })
  const router = createRouter({
    routeTree: root,
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TooltipProvider>
        <RouterProvider router={router as never} />
      </TooltipProvider>
    </QueryClientProvider>
  )
}

const writes = () =>
  apiMock.mock.calls
    .filter(([, init]) => init?.method)
    .map(([path, init]) => [
      init!.method,
      path,
      JSON.parse(init!.body as string),
    ])

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
})
beforeEach(() => {
  may = true
  more = 0
  extra = { groups: [], blocks: [] }
  picker = () => Promise.resolve({ results: [] })
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (init?.method) return Promise.resolve(row("p3", "10.20.56.0/21", true))
    if (path.includes("/site-plan/")) return Promise.resolve(plan(may))
    if (path.includes("/available/"))
      return Promise.resolve([{ cidr: "10.20.56.0/21" }])
    if (path.includes("/prefix-roles/")) return picker()
    return Promise.resolve([])
  })
})
afterEach(cleanup)

const segment = (name: RegExp) => screen.getByRole("button", { name })
const tableRow = (text: string) => screen.getByText(text).closest("tr")!

it("lists two levels and the free space as one row", async () => {
  show()
  expect(await screen.findByText("10.20.0.0/19")).toBeTruthy()
  expect(screen.getByText("10.20.1.0/24").parentElement!.className).toContain(
    "pl-5"
  )
  expect(screen.getByText("10.20.49.0 - 10.20.63.255")).toBeTruthy()
  expect(screen.getAllByText("Free")).toHaveLength(1)
  expect(screen.getByText("Offices")).toBeTruthy()
  // One stretch: its heading is the block, and there is nothing to add up.
  expect(screen.getByText("10.20.0.0/18").closest("table")).toBeNull()
  expect(screen.queryByText("50% split")).toBeNull()
})

it("draws each prefix on the bar where it sits", async () => {
  show()
  await screen.findByText("10.20.0.0/19")
  const it_ = segment(/^10\.20\.0\.0\/19, IT, Offices$/)
  expect(it_.style.left).toBe("0%")
  expect(it_.style.width).toContain("50%")
  expect(it_.style.backgroundColor).toBe("rgb(37, 99, 235)")
  // Without a label of its own it reads as part of what holds it.
  const nested = segment(/^10\.20\.1\.0\/24, No role$/)
  expect(nested.style.backgroundColor).toBe("rgb(37, 99, 235)")
  // Space a prefix the reader may not view takes is in use, unnamed.
  expect(
    segment(/^10\.20\.32\.0 - 10\.20\.47\.255, In use$/).className
  ).toContain("--muted-foreground")
  expect(segment(/, Free$/).className).not.toContain("--muted-foreground")
})

it("links the bar and the table", async () => {
  show()
  await screen.findByText("10.20.0.0/19")
  const it_ = segment(/^10\.20\.0\.0\/19/)
  const nested = segment(/^10\.20\.1\.0\/24/)
  const other = segment(/^10\.20\.48\.0\/24/)
  const dimmed = () =>
    [it_, nested, other].map((s) => s.hasAttribute("data-dim"))
  fireEvent.pointerOver(screen.getByText("10.20.0.0/19"))
  expect(dimmed()).toEqual([false, false, true])
  fireEvent.pointerOver(screen.getByText("10.20.1.0/24"))
  expect(dimmed()).toEqual([true, false, true])
  fireEvent.pointerOver(other)
  expect(tableRow("10.20.48.0/24").hasAttribute("data-hot")).toBe(true)
  fireEvent.click(it_)
  expect(tableRow("10.20.0.0/19").contains(document.activeElement)).toBe(true)
})

it("joins touching blocks, and keeps reserved space plain", async () => {
  const held = { id: "x", name: "Held", slug: "reserved", color: "#f59e0b" }
  extra = {
    groups: [
      group("10.30.0.0", "10.30.31.255", "b1", "b2"),
      group("10.90.0.0", "10.90.15.255", "b3"),
    ],
    blocks: [
      block(row("b1", "10.30.0.0/20", true), [gap("10.30.0.0/20", true)]),
      block(row("b2", "10.30.16.0/20", true), [gap("10.30.16.0/20", true)]),
      block(
        row("b3", "10.90.0.0/20", true, {
          reserved: true,
          role: IT,
          status: held,
          permissions: { change: true, add_child: false },
        })
      ),
    ],
  }
  show()
  await screen.findByText("10.30.0.0 - 10.30.31.255")
  expect(tableRow("10.30.0.0/20")).toBeTruthy()
  expect(screen.getByText("50% split")).toBeTruthy()
  expect(screen.getByText("/20 reserved")).toBeTruthy()
  const link = screen.getByText("10.90.0.0/20")
  const section = link.closest("section")!
  expect(section.querySelector("table")).toBeNull()
  expect(section.textContent).toContain("Held")
  expect(section.textContent).not.toContain("Add child")
  expect(segment(/^10\.90\.0\.0\/20, Reserved$/).style.backgroundColor).toBe("")
})

it("leaves what is past the caps open, and counts it", async () => {
  extra = {
    groups: [group("10.30.0.0", "10.30.15.255", "b1")],
    blocks: [
      {
        ...block(row("b1", "10.30.0.0/20", true), [
          { ...row("c1", "10.30.0.0/24", true), depth: 1 },
        ]),
        children_more: 1200,
        gaps_more: 3,
      },
    ],
  }
  show()
  expect(
    await screen.findByText(/^Not shown: 1.?200 prefixes, 3 free$/)
  ).toBeTruthy()
  // It may be free, so it is not drawn as taken.
  expect(segment(/Not listed$/).className).not.toContain("--muted-foreground")
})

it("opens in a dialog with a link to the site's own", async () => {
  show(
    <SiteAddressPlanDialog
      site={{ id: "s1", name: "Aarhus" }}
      onClose={() => {}}
    />
  )
  const link = await screen.findByRole("link", { name: "Open full page" })
  expect(link.getAttribute("href")).toBe("/sites/s1?tab=prefixes&view=plan")
})

it("offers no edit to a reader", async () => {
  may = false
  show()
  await screen.findByText("10.20.0.0/19")
  expect(screen.getByText("IT")).toBeTruthy()
  expect(screen.queryByRole("combobox")).toBeNull()
  expect(screen.queryByRole("button", { name: /Add/ })).toBeNull()
  expect(screen.queryByRole("button", { name: "Edit description" })).toBeNull()
})

it("saves a description once on Enter, and not on Escape", async () => {
  show()
  await screen.findByText("Offices")
  const edit = () =>
    fireEvent.click(
      screen.getAllByRole("button", { name: "Edit description" })[1]
    )
  edit()
  let input = screen.getByDisplayValue("Offices")
  fireEvent.change(input, { target: { value: "Labs" } })
  fireEvent.keyDown(input, { key: "Escape" })
  expect(writes()).toEqual([])
  edit()
  input = screen.getByDisplayValue("Offices")
  fireEvent.change(input, { target: { value: "Labs" } })
  fireEvent.keyDown(input, { key: "Enter" })
  fireEvent.blur(input)
  await waitFor(() =>
    expect(writes()).toEqual([
      ["PATCH", "/api/prefixes/p2/", { description: "Labs" }],
    ])
  )
})

it("adds a child in the free space at this site", async () => {
  show()
  fireEvent.click(await screen.findByRole("button", { name: "Add" }))
  await screen.findByDisplayValue("10.20.56.0/21")
  const asked = apiMock.mock.calls.find(([p]) => p.includes("/available/"))![0]
  expect(decodeURIComponent(asked)).toContain("scope=10.20.56.0/21")
  expect(asked).toContain("length=21")
  fireEvent.click(screen.getByRole("button", { name: "Create" }))
  await waitFor(() => expect(writes()).toHaveLength(1))
  expect(writes()[0]).toEqual([
    "POST",
    "/api/prefixes/",
    {
      cidr: "10.20.56.0/21",
      vrf_id: null,
      site_id: "s1",
      role_id: null,
      description: "",
    },
  ])
})

it("shows a row's role while the options load, and when they can't be read", async () => {
  picker = () => new Promise(() => {})
  show()
  const cell = await screen.findByRole("combobox", {
    name: /^Role of 10\.20\.0\.0\/19/,
  })
  expect(cell.textContent).toContain("IT")
  cleanup()
  picker = () => Promise.reject(new Error("403"))
  show()
  const again = await screen.findByRole("combobox", {
    name: /^Role of 10\.20\.0\.0\/19/,
  })
  await waitFor(() => expect(again.textContent).toContain("IT"))
})

it("offers a child at another site that site's roles", async () => {
  show()
  await screen.findByText("Odense")
  const asked = apiMock.mock.calls
    .map(([p]) => p)
    .filter((p) => p.includes("/prefix-roles/"))
  expect(asked.some((p) => p.includes("usable_at=s1"))).toBe(true)
  expect(asked.some((p) => p.includes("usable_at=s2"))).toBe(true)
})

it("links to the prefix list for the blocks past the cap", async () => {
  more = 4900
  show()
  const link = await screen.findByRole("link", { name: /4.?900 more/ })
  expect(link.getAttribute("href")).toBe("/prefixes?site=s1")
})

it("offers sizes inside a gap far smaller than its block", () => {
  expect(childLengths({ family: 4, prefixlen: 8 }, 28)).toEqual([
    28, 29, 30, 31, 32,
  ])
  expect(childLengths({ family: 4, prefixlen: 18 }, 18)[0]).toBe(19)
  expect(childLengths({ family: 6, prefixlen: 32 }, 64)[0]).toBe(64)
  expect(childLengths({ family: 4, prefixlen: 32 }, null)).toEqual([])
})
