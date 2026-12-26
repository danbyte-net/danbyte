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
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { PlanStaged, useSaveObject } from "@/lib/save-object"
import { PlanDetailsHost } from "./plan-details"

// Saving a form in plan mode asks for a title, a date, a responsible person
// and (optionally) a task, then records the change - with or without a task.

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  ;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub
}
if (!("scrollIntoView" in Element.prototype))
  (Element.prototype as unknown as Record<string, unknown>).scrollIntoView =
    () => {}

const { apiMock, toastMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  toastMock: Object.assign(vi.fn(), {
    success: vi.fn(),
    error: vi.fn(),
    dismiss: vi.fn(),
  }),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("sonner", async (orig) => ({
  ...(await orig<object>()),
  toast: toastMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { username: "alice", perms: [], permissions: {} },
    canDo: () => true,
    humanIds: false,
  }),
  objCan: () => true,
}))

const DEVICE = "11111111-2222-3333-4444-555555555555"
let posts: Array<[string, Record<string, unknown>]> = []
let outcome: string = ""

beforeEach(() => {
  posts = []
  outcome = ""
  apiMock.mockReset()
  apiMock.mockImplementation((path: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      posts.push([path, JSON.parse(String(init.body))])
      return Promise.resolve({})
    }
    if (path.startsWith("/api/planning/assignable-users/"))
      return Promise.resolve({
        results: [
          { id: 7, username: "alice", display_name: "Alice", email: "" },
          { id: 8, username: "bob", display_name: "Bob", email: "" },
        ],
      })
    if (path.startsWith("/api/planning/tasks/?"))
      return Promise.resolve({
        count: 1,
        next: null,
        previous: null,
        results: [
          { id: "t1", title: "Rack move", board: "b1", board_name: "Ops" },
        ],
      })
    return new Promise(() => undefined)
  })
})
afterEach(cleanup)

function Form() {
  const save = useSaveObject()
  return (
    <button
      type="button"
      onClick={() =>
        save({
          objectType: "api.device",
          endpoint: "/api/devices/",
          id: DEVICE,
          payload: { name: "sw1", description: "new" },
        }).catch((e) => {
          outcome = e instanceof PlanStaged ? "staged" : "error"
        })
      }
    >
      Save
    </button>
  )
}

function mount(at: string) {
  const root = createRootRoute({
    component: () => (
      <>
        <Outlet />
        <PlanDetailsHost />
      </>
    ),
  })
  const routes = [
    createRoute({
      getParentRoute: () => root,
      path: "/devices/$id/edit",
      component: Form,
    }),
    createRoute({
      getParentRoute: () => root,
      path: "/devices/$id",
      component: () => <p>device page</p>,
    }),
    createRoute({
      getParentRoute: () => root,
      path: "/planning/$boardId",
      component: () => <p>board</p>,
    }),
  ]
  const router = createRouter({
    routeTree: root.addChildren(routes),
    history: createMemoryHistory({ initialEntries: [at] }),
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
  return router
}

describe("Plan a change: the details dialog", () => {
  it("records a change without a task and goes to the object's Planning tab", async () => {
    const router = mount(`/devices/${DEVICE}/edit?plan=new`)
    fireEvent.click(await screen.findByRole("button", { name: "Save" }))
    const dialog = await screen.findByRole("dialog")
    expect(dialog.textContent).toContain("Plan a change")
    fireEvent.change(screen.getByPlaceholderText("optional"), {
      target: { value: "Swap PSU" },
    })
    // The planner is the responsible person until someone else is picked.
    await waitFor(() => expect(dialog.textContent).toContain("Alice"))
    fireEvent.click(screen.getByRole("button", { name: "Plan" }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0]).toEqual([
      "/api/planning/planned-changes/",
      {
        task: null,
        kind: "update",
        object_type: "api.device",
        object_id: DEVICE,
        payload: { name: "sw1", description: "new" },
        title: "Swap PSU",
        planned_for: null,
        responsible: 7,
      },
    ])
    await waitFor(() => expect(outcome).toBe("staged"))
    await waitFor(() =>
      expect(router.state.location.pathname).toBe(`/devices/${DEVICE}`)
    )
    expect(router.state.location.search).toEqual({ tab: "planning" })
  })

  it("keeps the task it came from and goes back to it", async () => {
    const router = mount(`/devices/${DEVICE}/edit?plan=t1&planBoard=b1`)
    fireEvent.click(await screen.findByRole("button", { name: "Save" }))
    await screen.findByRole("dialog")
    fireEvent.click(screen.getByRole("button", { name: "Plan" }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0][1].task).toBe("t1")
    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/planning/b1")
    )
  })

  it("records nothing when closed", async () => {
    mount(`/devices/${DEVICE}/edit?plan=new`)
    fireEvent.click(await screen.findByRole("button", { name: "Save" }))
    await screen.findByRole("dialog")
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
    await waitFor(() => expect(outcome).toBe("staged"))
    expect(posts).toHaveLength(0)
  })
})
