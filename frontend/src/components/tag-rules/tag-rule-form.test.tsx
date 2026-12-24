// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { TagRule } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { TagRuleForm } from "./tag-rule-form"

const apiMock = vi.hoisted(() =>
  vi.fn<(p: string, i?: RequestInit) => unknown>()
)
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: async (p: string, i?: RequestInit) => apiMock(p, i),
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ canDo: () => true }) }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children }: { children?: React.ReactNode }) => <a>{children}</a>,
  useRouterState: (o: {
    select: (s: { location: { search: object } }) => unknown
  }) => o.select({ location: { search: {} } }),
}))
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)
Element.prototype.scrollIntoView = () => undefined

const TAG = { id: 7, name: "SCADA", slug: "scada", color: "", text_color: "" }
const VERSION = {
  key: "version",
  label: "Version",
  kind: "version",
  ref: null,
  choices: [
    { value: "lte", label: "or older" },
    { value: "gt", label: "newer than" },
  ],
}
beforeEach(() => {
  apiMock.mockImplementation((p) => {
    if (p.startsWith("/api/compliance/fields/"))
      return {
        fields: [
          {
            key: "package",
            label: "Package or program",
            kind: "has",
            types: ["device", "virtualmachine"],
            ops: ["has", "has_none"],
            op_labels: { has: "is installed", has_none: "is not installed" },
            ref: null,
            choices: [],
            parts: [
              {
                key: "names",
                label: "Name",
                kind: "names",
                ref: null,
                choices: [],
              },
              VERSION,
            ],
          },
        ],
      }
    if (p === "/api/tag-rules/preview/")
      return {
        tag: 14,
        untag: 0,
        not_checked: 3,
        error: null,
        hosts: [],
        uses: { "7": [{ key: "sla", label: "an SLA", count: 1, door: false }] },
      }
    if (p.startsWith("/api/tags/"))
      return { count: 1, next: null, previous: null, results: [TAG] }
    if (p === "/api/tag-rules/") return { id: "new", name: "x" }
    return { results: [] }
  })
})
afterEach(cleanup)

const show = (rule?: TagRule) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <TagRuleForm
          rule={rule}
          onSaved={() => undefined}
          onCancel={() => undefined}
        />
      </TooltipProvider>
    </QueryClientProvider>
  )

const sent = (path: string) => {
  const call = [...apiMock.mock.calls]
    .reverse()
    .find(([p, i]) => p === path && i?.body)
  return JSON.parse(String(call?.[1]?.body)) as Record<string, unknown>
}

it("asks for a program and a tag, says what it would do, and names itself", async () => {
  show()
  fireEvent.change(
    await screen.findByLabelText("Name", {
      selector: "[placeholder*=TeamViewer]",
    }),
    {
      target: { value: "IGSS*" },
    }
  )
  fireEvent.click(screen.getByText("Add tags…"))
  fireEvent.click(await screen.findByText("SCADA"))
  expect(await screen.findByText("Would tag 14 hosts")).toBeTruthy()
  expect(screen.getByText("3 not checked")).toBeTruthy()
  expect(screen.getByText("Also used by an SLA.")).toBeTruthy()
  fireEvent.click(screen.getByText("Create rule"))
  await waitFor(() => expect(sent("/api/tag-rules/")).toBeTruthy())
  expect(sent("/api/tag-rules/")).toMatchObject({
    name: "IGSS*",
    object_types: ["device", "virtualmachine"],
    condition: {
      kind: "has",
      field: "package",
      negated: false,
      match: { names: ["IGSS*"] },
    },
    steps: [{ version: null, tag_ids: [7] }],
    keep: false,
    take_over: false,
  })
})

it("moves the version out of the condition when tags differ by version", async () => {
  show({
    id: "r",
    name: "IGSS",
    description: "",
    enabled: true,
    object_types: ["device"],
    condition: {
      kind: "has",
      field: "package",
      negated: false,
      match: { names: ["IGSS"], version: { cmp: "lte", value: "11" } },
    },
    refs: {},
    steps: [{ id: "s", version: null, tags: [TAG] }],
    keep: false,
    take_over: false,
    runs_as_name: "",
    not_allowed: null,
    hosts: 0,
    checked_at: null,
    error: "",
    created_at: "",
    updated_at: "",
  })
  fireEvent.click(await screen.findByText("Different tags by version"))
  await waitFor(() =>
    expect(screen.getAllByLabelText("Version number")).toHaveLength(2)
  )
  expect(
    (screen.getAllByLabelText("Version number")[0] as HTMLInputElement).value
  ).toBe("11")
  fireEvent.click(screen.getByText("One tag for all versions"))
  expect(screen.queryByText("One tag for all versions")).toBeNull()
})
