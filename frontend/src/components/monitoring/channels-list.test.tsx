// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"

import { ChannelsList } from "./channels-list"

const rows = vi.hoisted(() => ({ results: [] as unknown[] }))
vi.mock("@/lib/api-all", () => ({ apiAll: () => Promise.resolve(rows) }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<typeof import("@tanstack/react-router")>()),
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canDo: () => true }),
}))

afterEach(cleanup)

const channel = (over: object) => ({
  id: "1",
  name: "NOC",
  kind: "email",
  config: {},
  on_statuses: [],
  min_severity: "info",
  enabled: true,
  ...over,
})

describe("the list of channels", () => {
  it("marks the one whose last message wasn't sent", async () => {
    rows.results = [
      channel({ last_error: "There is no mail server." }),
      channel({ id: "2", name: "Ops", last_error: "" }),
    ]
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ChannelsList />
      </QueryClientProvider>
    )
    await screen.findByText("Ops")
    expect(screen.getAllByText("not sent")).toHaveLength(1)
  })
})
