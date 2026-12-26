// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/api"
import { SiteAddSpaceDialog } from "./site-add-space-dialog"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api-all", () => ({
  apiAll: () => Promise.resolve({ results: [] }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
// The footer asks the router whether this is a planned change.
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useRouterState: () => ({}),
}))
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
}
afterEach(cleanup)

it("previews a range, then creates it with the fields", async () => {
  const onClose = vi.fn()
  apiMock.mockImplementation((_path, init) => {
    const body = JSON.parse(init!.body as string)
    if (body.space === "bad")
      return Promise.reject(
        new ApiError(400, { space: ["That range is 46 prefixes."] })
      )
    return Promise.resolve({
      cidrs: ["10.20.64.0/19", "10.20.96.0/20"],
      size: "/19 + /20",
      dry_run: body.dry_run,
      created: body.dry_run
        ? []
        : [
            { id: "1", cidr: "10.20.64.0/19" },
            { id: "2", cidr: "10.20.96.0/20" },
          ],
    })
  })
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <SiteAddSpaceDialog siteId="s1" onClose={onClose} />
    </QueryClientProvider>
  )
  const input = await screen.findByLabelText("Prefix or range")
  const create = screen.getByRole("button", { name: "Create" })
  expect(create.hasAttribute("disabled")).toBe(true)
  fireEvent.change(input, { target: { value: "bad" } })
  expect(await screen.findByText("That range is 46 prefixes.")).toBeTruthy()
  expect(create.hasAttribute("disabled")).toBe(true)
  fireEvent.change(input, {
    target: { value: "10.20.64.0 - 10.20.111.255" },
  })
  expect(await screen.findByText("10.20.96.0/20")).toBeTruthy()
  fireEvent.click(create)
  await waitFor(() => expect(onClose).toHaveBeenCalled())
  const sent = apiMock.mock.calls.map(([, init]) =>
    JSON.parse(init!.body as string)
  )
  expect(sent.at(-1)).toMatchObject({
    site_id: "s1",
    space: "10.20.64.0 - 10.20.111.255",
    dry_run: false,
  })
  expect(sent.slice(0, -1).every((b) => b.dry_run)).toBe(true)
})
