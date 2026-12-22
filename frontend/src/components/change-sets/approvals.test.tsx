// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { ChangeSetAsk } from "@/lib/api"
import { ApprovalsTable } from "@/components/change-sets/approvals"

vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me: {} }) }))
vi.mock("@tanstack/react-router", () => ({ Link: () => null }))
vi.mock("@/components/cells/time-ago", () => ({ TimeCell: () => null }))
afterEach(cleanup)

const ask = (over: Partial<ChangeSetAsk>): ChangeSetAsk => ({
  kind: "technical",
  label: "Technical",
  people: 1,
  group: "",
  why: ["Always"],
  given: [],
  stuck: null,
  ...over,
})

describe("the approvals a set needs", () => {
  it("is one line for one rule, needed until it is submitted", () => {
    const { rerender } = render(
      <ApprovalsTable asks={[ask({})]} state="open" />
    )
    expect(screen.getAllByRole("row")).toHaveLength(2)
    expect(screen.getByText("Needed")).toBeTruthy()
    rerender(<ApprovalsTable asks={[ask({})]} state="submitted" />)
    expect(screen.getByText("Waiting")).toBeTruthy()
  })

  it("counts people and says when nobody is left", () => {
    const given = [
      { by: "bob", by_id: 2, at: "2026-12-22T10:00:00Z", comment: "Fine" },
    ]
    render(
      <ApprovalsTable
        asks={[
          ask({
            people: 2,
            given,
            stuck: {
              text: "Nobody in Network can approve it.",
              kind: "technical",
              group: { id: 1, name: "Network" },
              fixes: [],
              ask: "Mette Holm can change that.",
            },
          }),
        ]}
        state="submitted"
      />
    )
    expect(screen.getByText("1 of 2")).toBeTruthy()
    expect(screen.getByText("Nobody in Network can approve it.")).toBeTruthy()
    expect(screen.getByText("Mette Holm can change that.")).toBeTruthy()
  })
})
