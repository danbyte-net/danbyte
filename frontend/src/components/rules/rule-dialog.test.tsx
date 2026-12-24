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
import type { Tag } from "@/lib/api"

import { RuleDialog } from "./rule-dialog"
import type { RuleTarget } from "./rule-dialog"

let may: string[] = []
let refuse: string | null = null
const sent: string[] = []
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    canDo: (slug: string, verb: string) => may.includes(`${slug}.${verb}`),
  }),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (path: string, init: { method: string; body?: string }) => {
    sent.push([init.method, path, init.body].filter(Boolean).join(" "))
    return refuse
      ? Promise.reject(new ApiError(403, { detail: refuse }))
      : Promise.resolve({})
  },
}))
vi.mock("@/components/cells/tag-badge", () => ({
  TagBadge: ({ tag }: { tag: Tag }) => <span>{tag.name}</span>,
}))

const both: RuleTarget = {
  name: "TeamViewer",
  tag: {
    id: "t",
    hosts: 13,
    keep: false,
    enabled: true,
    steps: [
      { id: "s", version: null, tags: [{ id: 1, name: "remote" } as never] },
    ],
  },
  check: { id: "c", name: "TeamViewer not allowed", enabled: true },
}
const ALL = ["tag.change", "compliancerule.change", "compliancerule.delete"]

function show(what: "delete" | "off", target: RuleTarget = both) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RuleDialog what={what} target={target} onOpenChange={() => {}} />
    </QueryClientProvider>
  )
  return screen.getByRole("button", {
    name: what === "delete" ? "Delete" : "Turn off",
  })
}
const press = async (b: HTMLElement) => {
  fireEvent.click(b)
  await waitFor(() => expect(sent).toHaveLength(1))
  return sent[0]
}

beforeEach(() => {
  may = ALL
  refuse = null
  sent.length = 0
})
afterEach(cleanup)

it("deletes the tag rule and its check together", async () => {
  const go = show("delete")
  expect(screen.getByText("Removed from 13 hosts.")).toBeTruthy()
  expect(await press(go)).toBe("DELETE /api/tag-rules/t/?with_not_allowed=true")
})

it("keeps the one that is not ticked", async () => {
  const go = show("delete")
  const [tag, check] = screen.getAllByRole("checkbox")
  fireEvent.click(check)
  fireEvent.click(tag)
  expect((go as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(check)
  expect(screen.getByText("Stays on 13 hosts.")).toBeTruthy()
  expect(await press(go)).toBe("DELETE /api/compliance-rules/c/")
})

it("says what stays for somebody with the right to one of them", async () => {
  may = ["tag.change"]
  const go = show("off")
  expect(
    screen.getByText(
      "Stays on. You don't have the right to change compliance rules."
    )
  ).toBeTruthy()
  expect(await press(go)).toBe(
    'PATCH /api/tag-rules/t/ {"enabled":false,"with_not_allowed":false}'
  )
})

it("asks only about the half that is on", async () => {
  const go = show("off", { ...both, tag: { ...both.tag!, enabled: false } })
  expect(screen.queryAllByRole("checkbox")).toHaveLength(0)
  expect(await press(go)).toBe(
    'PATCH /api/compliance-rules/c/ {"enabled":false}'
  )
})

it("shows what the server says", async () => {
  refuse = "This rule also tags hosts you can't change."
  await press(show("delete"))
  expect((await screen.findByRole("alert")).textContent).toBe(refuse)
})
