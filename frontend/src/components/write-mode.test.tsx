// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import { ChatCard } from "@/components/chat/chat-card"
import {
  WriteModeChoice,
  allows,
  lowestMode,
  proposerText,
} from "@/components/write-mode"

vi.mock("@tanstack/react-router", () => ({
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
}))

afterEach(cleanup)

it("offers three modes with a line each, and not more than the tenant allows", () => {
  const onChange = vi.fn()
  render(
    <WriteModeChoice
      label="What it may do"
      value="read"
      onChange={onChange}
      most="propose"
    />
  )
  expect(screen.getAllByRole("radio")).toHaveLength(3)
  expect(
    screen.getByRole<HTMLButtonElement>("radio", { name: /Write live/ })
      .disabled
  ).toBe(true)
  screen.getByText("Not allowed in this tenant.")
  fireEvent.click(screen.getByRole("radio", { name: /Propose only/ }))
  expect(onChange).toHaveBeenCalledWith("propose")
})

it("compares modes", () => {
  expect(allows("propose", "full")).toBe(false)
  expect(allows("propose", "read")).toBe(true)
  expect(lowestMode("full", "propose")).toBe("propose")
})

it("says who proposed", () => {
  expect(proposerText({ kind: "token", name: "sync" })).toBe(
    "the API token sync"
  )
  expect(proposerText({ kind: "assistant", name: "Assistant" })).toBe(
    "the assistant"
  )
})

it("shows a proposal as one, with its change set", () => {
  render(
    <ChatCard
      card={{
        type: "site",
        id: "1",
        title: "Utrecht",
        facts: [],
        created: false,
        proposed: "create",
        change_set: { id: "2", name: "Office Utrecht" },
      }}
    />
  )
  screen.getByText("proposed")
  expect(screen.queryByText("created")).toBeNull()
  expect(screen.getByRole("link").textContent).toBe("Office Utrecht")
})
