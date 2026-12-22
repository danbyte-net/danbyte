// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { PlanningTask } from "@/lib/api"
import { ContactName } from "@/components/cells/contact-name"
import { AssigneeFilterStrip } from "@/components/planning/assignee-filter"
import { TooltipProvider } from "@/components/ui/tooltip"

vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me: { username: "ada" } }) }))

afterEach(cleanup)

it("names a hidden contact without a link", () => {
  render(
    <ContactName
      contact={{
        id: null as unknown as string,
        name: "Another user",
        hidden: true,
      }}
    />
  )
  expect(screen.getByText("Another user")).toBeTruthy()
  expect(screen.queryByRole("link")).toBeNull()
})

it("offers no filter by hidden assignees", () => {
  const person = (id: number | null, username: string) => ({
    id,
    username,
    email: "",
  })
  const tasks = [
    { assignees: [1], assignee_detail: [person(1, "abel")] },
    { assignees: [], assignee_detail: [person(null, "Another user")] },
  ] as unknown as PlanningTask[]
  render(
    <TooltipProvider>
      <AssigneeFilterStrip tasks={tasks} value={null} onChange={() => {}} />
    </TooltipProvider>
  )
  expect(screen.getAllByRole("button")).toHaveLength(1)
})
