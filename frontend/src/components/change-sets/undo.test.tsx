// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { ChangeSet, ChangeSetChange } from "@/lib/api"
import { KeepOrDelete, UndoButton, UndoWord, roundWords } from "./undo"

const canDo = vi.fn((..._: string[]) => true)

vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me: {}, canDo }) }))
vi.mock("@tanstack/react-router", () => ({
  Link: ({ children }: { children: ReactNode }) => <a href="#x">{children}</a>,
  useNavigate: () => vi.fn(),
}))

const UNDO = {
  redo: false,
  blocked: "",
  until: "2027-01-21T10:00:00Z",
  open: null,
}

const merged = (over: object = {}) =>
  ({
    id: "s1",
    name: "Office",
    state: "merged",
    origin: null,
    redo: false,
    undone_at: null,
    undo: UNDO,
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
    const set = merged({
      undo: { ...UNDO, blocked: "Too long ago.", until: null },
    })
    show(
      <>
        <UndoButton set={set} hidden={false} />
        <UndoWord set={set} changes={[]} />
      </>
    )
    expect(button()).toBeNull()
    screen.getByText("Too long ago.")
  })

  it("is the way forward once undone", () => {
    const set = merged({ state: "undone", undo: { ...UNDO, redo: true } })
    show(
      <>
        <UndoButton set={set} hidden={false} />
        <UndoWord set={set} changes={[]} />
      </>
    )
    expect(button()).toBeNull()
    screen.getByRole("button", { name: "Merge again" })
    screen.getByText(/^Can be merged again until .*2027/)
  })

  it("shows the one being prepared", () => {
    const open = { id: "u", name: "Undo Office", state_label: "Open" }
    show(<UndoWord set={merged({ undo: { ...UNDO, open } })} changes={[]} />)
    screen.getByText("Undo Office")
    screen.getByText("Open")
  })

  it("is not offered on an undo, without the right, or on half a set", () => {
    show(<UndoButton set={merged({ undo: null })} hidden={false} />)
    show(<UndoButton set={merged()} hidden />)
    canDo.mockReturnValue(false)
    show(<UndoButton set={merged()} hidden={false} />)
    expect(button()).toBeNull()
  })

  it("never stacks names", () => {
    const origin = { id: "s0", name: "wewe" }
    expect(roundWords(merged({ origin })).title).toBe("Undo wewe?")
    expect(roundWords(merged({ origin, redo: true })).title).toBe(
      "Merge wewe again?"
    )
  })

  it("says what can't be brought back", () => {
    const change = { id: "c", name: "sw1", lost: ["Stored password or key"] }
    show(
      <UndoWord
        set={merged({ state: "open", origin: { id: "s0", name: "Retire" } })}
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
        c={{
          status: "conflict",
          kept: null,
          errors: [],
          conflicts: [
            {
              field: "object",
              label: "Used by",
              was: "",
              live: "device sw9",
              yours: "",
            },
          ],
        }}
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

  it("says what a choice keeps, and takes it back", () => {
    const settle = vi.fn()
    const kept = { chosen: true, also: "rack R1 and site Utrecht" }
    show(
      <KeepOrDelete
        c={{ status: "kept", kept, errors: [], conflicts: [] }}
        settle={settle}
        pending={false}
      />
    )
    screen.getByText("Also keeps rack R1 and site Utrecht.")
    fireEvent.click(screen.getByRole("button", { name: "Don’t keep it" }))
    expect(settle).toHaveBeenCalledWith("object", "ask")
  })

  it("offers no choice on what is kept for another", () => {
    const kept = { chosen: false, for: "device sw1" }
    show(
      <KeepOrDelete
        c={{ status: "kept", kept, errors: [], conflicts: [] }}
        settle={vi.fn()}
        pending={false}
      />
    )
    screen.getByText("Kept for device sw1.")
    expect(screen.queryByRole("button")).toBeNull()
  })
})
