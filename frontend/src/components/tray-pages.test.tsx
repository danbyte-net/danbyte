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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import type { TrayType } from "@/lib/api"

import { TrayTypeForm } from "./tray-type-form"
import { TrayTypeUseDialog } from "./tray-type-use-dialog"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => vi.fn(),
  useSearch: () => ({}),
  useRouterState: ({ select }: { select: (s: object) => unknown }) =>
    select({ location: { search: {}, pathname: "/" } }),
  useBlocker: () => ({ status: "idle" }),
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ canDo: () => true, siteSeparation: false, me: {} }),
}))
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
  ResizeObserverStub

const TYPE = {
  id: "t1",
  name: "Basket",
  updated_at: "2026-01-01T00:00:00Z",
} as TrayType
const row = (id: string, over: object = {}) => ({
  id,
  name: id.toUpperCase(),
  floor_plan: { id: "p", name: "Room 1" },
  changes: ["width_mm", "lanes"],
  by_hand: [],
  may_change: true,
  ...over,
})
const wrap = (node: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>
  )
const posts = (path: string) =>
  apiMock.mock.calls
    .filter(([p, init]) => p === path && init?.method === "POST")
    .map(
      ([, init]) => JSON.parse(String(init?.body)) as Record<string, unknown>
    )

let trays: object[] = []
beforeEach(() => {
  apiMock.mockImplementation((path, init) => {
    const body = init?.body ? JSON.parse(String(init.body)) : {}
    if (path === "/api/tray-types/t1/apply/")
      return Promise.resolve({
        trays,
        changed: body.dry_run ? 0 : body.trays.length,
        hidden_tray_count: 0,
      })
    if (path === "/api/tray-types/" && init?.method === "POST")
      return Promise.resolve({ ...TYPE, ...body })
    return Promise.resolve({
      count: 0,
      next: null,
      previous: null,
      results: [],
    })
  })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("using a tray type on its trays", () => {
  it("leaves out those changed by hand until they are ticked", async () => {
    trays = [
      row("a"),
      row("b", { by_hand: ["width_mm"] }),
      row("c", { changes: [] }),
      row("d", { may_change: false }),
    ]
    wrap(<TrayTypeUseDialog type={TYPE} open onClose={vi.fn()} />)
    const button = await screen.findByRole("button", { name: "Change 1 tray" })
    expect(screen.queryByText("C")).toBeNull()
    expect(screen.getByText("1 tray has it already.")).toBeTruthy()
    fireEvent.click(screen.getByRole("checkbox", { name: "Change B" }))
    expect(button.textContent).toBe("Change 2 trays")
    fireEvent.click(button)
    await waitFor(() =>
      expect(posts("/api/tray-types/t1/apply/")).toEqual([
        { dry_run: true },
        { trays: ["a", "b"] },
      ])
    )
  })

  it("doesn't open after a save when no tray differs", async () => {
    trays = [row("c", { changes: [] })]
    const onClose = vi.fn()
    wrap(<TrayTypeUseDialog type={TYPE} open onlyIfNeeded onClose={onClose} />)
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(screen.queryByRole("dialog")).toBeNull()
  })
})

describe("the tray type form", () => {
  it("sends the lanes made in the lane editor", async () => {
    const onSaved = vi.fn()
    wrap(<TrayTypeForm onSaved={onSaved} onCancel={vi.fn()} />)
    fireEvent.change(screen.getByLabelText(/^Name/), {
      target: { value: "Basket" },
    })
    fireEvent.change(screen.getByLabelText(/^Width/), {
      target: { value: "300" },
    })
    fireEvent.click(screen.getByLabelText(/^Default for new trays/))
    fireEvent.click(screen.getByRole("button", { name: "Add lanes" }))
    const editor = await screen.findByRole("dialog")
    fireEvent.click(within(editor).getByRole("button", { name: "Add lane" }))
    fireEvent.click(within(editor).getByRole("button", { name: "Done" }))
    fireEvent.click(screen.getByRole("button", { name: "Create tray type" }))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [body] = posts("/api/tray-types/")
    expect(body).toMatchObject({
      name: "Basket",
      level: "overhead",
      width_mm: 300,
      side_height_mm: null,
      is_default: true,
      owning_site_id: null,
    })
    expect((body.lanes as unknown[]).length).toBeGreaterThan(0)
  })
})
