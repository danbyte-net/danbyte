// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import type { Blueprint } from "@/lib/api"
import { BlueprintForm } from "./blueprint-form"

// The Scope field: shown under site separation, sent as owning_site_id on
// create (a site editor's own site preselected), shown read-only on edit.

const { apiMock, meState } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  meState: { separation: true },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: {
      site_separation: meState.separation,
      editable_sites: meState.separation ? ["s1"] : "all",
    },
    siteSeparation: meState.separation,
    editableSites: meState.separation ? ["s1"] : "all",
    canDo: () => true,
  }),
  objCan: () => true,
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => () => {},
  useRouterState: (opts: {
    select: (s: { location: { search: object } }) => unknown
  }) => opts.select({ location: { search: {} } }),
}))
vi.mock("@/components/code-editor", () => ({
  CodeEditor: () => null,
}))

beforeEach(() => {
  meState.separation = true
  localStorage.setItem("danbyte.blueprintEditor", "yaml")
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (path.startsWith("/api/sites/"))
      return Promise.resolve({
        count: 1,
        next: null,
        previous: null,
        results: [{ id: "s1", name: "Amsterdam" }],
      })
    if (path === "/api/blueprints/check/")
      return Promise.resolve({ ok: true, errors: [], parameters: [] })
    if (init?.method === "POST" || init?.method === "PATCH")
      return Promise.resolve({
        id: "b1",
        version: 1,
        ...(JSON.parse(String(init.body)) as object),
      })
    return Promise.resolve({})
  })
})
afterEach(cleanup)

function renderForm(blueprint?: Blueprint) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <BlueprintForm
        blueprint={blueprint}
        onSaved={() => {}}
        onCancel={() => {}}
      />
    </QueryClientProvider>
  )
}

function saved(): Record<string, unknown> {
  const write = apiMock.mock.calls.find(
    ([p, i]) =>
      (i?.method === "POST" && p === "/api/blueprints/") ||
      i?.method === "PATCH"
  )
  expect(write).toBeTruthy()
  return JSON.parse(String(write![1]!.body)) as Record<string, unknown>
}

describe("BlueprintForm scope", () => {
  it("shows Scope with separation on and sends owning_site_id", async () => {
    renderForm()
    expect(screen.getByText("Scope")).toBeTruthy()
    fireEvent.change(screen.getByPlaceholderText("Branch office"), {
      target: { value: "Branch" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Create" }))
    await waitFor(() => expect(saved().owning_site_id).toBe("s1"))
  })

  it("hides Scope with separation off and sends no owning_site_id", async () => {
    meState.separation = false
    renderForm()
    expect(screen.queryByText("Scope")).toBeNull()
    fireEvent.change(screen.getByPlaceholderText("Branch office"), {
      target: { value: "Branch" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Create" }))
    await waitFor(() => expect(saved()).not.toHaveProperty("owning_site_id"))
  })

  it("shows the scope on edit without sending it", async () => {
    renderForm({
      id: "b1",
      name: "Branch",
      slug: "branch",
      description: "",
      body: "objects: []\n",
      version: 1,
      owning_site: { id: "s1", name: "Amsterdam" },
    } as Blueprint)
    expect(screen.getByText("Scope")).toBeTruthy()
    await waitFor(() => expect(screen.getByText("Local - Amsterdam")).toBeTruthy())
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
    await waitFor(() => expect(saved()).not.toHaveProperty("owning_site_id"))
  })
})
