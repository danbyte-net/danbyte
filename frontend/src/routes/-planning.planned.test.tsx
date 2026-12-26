// @vitest-environment jsdom
import type { ReactNode } from "react"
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
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest"

import type { PlannedRow } from "@/lib/api"
import { Route } from "./planning.index"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { username: "alice", perms: [], permissions: {} },
    canDo: () => true,
    can: () => true,
    humanIds: false,
  }),
  objCan: (_o: unknown, _a: string, fallback: boolean) => fallback,
}))
vi.mock("@/components/list-page-shell", () => ({
  ListPageShell: ({
    rail,
    actions,
    children,
  }: {
    rail?: ReactNode
    actions?: ReactNode
    children: ReactNode
  }) => (
    <div>
      {rail}
      {actions}
      {children}
    </div>
  ),
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  ;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub
}
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false

const CHANGE: PlannedRow = {
  kind: "change",
  id: "c1",
  date: "2026-12-01",
  late: true,
  title: "Swap PSU",
  state: { name: "Planned", color: "" },
  site: { id: "s1", name: "Aarhus" },
  person: { id: 2, username: "bob", display_name: "Bob" },
  change: {
    kind: "update",
    object_type: "api.device",
    object_id: "d1",
    object_name: "sw1",
    display: [{ field: "status", label: "Status", from: "Active", to: "Off" }],
    task: null,
    task_title: "",
    board: null,
    note: "",
  },
}
const DELIVERY: PlannedRow = {
  kind: "delivery",
  id: "dl1",
  date: "2026-12-22",
  late: false,
  title: "Delivery 4",
  state: { name: "Sent", color: "" },
  site: { id: "s1", name: "Aarhus" },
  person: null,
  delivery: { numid: 4, state: "sent", from_name: "HQ", to_name: "Aarhus" },
}

function page(rows: PlannedRow[]) {
  return {
    count: rows.length,
    late: rows.filter((r) => r.late).length,
    kinds: { change: 1, delivery: 1, maintenance: 0, task: 0 },
    page: 1,
    page_size: 50,
    results: rows,
  }
}

beforeAll(async () => {
  const lazy = Route.options.component as { preload?: () => Promise<void> }
  await lazy.preload?.()
})
beforeEach(() => {
  apiMock.mockImplementation((path: string, init?: RequestInit) => {
    if (path.startsWith("/api/planning/planned/"))
      return Promise.resolve(page([CHANGE, DELIVERY]))
    if (path === "/api/planning/planned-changes/apply-many/") {
      const body = JSON.parse(String(init?.body)) as { preview?: boolean }
      return Promise.resolve({
        preview: !!body.preview,
        applied: body.preview ? 0 : 1,
        results: [
          {
            id: "c1",
            ok: true,
            error: "",
            label: "Swap PSU",
            display: CHANGE.change!.display,
          },
        ],
      })
    }
    return Promise.resolve({
      count: 0,
      results: [],
      next: null,
      previous: null,
    })
  })
})
afterEach(() => {
  cleanup()
  apiMock.mockReset()
})

function renderAt(url: string) {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/planning/",
        component: Route.options.component,
      }),
      ...[
        "/planning/boards",
        "/planning/calendar",
        "/sites/$id",
        "/devices/$id",
        "/deliveries/$id",
      ].map((path) =>
        createRoute({
          getParentRoute: () => root,
          path,
          component: () => null,
        })
      ),
    ]),
    history: createMemoryHistory({ initialEntries: [url] }),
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
  return router
}

const plannedCalls = () =>
  apiMock.mock.calls
    .map(([p]) => p)
    .filter((p) => p.startsWith("/api/planning/planned/"))

describe("Planned page", () => {
  it("lists every kind, late first, with Boards and Calendar beside it", async () => {
    renderAt("/planning/")
    expect(await screen.findByRole("link", { name: "Swap PSU" })).toBeTruthy()
    expect(screen.getByRole("link", { name: "Delivery 4" })).toBeTruthy()
    // The badge on the row, and the rail's filter heading.
    expect(screen.getAllByText("Late")).toHaveLength(2)
    expect(screen.getByText(/sw1 · Status: Active → Off/)).toBeTruthy()
    for (const name of ["Planned", "Boards", "Calendar"])
      expect(screen.getByRole("button", { name })).toBeTruthy()
  })

  it("filters by kind, person and late from the URL", async () => {
    renderAt("/planning/?kind=change&person=me&late=1")
    await screen.findByRole("link", { name: "Swap PSU" })
    const last = plannedCalls().at(-1)!
    expect(last).toContain("kind=change")
    expect(last).toContain("person=me")
    expect(last).toContain("late=1")
  })

  it("applies the ticked changes after a preview", async () => {
    renderAt("/planning/")
    await screen.findByRole("link", { name: "Swap PSU" })
    fireEvent.click(screen.getByRole("checkbox", { name: "Select row" }))
    fireEvent.click(await screen.findByRole("button", { name: "Apply 1" }))
    const dialog = await screen.findByRole("dialog")
    expect(await within(dialog).findByText("Ready")).toBeTruthy()
    fireEvent.click(within(dialog).getByRole("button", { name: "Apply 1" }))
    await waitFor(() =>
      expect(within(dialog).getByText("Applied")).toBeTruthy()
    )
    const posts = apiMock.mock.calls.filter(
      ([p]) => p === "/api/planning/planned-changes/apply-many/"
    )
    expect(JSON.parse(String(posts[0][1]?.body))).toEqual({
      ids: ["c1"],
      preview: true,
    })
    expect(JSON.parse(String(posts[1][1]?.body))).toEqual({
      ids: ["c1"],
      force: false,
    })
  })
})
