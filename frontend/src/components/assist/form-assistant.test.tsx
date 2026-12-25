// @vitest-environment jsdom
import { useState } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { changedBy } from "@/lib/use-form-fill"
import { TooltipProvider } from "@/components/ui/tooltip"
import { FormAssistant } from "./form-assistant"

let forms: string[] = []
let refuses = false
const made = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (path: string, init?: RequestInit) => {
    if (init?.method !== "POST")
      return Promise.resolve({ enabled: true, forms })
    made(path, JSON.parse(init.body as string))
    return refuses
      ? Promise.reject(new Error("no"))
      : Promise.resolve({ id: 9, name: "Old-os" })
  },
}))
vi.mock("@/components/edit-page-shell", () => ({
  TitleAside: ({ children }: { children: React.ReactNode }) => children,
}))
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)

class Socket {
  static OPEN = 1
  static all: Socket[] = []
  readyState = 1
  sent: Record<string, unknown>[] = []
  onmessage?: (e: { data: string }) => void
  onclose?: () => void
  constructor() {
    Socket.all.push(this)
  }
  addEventListener() {}
  send(text: string) {
    this.sent.push(JSON.parse(text) as Record<string, unknown>)
  }
  close() {}
  say(frame: Record<string, unknown>) {
    act(() => this.onmessage?.({ data: JSON.stringify(frame) }))
  }
}
const ws = () => Socket.all.at(-1)!

beforeEach(() => {
  forms = ["compliance-rule"]
  refuses = false
  made.mockClear()
  Socket.all = []
  vi.stubGlobal("WebSocket", Socket)
})
afterEach(cleanup)

const submitted = vi.fn()
function Page({ allowed = true }: { allowed?: boolean }) {
  const [name, setName] = useState("Old")
  const [tags, setTags] = useState("none")
  const [marked, setMarked] = useState<string[]>([])
  return (
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <form onSubmit={submitted}>
          <FormAssistant
            form="compliance-rule"
            allowed={allowed}
            placeholder="Say it"
            values={{ name, severity: "warning" }}
            labels={{ name: "Name", severity: "Severity", steps: "Tag" }}
            fill={(d) => {
              const was = name
              if ("name" in d) setName(String(d.name))
              return () => {
                setName(was)
                setTags("none")
              }
            }}
            addTag={(places, id) => {
              setTags(`${places.map((p) => p.step).join("+")}: ${id}`)
              return () => setTags("none")
            }}
            onMark={setMarked}
          />
          <input
            aria-label="Name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <output>{marked.join()}</output>
          <p data-testid="tags">{tags}</p>
        </form>
      </TooltipProvider>
    </QueryClientProvider>
  )
}
const field = () => screen.queryByLabelText<HTMLInputElement>(/What the rule/)
const name = () => screen.getByLabelText<HTMLInputElement>("Name").value

async function open() {
  render(<Page />)
  fireEvent.click(await screen.findByLabelText("Ask the assistant"))
  await waitFor(() => expect(document.activeElement).toBe(field()))
}
function ask(text: string) {
  fireEvent.change(field()!, { target: { value: text } })
  fireEvent.keyDown(field()!, { key: "Enter" })
}

it("isn't there where it is off, or for who can't save", async () => {
  forms = []
  render(<Page />)
  await act(() => Promise.resolve())
  expect(screen.queryByTestId("form-assistant")).toBeNull()
  cleanup()
  forms = ["compliance-rule"]
  render(<Page allowed={false} />)
  await act(() => Promise.resolve())
  expect(screen.queryByTestId("form-assistant")).toBeNull()
})

