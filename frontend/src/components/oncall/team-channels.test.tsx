// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { TeamChannels } from "./team-channels"

const { apiMock, denied } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
  denied: new Set<string>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    canDo: (type: string, action: string) => !denied.has(`${type}.${action}`),
  }),
}))

const channel = (id: string, name: string, over = {}) => ({
  id,
  name,
  kind: "email",
  enabled: true,
  oncall_teams: [{ id: "t1", name: "Network", color: "#2563eb" }],
  ...over,
})

beforeEach(() => {
  denied.clear()
  const results = [
    channel("c1", "Night mails"),
    channel("c2", "Old room", { kind: "teams", enabled: false }),
    channel("c3", "Everybody", { oncall_teams: [] }),
  ]
  apiMock.mockResolvedValue({ count: 3, next: null, results })
})
afterEach(cleanup)

function show(teamId: string) {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/",
        component: () => <TeamChannels teamId={teamId} />,
      }),
    ]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
}

it("lists the channels of the team, and adds one for it", async () => {
  show("t1")
  const link = await screen.findByRole("link", { name: "Night mails" })
  expect(link.getAttribute("href")).toBe("/channels/c1/edit")
  screen.getByText("Old room")
  screen.getByText("off")
  expect(screen.queryByText("Everybody")).toBeNull()
  expect(
    screen.getByRole("link", { name: "Add channel" }).getAttribute("href")
  ).toBe("/channels/new?team=t1")
})

it("says None, without the button for who may not add one", async () => {
  denied.add("notificationchannel.add")
  show("t2")
  await screen.findByText("None")
  expect(screen.queryByRole("link")).toBeNull()
})
