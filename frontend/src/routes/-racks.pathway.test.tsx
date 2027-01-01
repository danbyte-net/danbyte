// @vitest-environment jsdom
import { Suspense } from "react"
import type { ReactNode } from "react"
import { cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest"

import { Route } from "./racks.$id_.pathways.$key"

// A pathway's own page, found by its key on the rack. One from the kit has no
// row, so it has no journal and no change log.

const { apiMock, at } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  at: { key: "manual:h1" },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true, humanIds: false }),
}))
vi.mock("@/lib/use-url-tab", () => ({
  useUrlTab: (tab: string) => [tab, () => {}],
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  createFileRoute: () => (options: object) => ({
    options,
    useParams: () => ({ id: "r1", key: at.key }),
    useSearch: () => ({}),
  }),
  useNavigate: () => () => {},
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/components/detail-shell", () => ({
  DetailShell: ({
    tabs,
    hero,
    actions,
    edit,
    remove,
    children,
  }: {
    tabs: { value: string; label: string; count?: number }[]
    hero: ReactNode
    actions: ReactNode
    edit: ReactNode
    remove: ReactNode
    children: ReactNode
  }) => (
    <div>
      {hero}
      {actions}
      {edit}
      {remove}
      <ul data-testid="tabs">
        {tabs.map((t) => (
          <li key={t.value}>{`${t.label}${t.count ?? ""}`}</li>
        ))}
      </ul>
      {children}
    </div>
  ),
  DetailHero: ({ title }: { title: ReactNode }) => <h1>{title}</h1>,
  DetailTab: ({ value, children }: { value: string; children: ReactNode }) =>
    value === "overview" ? <div>{children}</div> : null,
}))
vi.mock("@/components/action-ribbon", () => ({
  EditButton: () => <button type="button">Edit</button>,
  DeleteButton: () => <button type="button">Delete</button>,
}))

const row = (over: object) => ({
  key: "manual:h1",
  id: "h1",
  source: "manual",
  kind: "horizontal",
  subkind: "brush",
  side: "",
  face: "front",
  surface: "",
  u_from: 21,
  u_to: 21,
  offset_mm: null,
  depth_mm: null,
  x_mm: null,
  y_mm: null,
  inner_w_mm: null,
  inner_d_mm: null,
  fill_limit_pct: 40,
  name: "",
  description: "",
  label: "Brush 1U U21",
  hidden: false,
  addon: false,
  orphan: false,
  overridden: [],
  accessory_type: { id: "a1", name: "Brush 1U" },
  device: null,
  images: { front: "/media/f.webp", rear: null },
  cables: 3,
  ...over,
})

async function open(key: string) {
  at.key = key
  const Page = Route.options.component!
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <Suspense>
        <Page />
      </Suspense>
    </QueryClientProvider>
  )
}
const tabs = async () =>
  [...(await screen.findByTestId("tabs")).children].map((e) => e.textContent)

beforeAll(async () => {
  const lazy = Route.options.component as { preload?: () => Promise<void> }
  await lazy.preload?.()
})
beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockImplementation((path) => {
    if (path === "/api/racks/r1/")
      return Promise.resolve({ id: "r1", name: "R1" })
    if (path.startsWith("/api/rack-pathways/resolved/"))
      return Promise.resolve({
        units: [1, 42],
        fill_limit_pct: 40,
        items: [
          row({}),
          row({ key: "kit:1", id: null, source: "kit", label: "From kit" }),
        ],
      })
    return Promise.resolve({ count: 0, next: null, results: [] })
  })
})
afterEach(cleanup)

describe("a pathway's page", () => {
  it("shows its picture, facts and tabs", async () => {
    await open("manual:h1")
    expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe(
      "Brush 1U U21"
    )
    expect(document.querySelector("img")?.getAttribute("src")).toBe(
      "/media/f.webp"
    )
    expect(screen.getByText("Brush 1U")).toBeTruthy()
    expect(await tabs()).toEqual([
      "Overview",
      "Cables3",
      "Journal",
      "Change log",
    ])
    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy()
    expect(screen.getByText("Arrange cables")).toBeTruthy()
  })

  it("has no journal, change log or Delete for one from the kit", async () => {
    await open("kit:1")
    expect(await tabs()).toEqual(["Overview", "Cables3"])
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull()
    expect(screen.queryByText("Arrange cables")).toBeNull()
  })

  it("says so when the rack doesn't have it", async () => {
    await open("gone")
    expect(await screen.findByText("Not on this rack")).toBeTruthy()
  })
})
