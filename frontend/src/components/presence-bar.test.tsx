// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest"
import { cleanup, render, screen } from "@testing-library/react"

import type { PresentUser } from "@/lib/api"
import { hiddenSays, PresenceBar } from "@/components/presence-bar"
import { alsoEditing } from "@/components/editing-notice"
import { TooltipProvider } from "@/components/ui/tooltip"

vi.mock("@/lib/datetime", () => ({
  useDateFormat: () => ({ formatTime: () => "14:32" }),
}))
afterEach(cleanup)

const person = (
  name: string,
  mode: "viewing" | "editing" = "viewing"
): PresentUser => ({ user_id: name, name, mode, since: 1, avatar: null })
const show = (present: PresentUser[], others = { count: 0, editing: 0 }) =>
  render(
    <TooltipProvider>
      <PresenceBar here={{ present, others }} />
    </TooltipProvider>
  )

it("says in words what the ring says in colour", () => {
  show([person("Anna", "editing"), person("Ben")])
  expect(
    screen.getAllByRole("img").map((e) => e.getAttribute("aria-label"))
  ).toEqual(["Anna is editing, since 14:32", "Ben is viewing, since 14:32"])
})

it("shows three people, then a number", () => {
  show(["A", "B", "C", "D", "E"].map((n) => person(n)))
  expect(screen.getAllByRole("img")).toHaveLength(4)
  expect(screen.getByText("+2")).toBeTruthy()
})

it("is empty when nobody else is there", () => {
  expect(show([]).container.textContent).toBe("")
})

it("counts the people it may not name", () => {
  show([], { count: 3, editing: 1 })
  expect(screen.getByRole("img").getAttribute("aria-label")).toBe(
    "3 other users, 1 editing"
  )
  expect(hiddenSays({ count: 1, editing: 1 })).toBe("Another user is editing")
  expect(hiddenSays({ count: 2, editing: 0 })).toBe("2 other users are viewing")
})

it("words the line at the form", () => {
  const editing = (n: string) => person(n, "editing")
  const line = (present: PresentUser[], hidden = 0) =>
    alsoEditing({ present, others: { count: hidden, editing: hidden } })
  expect(line([person("Ben")])).toBeNull()
  expect(line([editing("Anna")])).toBe("Anna is also editing")
  expect(line([editing("Anna"), editing("Ben")])).toBe(
    "Anna and Ben are also editing"
  )
  expect(line([], 1)).toBe("Another user is also editing")
  expect(line([], 2)).toBe("2 other users are also editing")
  expect(line([editing("Anna")], 1)).toBe(
    "Anna and another user are also editing"
  )
})
