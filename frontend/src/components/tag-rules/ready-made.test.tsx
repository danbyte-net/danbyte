// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import type { ReactNode } from "react"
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
  Link: ({ children }: { children: ReactNode }) => <a href="/x">{children}</a>,
}))
afterEach(cleanup)

const use = (key: string, more = {}) => ({
  key,
  kind: "programs",
  name: key,
  about: "",
  info: "",
  needs: "",
  waits: "",
  hosts: 0,
  error: "",
  tag: { name: `tag-${key}`, color: "" },
  rule: null,
  may: true,
  ...more,
})
const rule = (more = {}) => ({
  id: "r",
  kind: "tag",
  name: "Mine",
  enabled: true,
  changed: false,
  keep: false,
  tags: [{ id: 7, name: "real-tag", color: "" }],
  tagged: 6,
  not_allowed: null,
  ...more,
})
const box = (name: string) => screen.getByLabelText<HTMLButtonElement>(name)

it("switches rules on and off, and says so first", async () => {
  apiMock.mockImplementation((p, i) => {
    if (p === "/api/tag-rules/ready-made/")
      return i?.method === "POST"
        ? { on: 1, off: 1 }
        : {
            uses: [
              use("Remote", { hosts: 6, rule: rule() }),
              use("Games", { hosts: 2 }),
              use("AI", { rule: rule({ enabled: false, changed: true }) }),
              use("Telnet", { hosts: null, waits: "scan" }),
              use("use-missing", {
                kind: "missing",
                hosts: null,
                needs: "names",
              }),
            ],
            may_ban: true,
          }
    if (p === "/api/tag-rules/ready-made/Games/") {
      const { options } = JSON.parse(String(i?.body)) as { options: unknown }
      return {
        key: "Games",
        needs: "",
        options: options ?? {
          programs: ["steam", "gog"],
          versions: {},
          roles: [],
          names: [],
          days: null,
        },
        programs: ["steam", "gog"].map((key) => ({
          key,
          label: key,
          looks_for: [key],
          one_user: false,
          proposed: "",
          why: "",
          year: false,
          hosts: 1,
        })),
        place: null,
        hosts: [
          { object_type: "device", id: "d", name: "PC-1", found: "Steam 2" },
        ],
        total: 2,
        not_checked: 3,
        error: "",
      }
    }
    throw new Error(`not asked here: ${p}`)
  })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <ReadyMadeRules />
      </TooltipProvider>
    </QueryClientProvider>
  )
  // On, with the tag it really has; off, but changed by somebody.
  await waitFor(() =>
    expect(box("Turn on Remote").dataset.state).toBe("checked")
  )
  expect(screen.getAllByText("real-tag")).toHaveLength(2)
  expect(box("Turn on AI").dataset.state).toBe("unchecked")
  screen.getByText("Changed")
  screen.getByText("Which program?")
  expect(box("Games is not allowed").disabled).toBe(true)
  screen.getByText("Not known yet: the ports were not scanned")

  fireEvent.click(box("Turn on Games"))
  screen.getByText("Turn on 1 rule")
  fireEvent.click(box("Games is not allowed"))
  fireEvent.click(box("Turn on Remote"))
  screen.getByText("Turn on 1, turn off 1")
  screen.getByText("The tag real-tag goes from 6 hosts. The rule stays.")

  fireEvent.click(screen.getByText("Games"))
  await screen.findByText("Steam 2")
  screen.getByText("Show all 2")
  fireEvent.click(screen.getByText("gog"))
  await waitFor(() => screen.getByText("Turn on 1, turn off 1"))
  fireEvent.click(screen.getByText("Turn on 1, turn off 1"))
  await waitFor(() => {
    const sent = apiMock.mock.calls.find(
      ([p, i]) => p === "/api/tag-rules/ready-made/" && i?.method === "POST"
    )
    expect(JSON.parse(String(sent?.[1]?.body))).toEqual({
      items: [
        {
          key: "Games",
          enabled: true,
          not_allowed: "warning",
          options: {
            programs: ["steam"],
            versions: {},
            roles: [],
            names: [],
            days: null,
          },
        },
        { key: "Remote", enabled: false, not_allowed: null },
      ],
    })
  })
})