it("is an icon until it is pressed, and closes when left empty", async () => {
  render(<Page />)
  await screen.findByLabelText("Ask the assistant")
  expect(field()).toBeNull()
  expect(Socket.all).toHaveLength(0)
  cleanup()
  await open()
  fireEvent.blur(field()!, { relatedTarget: screen.getByLabelText("Name") })
  expect(field()).toBeNull()
  fireEvent.click(screen.getByLabelText("Ask the assistant"))
  fireEvent.change(field()!, { target: { value: "half" } })
  fireEvent.blur(field()!, { relatedTarget: screen.getByLabelText("Name") })
  expect(field()).not.toBeNull()
  // Escape closes it; what was typed is kept.
  fireEvent.keyDown(field()!, { key: "Escape" })
  expect(field()).toBeNull()
  fireEvent.click(screen.getByLabelText("Ask the assistant"))
  expect(field()!.value).toBe("half")
})

it("writes what changed in the form, marks it and takes it back", async () => {
  await open()
  ask("call it New")
  expect(submitted).not.toHaveBeenCalled()
  expect(ws().sent[0]).toMatchObject({
    t: "fill",
    n: 1,
    form: "compliance-rule",
    text: "call it New",
    values: { name: "Old", severity: "warning" },
    said: [],
  })
  ws().say({ t: "step", n: 1, m: "Counting devices" })
  expect(screen.getByText("Counting devices…")).toBeTruthy()
  ws().say({
    t: "filled",
    n: 1,
    text: "It is called New.",
    choices: [],
    body: { name: "New", severity: "warning" },
    refs: {},
  })
  expect(name()).toBe("New")
  expect(document.querySelector("output")!.textContent).toBe("name")
  expect(screen.getByRole("button", { name: "name" })).toBeTruthy()
  // Closing it undoes nothing.
  fireEvent.keyDown(field()!, { key: "Escape" })
  expect(name()).toBe("New")
  fireEvent.click(screen.getByLabelText("Ask the assistant"))
  fireEvent.click(screen.getByText("Undo"))
  expect(name()).toBe("Old")
  expect(screen.queryByText("Undo")).toBeNull()
  // It goes on with what was said.
  ask("and critical")
  expect(ws().sent[1].said).toEqual([
    { asked: "call it New", answer: "It is called New." },
  ])
})

it("keeps what was typed while it worked", async () => {
  await open()
  ask("make it critical")
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Mine" } })
  ws().say({
    t: "filled",
    n: 1,
    text: "ok",
    choices: [],
    body: { name: "Old", severity: "critical" },
    refs: {},
  })
  expect(name()).toBe("Mine")
  expect(screen.getByRole("button", { name: "severity" })).toBeTruthy()
})

it("stops, and leaves the form as it was", async () => {
  await open()
  ask("call it New")
  fireEvent.click(screen.getByText("Stop"))
  expect(ws().sent.at(-1)).toEqual({ t: "stop" })
  ws().say({
    t: "filled",
    n: 1,
    text: "late",
    choices: [],
    body: { name: "New" },
    refs: {},
  })
  expect(name()).toBe("Old")
  expect(screen.queryByText("late")).toBeNull()
  // The question is still there to change.
  expect(field()!.value).toBe("call it New")
})

it("says what went wrong and tries again, and offers answers", async () => {
  await open()
  ask("x")
  ws().say({ t: "failed", n: 1, m: "The model can't be reached." })
  expect(screen.getByText("The model can't be reached.")).toBeTruthy()
  expect(name()).toBe("Old")
  fireEvent.click(screen.getByText("Try again"))
  expect(ws().sent.at(-1)).toMatchObject({ n: 2, text: "x" })
  ws().say({
    t: "filled",
    n: 2,
    text: "Which one?",
    choices: ["Lab"],
    body: null,
    refs: {},
  })
  expect(screen.queryByText(/Changed/)).toBeNull()
  fireEvent.click(screen.getByText("Lab"))
  expect(ws().sent.at(-1)).toMatchObject({ n: 3, text: "Lab" })
  act(() => ws().onclose?.())
  expect(screen.getByText("The connection was lost.")).toBeTruthy()
})

