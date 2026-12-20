// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { RBACGroup } from "@/lib/api"
import { GroupForm } from "./group-form"

const { apiMock, saveMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
  saveMock: vi.fn<(args: { payload: unknown }) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/save-object", async (orig) => ({
  ...(await orig<object>()),
  useSaveObject: () => saveMock,
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ siteSeparation: false }) }))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  globalThis.ResizeObserver = ResizeObserverStub
}
Element.prototype.scrollIntoView = () => {}
Element.prototype.hasPointerCapture = () => false

const GROUP: RBACGroup = {
  id: 7,
  name: "Head office",
  description: "",
  built_in: false,
  user_count: 2,
  permission_count: 1,
}

beforeEach(() => {
  saveMock.mockReset().mockResolvedValue(GROUP)
  apiMock.mockReset().mockResolvedValue({
    value: "b1",
    options: [
      { id: "sites", name: "Sites", built_in: true },
      { id: "b1", name: "NOC", built_in: false },
    ],
  })
})
afterEach(cleanup)

const show = () => {
  const root = createRootRoute({
    component: () => (
      <GroupForm group={GROUP} onSaved={() => {}} onCancel={() => {}} />
    ),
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
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
}
const save = async () => {
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
  await waitFor(() => expect(saveMock).toHaveBeenCalled())
  return saveMock.mock.calls[0][0].payload
}

describe("a group's starting dashboard", () => {
  it("is shown, and not sent when it was not touched", async () => {
    show()
    await screen.findByText("NOC")
    expect(apiMock).toHaveBeenCalledWith(
      "/api/groups/start-dashboards/?group=7"
    )
    expect(await save()).not.toHaveProperty("start_dashboard")
  })

  it("is sent when picked", async () => {
    show()
    fireEvent.click(await screen.findByText("NOC"))
    fireEvent.click(await screen.findByText("Sites"))
    expect(await save()).toMatchObject({ start_dashboard: "sites" })
  })

  it("is left out for someone who may not choose it", async () => {
    apiMock.mockRejectedValue(new Error("403"))
    show()
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(screen.queryByText("Starting dashboard")).toBeNull()
  })
})
