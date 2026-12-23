// @vitest-environment jsdom
import type { ReactNode } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { ChangeSetActivity } from "@/lib/api"
import { ChangeSetActivityList } from "@/components/change-sets/activity"

const { api } = vi.hoisted(() => ({ api: vi.fn() }))
vi.mock("@/lib/api", () => ({ api }))
vi.mock("@/components/cells/time-ago", () => ({ TimeCell: () => null }))
vi.mock("@/lib/people-pages", () => ({ usePeoplePages: () => false }))
vi.mock("@tanstack/react-router", () => ({
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))
afterEach(cleanup)

const line = (over: Partial<ChangeSetActivity>): ChangeSetActivity => ({
  id: "1",
  kind: "comment",
  label: "Comment",
  at: "2026-12-22T10:00:00Z",
  by: null,
  text: "",
  comment: "",
  changes: [],
  told: [],
  failed: false,
  round: null,
  about: null,
  note: null,
  ...over,
})
const LINES = [
  line({
    id: "c1",
    comment: "Will it ring?",
    about: { id: "x", name: "Core 1" },
    note: { id: "c1", can_edit: true, edited_at: "2026-12-22T10:01:00Z" },
    told: [
      {
        person: null,
        name: "Ria",
        address: "",
        bell: true,
        mail: "sent",
        mail_label: "Email sent",
      },
    ],
  }),
  line({ id: "t", kind: "told", label: "Told", text: "2 people told." }),
  line({ id: "s", kind: "submitted", label: "Submitted" }),
  line({
    id: "m",
    kind: "reviewed",
    label: "Reviewed",
    text: "It can go live",
  }),
  line({ id: "0", kind: "made", label: "Made" }),
]

beforeEach(() => {
  api.mockReset()
  api.mockImplementation((url: string) =>
    Promise.resolve({
      results: url.includes("/mentions/")
        ? [{ id: 7, username: "ria", display_name: "Ria Holm" }]
        : LINES,
    })
  )
})

const show = (onAll?: () => void) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChangeSetActivityList id="s1" onAll={onAll} />
    </QueryClientProvider>
  )

it("shows a comment with what it is about, that it was edited, and who heard", async () => {
  show()
  fireEvent.click(await screen.findByText("Will it ring?"))
  expect(screen.getByText("Core 1")).toBeTruthy()
  expect(screen.getByText("(edited)")).toBeTruthy()
  expect(screen.getByText("Bell · Email sent")).toBeTruthy()
  expect(screen.getByText("2 people told.")).toBeTruthy()
})

it("keeps to the last three lines on the overview, without who was told", async () => {
  const all = vi.fn()
  show(all)
  await screen.findByText("Will it ring?")
  expect(screen.getByText("Submitted")).toBeTruthy()
  expect(screen.getByText("Reviewed")).toBeTruthy()
  expect(screen.queryByText("Told")).toBeNull()
  expect(screen.queryByText("Made")).toBeNull()
  fireEvent.click(screen.getByText("All activity"))
  expect(all).toHaveBeenCalled()
})

it("offers people while an @name is typed, and sends the comment", async () => {
  show()
  const box = screen.getByLabelText<HTMLTextAreaElement>("Comment")
  fireEvent.change(box, { target: { value: "Ask @ho" } })
  await screen.findByText("Ria Holm")
  fireEvent.keyDown(box, { key: "Enter" })
  expect(box.value).toBe("Ask @ria ")
  fireEvent.click(screen.getByRole("button", { name: "Comment" }))
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith("/api/change-sets/s1/comments/", {
      method: "POST",
      body: JSON.stringify({ text: "Ask @ria" }),
    })
  )
  await waitFor(() => expect(box.value).toBe(""))
})
