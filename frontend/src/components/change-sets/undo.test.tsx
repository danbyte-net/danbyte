// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { ChangeSet, ChangeSetChange } from "@/lib/api"
import { KeepOrDelete, UndoButton, UndoWord } from "./undo"

const canDo = vi.fn((..._: string[]) => true)

vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me: {}, canDo }) }))
vi.mock("@tanstack/react-router", () => ({
  Link: ({ children }: { children: ReactNode }) => <a href="#x">{children}</a>,
  useNavigate: () => vi.fn(),
}))

const merged = (over: object = {}) =>
  ({
    id: "s1",
    name: "Office",
    state: "merged",
    undoes: null,
    undone_by: null,
    undo: { blocked: "", until: "2027-01-21T10:00:00Z" },
    ...over,
  }) as unknown as ChangeSet

const show = (ui: ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>
  )

const button = () => screen.queryByRole("button", { name: "Undo merge" })

describe("undoing a merge", () => {
  afterEach(cleanup)
  beforeEach(() => {
    canDo.mockReset().mockReturnValue(true)
  })

  it("is offered with its last day", () => {
    show(
      <>
        <UndoButton set={merged()} hidden={false} />
        <UndoWord set={merged()} changes={[]} />
      </>
    )
    expect(button()).not.toBeNull()
    screen.getByText(/^Can be undone until .*2027/)
  })

  it("gives the reason in place of the button", () => {
    const set = merged({ undo: { blocked: "Too long ago.", until: null } })
    show(
      <>
        <UndoButton set={set} hidden={false} />
        <UndoWord set={set} changes={[]} />
      </>
    )
    expect(button()).toBeNull()
    screen.getByText("Too long ago.")
  })

  it("is not offered once undone, without the right, or on half a set", () => {
    const by = { id: "u", name: "Undo Office", state: "merged", by: "anna" }
    show(<UndoButton set={merged({ undone_by: by })} hidden={false} />)
    show(<UndoButton set={merged()} hidden />)
    canDo.mockReturnValue(false)
    show(<UndoButton set={merged()} hidden={false} />)
    expect(button()).toBeNull()
  })

  it("says what can't be brought back", () => {
    const change = { id: "c", name: "sw1", lost: ["Stored password or key"] }
    show(
      <UndoWord
        set={merged({ state: "open", undoes: { id: "s0", name: "Retire" } })}
        changes={[change as unknown as ChangeSetChange]}
      />
    )
    screen.getByText("Can’t be brought back")
    screen.getByText("sw1: Stored password or key")
  })

  it("leaves the choice about a new object others use", () => {
    const settle = vi.fn()
    show(
      <KeepOrDelete
        conflicts={[
          {
            field: "object",
            label: "Used by",
            was: "",
            live: "device sw9",
            yours: "",
          },
        ]}
        settle={settle}
        pending={false}
      />
    )
    screen.getByText(/Used by device sw9/)
    fireEvent.click(screen.getByRole("button", { name: "Keep it" }))
    fireEvent.click(screen.getByRole("button", { name: "Delete it anyway" }))
    expect(settle.mock.calls).toEqual([
      ["object", "live"],
      ["object", "mine"],
    ])
  })
})
