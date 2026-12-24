// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { Tag } from "@/lib/api"
import { TagList } from "@/components/cells/tag-list"
import { TagMultiSelect } from "@/components/cells/tag-multi-select"
import { TooltipProvider } from "@/components/ui/tooltip"
import { automaticText } from "./tag-badge"

vi.mock("@tanstack/react-router", () => ({
  Link: ({
    to,
    params: _params,
    search: _search,
    ...rest
  }: { to: string } & Record<string, unknown>) => <a href={to} {...rest} />,
}))
afterEach(cleanup)

const mine: Tag = {
  id: 1,
  name: "Backup",
  slug: "backup",
  color: "#1e3a8a",
  text_color: "#fff",
  automatic: null,
}
const auto: Tag = {
  ...mine,
  id: 2,
  name: "SCADA",
  slug: "scada",
  automatic: {
    since: new Date(Date.now() - 2 * 3600_000).toISOString(),
    rules: [{ id: "r", name: "IGSS", kind: "tag_rule" }],
  },
}

it("marks a tag a rule sets, in a list and as a link", () => {
  for (const listTo of [undefined, "/devices"]) {
    render(
      <TooltipProvider>
        <TagList tags={[mine, auto]} listTo={listTo} />
      </TooltipProvider>
    )
    const marked = document.querySelectorAll("[data-automatic]")
    expect([...marked].map((m) => m.textContent)).toEqual([
      expect.stringMatching(/^SCADA/),
    ])
    // Read out with the name, for who can't see the mark.
    expect(screen.getByText(/Added by rule IGSS, 2h ago/)).toBeTruthy()
    cleanup()
  }
})

it("names every rule that wants the tag", () => {
  const two = {
    ...auto.automatic!,
    rules: [
      ...auto.automatic!.rules,
      { id: "s", name: "Old", kind: "compliance_rule" as const },
    ],
  }
  expect(automaticText(two)).toMatch(/^Added by rules IGSS, Old, /)
})

it("can't take a rule's tag off in a form", () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <TagMultiSelect
          options={[mine, auto]}
          value={[1, 2]}
          onChange={() => undefined}
          current={[mine, auto]}
        />
      </TooltipProvider>
    </QueryClientProvider>
  )
  expect(screen.getByLabelText("Remove Backup")).toBeTruthy()
  expect(screen.queryByLabelText("Remove SCADA")).toBeNull()
  expect(screen.getByText("IGSS").getAttribute("href")).toBe("/tag-rules/$id")
})
