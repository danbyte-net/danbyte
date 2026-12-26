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

import { ApiError } from "@/lib/api"

import { copyName } from "./copy-rule"
import { RulesBulkBar } from "./rules-bulk-bar"
import type { RuleRow } from "./rules"

let may: string[] = []
let refuse = ""
const sent: { what: string; body?: Record<string, unknown> }[] = []
const went = vi.fn()
const cleared = vi.fn()
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => went,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    canDo: (slug: string, verb: string) => may.includes(`${slug}.${verb}`),
  }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (path: string, init: { method: string; body?: string }) => {
    sent.push({
      what: `${init.method} ${path}`,
      body: init.body ? JSON.parse(init.body) : undefined,
    })
    return refuse && path.includes(refuse)
      ? Promise.reject(new ApiError(403, { detail: "Not this one." }))
      : Promise.resolve({ id: "new" })
  },
}))

const ALL = [
  "tag.change",
  "compliancerule.change",
  "compliancerule.add",
  "compliancerule.delete",
]
const tag = {
  id: "t1",
  name: "Old Windows",
  line: { text: "" },
  tag: {
    id: "t1",
    name: "Old Windows",
    enabled: true,
    object_types: ["device"],
    condition: { kind: "group", op: "and", terms: [] },
    steps: [{ id: "s", version: null, tags: [{ id: 7, name: "OLD-OS" }] }],
    keep: false,
    take_over: false,
    hosts: 3,
    not_allowed: { severity: "critical" },
  },
  check: { id: "c0", name: "Old Windows not allowed", enabled: true },
} as unknown as RuleRow
const check = {
  id: "c1",
  name: "Has a serial",
  line: { text: "" },
  check: {
    id: "c1",
    name: "Has a serial",
    enabled: true,
    check_type: "expression",
    severity: "info",
    fail_tags: [{ id: 8 }],
    pass_tags: [],
    fail_tagged: 2,
  },
} as unknown as RuleRow

const show = (selected: RuleRow[]) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RulesBulkBar
        selected={selected}
        rows={[tag, check]}
        onCleared={cleared}
      />
    </QueryClientProvider>
  )
const press = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name }))

beforeEach(() => {
  may = ALL
  refuse = ""
  sent.length = 0
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

it("finds a name no rule has", () => {
  expect(copyName("A", new Set(["a"]))).toBe("A (copy)")
  expect(copyName("A", new Set(["a (copy)"]))).toBe("A (copy 2)")
  expect(copyName("A (copy 2)", new Set(["a (copy)"]))).toBe("A (copy 2)")
  expect(copyName("x".repeat(120), new Set())).toHaveLength(120)
})

it("copies one rule, turned off, and opens the copy", async () => {
  show([tag])
  press("Duplicate")
  await waitFor(() => expect(went).toHaveBeenCalled())
  expect(sent).toEqual([
    {
      what: "POST /api/tag-rules/",
      body: expect.objectContaining({
        name: "Old Windows (copy)",
        enabled: false,
        steps: [{ version: null, tag_ids: [7] }],
        not_allowed_severity: "critical",
      }),
    },
  ])
  expect(went.mock.calls[0][0]).toEqual({
    to: "/tag-rules/$id/edit",
    params: { id: "new" },
  })
})

it("copies several and stays on the list", async () => {
  show([tag, check])
  press("Duplicate")
  await waitFor(() => expect(cleared).toHaveBeenCalled())
  expect(sent.map((s) => s.what)).toEqual([
    "POST /api/tag-rules/",
    "POST /api/compliance-rules/",
  ])
  expect(sent[1].body).toMatchObject({
    name: "Has a serial (copy)",
    enabled: false,
    fail_tag_ids: [8],
  })
  expect(sent[1].body).not.toHaveProperty("id")
  expect(went).not.toHaveBeenCalled()
})

it("asks first, then deletes the rest when one is refused", async () => {
  refuse = "t1"
  show([tag, check])
  press("Delete")
  expect(sent).toEqual([])
  expect(screen.getByText("Delete 2 rules?")).toBeTruthy()
  expect(screen.getByText(/removed from 3 hosts. Its check goes/)).toBeTruthy()
  press("Delete")
  await waitFor(() => expect(cleared).toHaveBeenCalled())
  expect(sent.map((s) => s.what)).toEqual([
    "DELETE /api/tag-rules/t1/?with_not_allowed=true",
    "DELETE /api/compliance-rules/c1/",
  ])
})

it("offers only what the person may do", () => {
  may = ["compliancerule.delete"]
  show([check])
  expect(screen.queryByText("Duplicate")).toBeNull()
  expect(screen.getByText("Delete")).toBeTruthy()
  cleanup()
  may = []
  show([check])
  expect(screen.queryByText("Delete")).toBeNull()
})

it("turns on what is off, and asks before it turns off the rest", async () => {
  const still = {
    ...check,
    id: "c2",
    check: { ...check.check!, id: "c2", enabled: false },
  }
  show([tag, check, still])
  press("Turn on")
  await waitFor(() => expect(cleared).toHaveBeenCalled())
  expect(sent).toEqual([
    { what: "PATCH /api/compliance-rules/c2/", body: { enabled: true } },
  ])
  sent.length = 0
  press("Turn off")
  expect(sent).toEqual([])
  expect(screen.getByText("Turn off 2 rules?")).toBeTruthy()
  press("Turn off")
  await waitFor(() => expect(sent).toHaveLength(2))
  expect(sent).toEqual([
    {
      what: "PATCH /api/tag-rules/t1/",
      body: { enabled: false, with_not_allowed: true },
    },
    { what: "PATCH /api/compliance-rules/c1/", body: { enabled: false } },
  ])
})
