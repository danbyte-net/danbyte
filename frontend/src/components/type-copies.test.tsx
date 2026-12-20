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
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import type { ReactNode } from "react"
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest"

import { ApiError } from "@/lib/api"
import type { TypeCopyDiff } from "@/lib/api"
import {
  CopyChangesCard,
  CopyToSiteDialog,
  MoveMembersDialog,
  showValue,
} from "./type-copies"

// Local copies of global types (docs/dcim/device-catalog.md#local-copies):
// the copy dialog, a copy's changes, merge back and the move dialog.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
interface MeState {
  editableSites: "all" | string[]
}
const me = vi.hoisted((): MeState => ({ editableSites: "all" }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: {},
    canDo: () => true,
    can: () => true,
    humanIds: false,
    editableSites: me.editableSites,
  }),
  objCan: (_o: unknown, _a: string, fallback: boolean) => fallback,
}))

let get: (path: string) => unknown
let post: (path: string, body: Record<string, unknown>) => unknown
const sent = (what: string) =>
  apiMock.mock.calls
    .filter(([p, i]) => p.endsWith(what) && i?.method)
    .map(([, i]) => JSON.parse(i!.body as string) as Record<string, unknown>)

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
  me.editableSites = "all"
  get = () => ({ results: [] })
  post = () => ({})
  apiMock.mockImplementation((path, init) =>
    Promise.resolve().then(() =>
      init?.method ? post(path, JSON.parse(init.body as string)) : get(path)
    )
  )
})
afterEach(() => {
  cleanup()
  apiMock.mockReset()
})

function renderAt(node: ReactNode) {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/",
        component: () => <>{node}</>,
      }),
      ...["/device-types/$id", "/module-types/$id", "/sites/$id"].map((path) =>
        createRoute({
          getParentRoute: () => root,
          path,
          component: () => <span>landed</span>,
        })
      ),
    ]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: {
            queries: { retry: false },
            mutations: { retry: false },
          },
        })
      }
    >
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
  return router
}

function field(label: string): HTMLElement {
  const el = screen.getByText(label, { selector: "label" }).closest("div.grid")
  if (!(el instanceof HTMLElement)) throw new Error(`no field ${label}`)
  return el
}

