// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import { TooltipProvider } from "@/components/ui/tooltip"
import { ReadyMadeRules } from "./ready-made"

const apiMock = vi.hoisted(() =>
  vi.fn<(p: string, i?: RequestInit) => unknown>()
)
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: async (p: string, i?: RequestInit) => apiMock(p, i),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => () => undefined,
}))
afterEach(cleanup)

const entry = (key: string, group: string, more = {}) => ({
  key,
  group,
  name: key,
  looks_for: [key],
  publisher: "",
  source: "read",
  sure: true,
  one_user: false,
  tag: group,
  hosts: 0,
  added: [],
  ...more,
})

it("makes a tag rule and a compliance rule of two ticks", async () => {
  apiMock.mockImplementation((p, i) => {
    if (p !== "/api/tag-rules/ready-made/") throw new Error("not asked here")
    return i?.method === "POST"
      ? { added: 1, compliance: 2 }
      : {
          groups: [
            { key: "games", label: "Games", tag: "gaming" },
            { key: "remote", label: "Remote access", tag: "remote-access" },
          ],
          tags: {},
          entries: [
            entry("Steam", "games", { hosts: 2 }),
            entry("GOG", "games", { added: ["tag"] }),
            entry("AnyDesk", "remote", { sure: false, one_user: true }),
          ],
          may: { tag: true, not_allowed: true },
        }
  })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <ReadyMadeRules />
      </TooltipProvider>
    </QueryClientProvider>
  )
  fireEvent.click(await screen.findByLabelText("Tag Steam"))
  fireEvent.click(screen.getByLabelText("Steam is not allowed"))
  fireEvent.click(screen.getByLabelText("AnyDesk is not allowed"))
  // Added before: ticked and fixed.
  expect(screen.getByLabelText<HTMLButtonElement>("Tag GOG").disabled).toBe(
    true
  )
  fireEvent.click(screen.getByText("Add 1 tag rule and 2 compliance rules"))
  await waitFor(() =>
    expect(
      JSON.parse(
        String(
          apiMock.mock.calls.find(([, i]) => i?.method === "POST")?.[1]?.body
        )
      )
    ).toEqual({
      items: [
        { key: "Steam", tag: true, not_allowed: "warning" },
        { key: "AnyDesk", tag: false, not_allowed: "warning" },
      ],
    })
  )
  fireEvent.click(screen.getByText("Only what is on your hosts"))
  expect(screen.queryByText("AnyDesk")).toBeNull()
})
