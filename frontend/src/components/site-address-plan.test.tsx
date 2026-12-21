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

import type { SitePlan, SitePlanPrefixRow } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { SiteAddressPlan } from "./site-address-plan"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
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
  role: null,
  status: null,
  vlan: null,
  description: "",
  used_pct: 50,
  used_by: "prefixes",
  largest_free: "/19",
  permissions: { change: may, add_child: may },
  ...patch,
})

const plan = (may: boolean): SitePlan => ({
  site: { id: "s1", name: "Aarhus" },
  unlabelled: true,
  blocks: [
    {
      ...row("p1", "10.20.0.0/18", may),
      children: [
        row("p2", "10.20.0.0/19", may, {
          role: { id: "r1", name: "IT", slug: "it", color: "#2563eb" } as never,
          description: "Offices",
        }),
        {
          kind: "gap",
          cidr: "10.20.32.0/19",
          prefixlen: 19,
          family: 4,
          whole: false,
        },
      ],
      children_more: 0,
      gaps_more: 0,
    },
  ],
})

let may = true

function show() {
  const root = createRootRoute({
    component: () => <SiteAddressPlan siteId="s1" />,
  })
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
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (init?.method) return Promise.resolve(row("p3", "10.20.32.0/19", true))
    if (path.includes("/site-plan/")) return Promise.resolve(plan(may))
    if (path.includes("/available/"))
      return Promise.resolve([{ cidr: "10.20.32.0/19" }])
    return Promise.resolve([])
  })
})
afterEach(cleanup)

it("lists a block, its children and the free space", async () => {
  show()
  expect(await screen.findByText("10.20.0.0/19")).toBeTruthy()
  expect(screen.getByText("10.20.32.0/19")).toBeTruthy()
  expect(screen.getByText("Free")).toBeTruthy()
  expect(screen.getByText("Offices")).toBeTruthy()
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
  await screen.findByDisplayValue("10.20.32.0/19")
  const asked = apiMock.mock.calls.find(([p]) => p.includes("/available/"))![0]
  expect(decodeURIComponent(asked)).toContain("scope=10.20.32.0/19")
  expect(asked).toContain("length=19")
  fireEvent.click(screen.getByRole("button", { name: "Create" }))
  await waitFor(() => expect(writes()).toHaveLength(1))
  expect(writes()[0]).toEqual([
    "POST",
    "/api/prefixes/",
    {
      cidr: "10.20.32.0/19",
      vrf_id: null,
      site_id: "s1",
      role_id: null,
      description: "",
    },
  ])
})