describe("Copy to site", () => {
  it("fills the one site and its name, copies and opens the copy", async () => {
    get = () => ({
      results: [
        { id: "s1", name: "Aarhus", name_suggestion: "C9300 (Aarhus)" },
      ],
    })
    post = () => ({ id: "copy1", name: "C9300 (Aarhus)" })
    const router = renderAt(
      <CopyToSiteDialog
        kind="device-types"
        type={{ id: "dt1", name: "C9300" }}
        onClose={() => {}}
      />
    )
    const name = await screen.findByDisplayValue("C9300 (Aarhus)")
    expect(name).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Copy" }))
    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/device-types/copy1")
    )
    expect(sent("/copy/")).toEqual([{ site_id: "s1", name: "C9300 (Aarhus)" }])
  })

  it("asks for a site when there are several, and shows a refused name", async () => {
    get = () => ({
      results: [
        { id: "s1", name: "Aarhus", name_suggestion: "C9300 (Aarhus)" },
        { id: "s2", name: "Bergen", name_suggestion: "C9300 (Bergen)" },
      ],
    })
    post = () => {
      throw new ApiError(400, { name: "Name already in use." })
    }
    renderAt(
      <CopyToSiteDialog
        kind="module-types"
        type={{ id: "mt1", name: "NM-8X" }}
        onClose={() => {}}
      />
    )
    await screen.findByText("Site", { selector: "label" })
    const copy = screen.getByRole("button", { name: "Copy" })
    expect((copy as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(within(field("Site")).getByRole("combobox"))
    fireEvent.click(await screen.findByRole("option", { name: "Bergen" }))
    expect(screen.getByDisplayValue("C9300 (Bergen)")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Copy" }))
    expect(await screen.findByText("Name already in use.")).toBeTruthy()
    expect(sent("/copy/")[0]).toEqual({ site_id: "s2", name: "C9300 (Bergen)" })
  })

  it("says so when there is no site to copy to", async () => {
    renderAt(
      <CopyToSiteDialog
        kind="device-types"
        type={{ id: "dt1", name: "C9300" }}
        onClose={() => {}}
      />
    )
    expect(
      await screen.findByText("No site you may add types at.")
    ).toBeTruthy()
  })
})

const diff = (over: Partial<TypeCopyDiff> = {}): TypeCopyDiff => ({
  origin: { id: "dt1", name: "C9300" },
  copied_at: "2026-12-01T00:00:00Z",
  origin_updated: false,
  local: [
    {
      key: "field:description",
      kind: "field",
      field: "description",
      label: "Description",
      change: "changed",
      before: "switch",
      after: "ours",
    },
    {
      key: "tpl:interface_templates:Gi1/0/5",
      kind: "template",
      section: "interface_templates",
      label: "Interface",
      name: "Gi1/0/5",
      change: "added",
      attrs: [],
    },
  ],
  origin_changes: [],
  conflicts: [],
  same_shape: false,
  ...over,
})

describe("A copy's changes", () => {
  const copy = {
    id: "c1",
    name: "C9300 (Aarhus)",
    copied_from: { id: "dt1", name: "C9300" },
  }

  it("lists what the copy changed and flags an updated origin", async () => {
    get = () =>
      diff({
        origin_updated: true,
        origin_changes: [
          {
            key: "field:description",
            kind: "field",
            field: "description",
            label: "Description",
            change: "changed",
            before: "switch",
            after: "theirs",
          },
        ],
        conflicts: [
          {
            key: "field:description",
            label: "Description",
            name: null,
            local: "ours",
            origin: "theirs",
          },
        ],
      })
    renderAt(
      <CopyChangesCard kind="device-types" type={copy} memberCount={0} />
    )
    expect(await screen.findByText("Origin updated")).toBeTruthy()
    expect(screen.getByText("Gi1/0/5")).toBeTruthy()
    expect(screen.getByText("ours")).toBeTruthy()
    expect(screen.getByText("theirs")).toBeTruthy()
    expect(screen.getAllByText("Conflict")).toHaveLength(2)
  })

  it("hides Merge back from site editors", async () => {
    me.editableSites = ["s1"]
    get = () => diff()
    renderAt(
      <CopyChangesCard kind="device-types" type={copy} memberCount={0} />
    )
    await screen.findByText("Gi1/0/5")
    expect(screen.queryByRole("button", { name: /Merge back/ })).toBeNull()
  })

  it("merges after a choice for every conflict, moving the devices", async () => {
    get = () =>
      diff({
        conflicts: [
          {
            key: "field:description",
            label: "Description",
            name: null,
            local: "ours",
            origin: "theirs",
          },
        ],
      })
    post = (_path, body) =>
      body.dry_run
        ? {
            apply: [],
            missing: (body.choices as Record<string, string>)[
              "field:description"
            ]
              ? []
              : ["field:description"],
            conflicts: [],
          }
        : { applied: 2, moved: 3, deleted: true }
    const router = renderAt(
      <CopyChangesCard kind="device-types" type={copy} memberCount={3} />
    )
    fireEvent.click(await screen.findByRole("button", { name: /Merge back/ }))
    const merge = await screen.findByRole("button", { name: "Merge" })
    await waitFor(() => expect(sent("/merge/")).toHaveLength(1))
    expect((merge as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(within(field("Description")).getByRole("combobox"))
    fireEvent.click(
      await screen.findByRole("option", { name: "This copy: ours" })
    )
    fireEvent.click(screen.getByText("Move 3 devices to C9300"))
    fireEvent.click(screen.getByText("Delete this copy"))
    await waitFor(() =>
      expect((merge as HTMLButtonElement).disabled).toBe(false)
    )
    fireEvent.click(merge)
    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/device-types/dt1")
    )
    const final = sent("/merge/").filter((b) => !b.dry_run)
    expect(final).toEqual([
      {
        choices: { "field:description": "local" },
        move: true,
        delete_copy: true,
      },
    ])
  })
})

describe("Move to another type", () => {
  it("moves the picked devices and shows why a move is refused", async () => {
    get = () => ({
      results: [
        {
          id: "d1",
          name: "sw1",
          site: { id: "s1", name: "Aarhus" },
          can_change: true,
        },
        {
          id: "d2",
          name: "sw2",
          site: { id: "s1", name: "Aarhus" },
          can_change: true,
        },
        { id: "d3", name: "sw3", site: null, can_change: false },
      ],
    })
    post = () => {
      throw new ApiError(400, {
        detail: "C9300 (Aarhus) is no longer the same shape as C9300.",
        problems: ["Interface: Gi1/0/5 only on C9300 (Aarhus)."],
      })
    }
    renderAt(
      <MoveMembersDialog
        kind="device-types"
        source={{ id: "dt1", name: "C9300" }}
        targets={[{ id: "c1", name: "C9300 (Aarhus)" }]}
        onClose={() => {}}
      />
    )
    expect(await screen.findByText("sw1")).toBeTruthy()
    expect(screen.queryByText("sw3")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "All" }))
    fireEvent.click(screen.getByRole("button", { name: "Move 2" }))
    expect(
      await screen.findByText("Interface: Gi1/0/5 only on C9300 (Aarhus).")
    ).toBeTruthy()
    expect(sent("/move-devices/")).toEqual([{ to: "c1", ids: ["d1", "d2"] }])
  })

  it("offers a local copy only its own site's devices", async () => {
    get = () => ({
      results: [
        {
          id: "d1",
          name: "sw1",
          site: { id: "s1", name: "A" },
          can_change: true,
        },
        {
          id: "d2",
          name: "sw2",
          site: { id: "s2", name: "B" },
          can_change: true,
        },
      ],
    })
    renderAt(
      <MoveMembersDialog
        kind="device-types"
        source={{ id: "dt1", name: "C9300" }}
        targets={[{ id: "c1", name: "C9300 (A)", siteId: "s1" }]}
        onClose={() => {}}
      />
    )
    expect(await screen.findByText("sw1")).toBeTruthy()
    expect(screen.queryByText("sw2")).toBeNull()
  })

  it("posts module moves to move-modules", async () => {
    get = () => ({
      results: [
        {
          id: "m1",
          name: "sw1 · NM",
          site: { id: "s1", name: "Aarhus" },
          can_change: true,
        },
      ],
    })
    post = () => ({ moved: 1 })
    const closed = vi.fn()
    renderAt(
      <MoveMembersDialog
        kind="module-types"
        source={{ id: "mt1", name: "NM-8X" }}
        targets={[{ id: "mc1", name: "NM-8X (Aarhus)" }]}
        onClose={closed}
      />
    )
    fireEvent.click(await screen.findByText("sw1 · NM"))
    fireEvent.click(screen.getByRole("button", { name: "Move 1" }))
    await waitFor(() => expect(closed).toHaveBeenCalled())
    expect(sent("/move-modules/")).toEqual([{ to: "mc1", ids: ["m1"] }])
  })
})

describe("showValue", () => {
  it("reads empty, booleans, lists and objects shortly", () => {
    expect(showValue(null)).toBe("-")
    expect(showValue(true)).toBe("Yes")
    expect(showValue(["a", "b"])).toBe("a, b")
    expect(showValue({ a: "x".repeat(80) }).endsWith("…")).toBe(true)
  })
})
