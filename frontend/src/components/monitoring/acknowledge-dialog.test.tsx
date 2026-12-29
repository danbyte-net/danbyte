// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import { AcknowledgeDialog } from "./acknowledge-dialog"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { perms: [] }, canDo: () => true }),
}))

afterEach(cleanup)

const alert = (id: string, more = {}) => ({
  id,
  where: `10.0.0.${id}`,
  kind: "icmp",
  severity: "critical",
  status: "firing",
  acknowledged: false,
  template: null,
  ...more,
})

it("acknowledges what is still open, after the button", async () => {
  apiMock.mockImplementation((path) =>
    Promise.resolve(
      path.startsWith("/api/monitoring/alerts/?")
        ? {
            counts: {},
            results: [
              alert("1"),
              alert("2"),
              alert("3", { acknowledged: true, acknowledged_by_name: "Bob" }),
              alert("4", { status: "resolved" }),
            ],
          }
        : {}
    )
  )
  const posted = () =>
    apiMock.mock.calls
      .filter(([, init]) => init?.method === "POST")
      .map(([path]) => path)
  const closed = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AcknowledgeDialog ids="1,2,3,4" onClose={closed} />
    </QueryClientProvider>
  )
  await screen.findByText("Acknowledge 2 alerts")
  screen.getByText("Acknowledged by Bob")
  expect(posted()).toEqual([])
  fireEvent.click(screen.getByRole("button", { name: "Acknowledge" }))
  await vi.waitFor(() => expect(closed).toHaveBeenCalled())
  expect(posted()).toEqual([
    "/api/monitoring/alerts/1/ack/",
    "/api/monitoring/alerts/2/ack/",
  ])
})
