// @vitest-environment jsdom
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRouter,
} from "@tanstack/react-router"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest"

import type { Tenant } from "@/lib/api"
import { TenantTile } from "@/components/tenant-tile"

const TENANT = {
  id: "t1",
  name: "Acme",
  slug: "acme",
  color: "#3b82f6",
  picture: null,
  description: "",
  is_active: true,
  group: null,
  updated_at: "2026-12-25T10:00:00Z",
} as unknown as Tenant
const LOGO = { url: "/media/tenant-pictures/a.webp", ground: "dark" as const }

const state = vi.hoisted(() => ({ superuser: true }))
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (load) => ({ ...(await load<object>()), api }))
vi.mock("@/lib/api-all", () => ({
  apiAll: () => Promise.resolve({ results: [] }),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { is_superuser: state.superuser, permissions: {} },
    canDo: () => true,
  }),
  objCan: () => true,
}))
vi.mock("@/components/edit-page-shell", () => ({
  EditPageShell: ({ children }: { children: React.ReactNode }) => children,
}))
vi.mock("@tanstack/react-router", async (load) => ({
  ...(await load<object>()),
  createFileRoute: () => (opts: object) => ({
    ...opts,
    useParams: () => ({ id: "t1" }),
  }),
  useNavigate: () => () => {},
}))

let Page: React.ComponentType
// The first load is slow on a busy machine.
beforeAll(async () => {
  const { Route } = await import("./tenants.$id_.edit")
  Page = (Route as unknown as { component: React.ComponentType }).component
  await (Page as unknown as { preload?: () => Promise<void> }).preload?.()
}, 60_000)

let now: Tenant
beforeEach(() => {
  vi.stubGlobal("scrollTo", () => {})
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
  )
  state.superuser = true
  now = TENANT
  api.mockReset()
  api.mockImplementation((_url: string, init?: RequestInit) => {
    if (init?.method === "POST") now = { ...now, picture: LOGO }
    if (init?.method === "DELETE") now = { ...now, picture: null }
    return Promise.resolve(now)
  })
})
afterEach(cleanup)

const tiles = () =>
  [...document.querySelectorAll<HTMLElement>("[data-tenant-tile]")].map(
    (t) => t.dataset.tenantTile
  )

/** The switcher, which only reads what is there. */
function Active() {
  const { data } = useQuery<Tenant>({
    queryKey: ["tenant-active"],
    queryFn: () => Promise.reject(new Error("Not asked")),
    enabled: false,
  })
  return <TenantTile tenant={data ?? null} size="lg" />
}

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(["tenant-active"], TENANT)
  const root = createRootRoute({
    component: () => (
      <>
        <Active />
        <Page />
      </>
    ),
  })
  const router = createRouter({
    routeTree: root,
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
}

it("uploads and removes at once, and leaves what is typed", async () => {
  show()
  const name = await screen.findByDisplayValue("Acme")
  fireEvent.change(name, { target: { value: "Acme Nordic" } })
  const file = new File(["x"], "logo.png", { type: "image/png" })
  fireEvent.change(screen.getByLabelText("Picture file"), {
    target: { files: [file] },
  })
  await waitFor(() => expect(tiles()).toEqual(["dark", "dark"]))
  const [url, init] = api.mock.calls.find(([, i]) => i?.method === "POST")!
  expect(url).toBe("/api/tenants/t1/picture/")
  expect((init.body as FormData).get("file")).toBeTruthy()
  expect(screen.getByDisplayValue("Acme Nordic")).toBeTruthy()

  fireEvent.click(screen.getByRole("button", { name: "Remove" }))
  await waitFor(() => expect(tiles()).toEqual(["letter", "letter"]))
  expect(screen.getByDisplayValue("Acme Nordic")).toBeTruthy()
})

it("is there for superusers only", async () => {
  state.superuser = false
  show()
  await screen.findByDisplayValue("Acme")
  expect(screen.queryByRole("button", { name: "Upload" })).toBeNull()
})

it("draws the letter without a picture, and when it can't be read", () => {
  const { container, rerender } = render(<TenantTile tenant={TENANT} />)
  expect(container.textContent).toBe("A")
  rerender(<TenantTile tenant={{ ...TENANT, picture: LOGO }} />)
  expect(container.textContent).toBe("")
  fireEvent.error(container.querySelector("img")!)
  expect(container.textContent).toBe("A")
  rerender(<TenantTile tenant={null} />)
  expect(container.textContent).toBe("·")
})
