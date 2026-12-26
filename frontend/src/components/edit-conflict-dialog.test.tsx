// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"

import type { EditConflictBody, EditConflictField } from "@/lib/api"
import { setVersion } from "@/lib/api"
import {
  patchVersioned,
  pendingConflict,
  settleConflict,
} from "@/lib/edit-conflict"
import { EditConflictHost } from "@/components/edit-conflict-dialog"

afterEach(() => {
  settleConflict({ do: "cancel" })
  cleanup()
  vi.unstubAllGlobals()
})

const anna = { id: 2, name: "Anna Holm", you: false }
const f = (over: Partial<EditConflictField>): EditConflictField => ({
  field: "description",
  label: "Description",
  changed: "theirs",
  sent: true,
  automatic: false,
  changed_by: anna,
  ...over,
})

async function open(
  fields: EditConflictField[],
  over: Partial<EditConflictBody> = {}
) {
  const answers = [
    {
      status: 412,
      body: {
        code: "edit_conflict",
        comparable: true,
        version: '"2"',
        changed_by: anna,
        changed_at: new Date(Date.now() - 125_000).toISOString(),
        current: { id: "d1" },
        fields,
        ...over,
      },
    },
    { status: 200, body: { id: "d1" } },
  ]
  const fetch = vi.fn(async (_url: string, _init: RequestInit) => {
    const a = answers.shift()!
    return new Response(JSON.stringify(a.body), { status: a.status })
  })
  vi.stubGlobal("fetch", fetch)
  const base = { id: "d1" }
  setVersion(base, '"1"')
  render(<EditConflictHost />)
  const done = patchVersioned(
    "/x/",
    Object.fromEntries(fields.map((x) => [x.field, "mine"])),
    base
  )
  done.catch(() => {})
  await vi.waitFor(() => expect(pendingConflict()).not.toBeNull())
  return { done, fetch }
}

it("says who changed what, and keeps both", async () => {
  const { done, fetch } = await open([
    f({}),
    f({ field: "serial", label: "Serial", changed: "yours" }),
  ])
  expect(await screen.findByText("Anna Holm saved changes too")).toBeTruthy()
  expect(screen.getByRole("dialog").textContent).toContain(
    "Anna Holm changed Description 2 minutes ago. Your change is to Serial."
  )
  fireEvent.click(screen.getByRole("button", { name: "Keep both" }))
  await done
  expect(JSON.parse(fetch.mock.calls[1][1].body as string)).toEqual({
    serial: "mine",
  })
})

it("lets the same field be chosen", async () => {
  const { done, fetch } = await open([
    f({
      label: "Serial",
      field: "serial",
      changed: "both",
      yours: "B",
      theirs: "A",
    }),
    f({
      label: "Rack",
      field: "rack_id",
      changed: "both",
      yours: "",
      theirs: "R2",
    }),
  ])
  expect(
    await screen.findByText("Anna Holm changed the same fields")
  ).toBeTruthy()
  expect(screen.queryByRole("button", { name: "Keep both" })).toBeNull()
  // Nothing on their side stays empty: an empty value says so.
  expect(screen.getByText("Empty")).toBeTruthy()
  fireEvent.click(screen.getByLabelText("R2"))
  fireEvent.click(screen.getByRole("button", { name: "Save" }))
  await done
  expect(JSON.parse(fetch.mock.calls[1][1].body as string)).toEqual({
    serial: "mine",
  })
})

it("names nobody it was not told", async () => {
  await open(
    [
      f({ changed_by: { hidden: true } }),
      f({ field: "serial", label: "Serial", changed: "yours" }),
    ],
    { changed_by: { hidden: true } }
  )
  expect(await screen.findByText("Another user saved changes too")).toBeTruthy()
})

it("names everyone whose change it meets", async () => {
  await open([
    f({}),
    f({ field: "tag_ids", label: "Tags", changed_by: { hidden: true } }),
    f({ field: "serial", label: "Serial", changed: "yours" }),
  ])
  expect(
    await screen.findByText("Anna Holm and another user saved changes too")
  ).toBeTruthy()
})