const missing = (tag: string, step: number) => ({
  name: tag,
  step,
  field: "tag_ids",
})
const answer = (more: object) =>
  ws().say({
    t: "filled",
    n: 1,
    text: "Finds old machines.",
    choices: [],
    body: { name: "Old", severity: "warning" },
    refs: {},
    ...more,
  })
const tags = () => screen.getByTestId("tags").textContent

it("makes a tag that isn't there with one press, and takes it out again", async () => {
  await open()
  ask("tag old machines with Old-os")
  answer({
    body: { name: "Old machines", severity: "warning" },
    new_tags: [missing("Old-os", 0), missing("Old-os", 1)],
    may_add_tags: true,
  })
  expect(name()).toBe("Old machines")
  expect(made).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole("button", { name: 'Create tag "Old-os"' }))
  await waitFor(() => expect(tags()).toBe("0+1: 9"))
  expect(made.mock.calls).toEqual([["/api/tags/", { name: "Old-os" }]])
  expect(submitted).not.toHaveBeenCalled()
  expect(screen.queryByText(/Create tag/)).toBeNull()
  expect(screen.getByRole("button", { name: "tag" })).toBeTruthy()
  fireEvent.click(screen.getByText("Undo"))
  expect([tags(), name()]).toEqual(["none", "Old"])
  // The next question says that it was missing.
  ask("and virtual machines")
  expect(ws().sent[1].said).toEqual([
    {
      asked: "tag old machines with Old-os",
      answer: 'Finds old machines. The tag "Old-os" wasn\'t there yet.',
    },
  ])
})

it("undoes the tag alone when nothing else changed", async () => {
  await open()
  ask("x")
  answer({ new_tags: [missing("Old-os", 0)], may_add_tags: true })
  expect(screen.queryByText("Undo")).toBeNull()
  fireEvent.click(screen.getByText(/Create tag/))
  fireEvent.click(await screen.findByText("Undo"))
  expect(tags()).toBe("none")
})

it("keeps the button when the tag could not be made", async () => {
  refuses = true
  await open()
  ask("x")
  answer({ new_tags: [missing("Old-os", 0)], may_add_tags: true })
  fireEvent.click(screen.getByText(/Create tag/))
  await waitFor(() => expect(made).toHaveBeenCalled())
  await act(() => Promise.resolve())
  expect(tags()).toBe("none")
  expect(screen.getByText(/Create tag/)).toBeTruthy()
})

it("has a sentence and no button without the right to add tags", async () => {
  await open()
  ask("x")
  answer({ new_tags: [missing("Old-os", 0)], may_add_tags: false })
  expect(
    screen.getByText(`The tag "Old-os" doesn't exist, and you can't add tags.`)
  ).toBeTruthy()
  expect(screen.queryByText(/Create tag/)).toBeNull()
})

it("tells a change from the same thing written another way", () => {
  expect(
    changedBy(
      { tags: ["7"], scope: null, n: 2, name: "b", m: { a: 1, b: [] } },
      { tags: [7], n: "2", name: "a", m: { b: null, a: "1" } }
    )
  ).toEqual({ name: "b" })
  // A step without a version is one with none.
  expect(
    changedBy(
      { steps: [{ tag_ids: [] }] },
      { steps: [{ version: null, tag_ids: [] }] }
    )
  ).toEqual({})
})

it("makes all the missing tags with one press, and undoes them all", async () => {
  await open()
  ask("x")
  answer({
    new_tags: [missing("Old-os", 0), missing("Extended", 1)],
    may_add_tags: true,
  })
  fireEvent.click(screen.getByRole("button", { name: "Create all" }))
  await waitFor(() => expect(screen.queryByText(/Create/)).toBeNull())
  expect(made.mock.calls.map((c) => c[1])).toEqual([
    { name: "Old-os" },
    { name: "Extended" },
  ])
  fireEvent.click(screen.getByText("Undo"))
  expect(tags()).toBe("none")
})
