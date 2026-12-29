// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { useState } from "react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { withPartIds, wordsFor } from "@/lib/problem-parts"
import type { ChosenParts, PartOption, PartView } from "@/lib/problem-parts"
import type { ProblemDetail } from "@/lib/problems"
import { MentionTextarea } from "@/components/mention-textarea"
import { NoteText } from "./part-link"
import { FaultField, SuspectedCard } from "./suspected"

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as unknown as Record<string, unknown>).ResizeObserver ??=
  ResizeObserverStub
if (!("scrollIntoView" in Element.prototype))
  (Element.prototype as unknown as Record<string, unknown>).scrollIntoView =
    () => {}

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  useMe: () => ({
    me: { username: "alice", perms: [], permissions: {}, datetime: null },
    canDo: () => true,
    humanIds: false,
  }),
}))

const option = (id: string, name: string, over = {}): PartOption => ({
  object_type: "interface",
  id,
  label: "Interface",
  name,
  version: "",
  where: "",
  note: "",
  fact: null,
  ...over,
})
const view = (id: string, name: string, over = {}): PartView => ({
  id,
  object_type: "interface",
  object_id: `o-${id}`,
  label: "Interface",
  name,
  version: "",
  where: "",
  url: `/interfaces/o-${id}`,
  deleted: false,
  status: null,
  connected: "",
  now: "",
  ...over,
})
const ALL = [
  option("i1", "Eth1/1", {
    fact: { kind: "alert", at: "2026-12-27T08:00:00Z" },
  }),
  option("i2", "Eth1/10"),
  option("v1", "VLAN 12", { object_type: "vlan", label: "VLAN" }),
]
let sent: { path: string; body: Record<string, unknown> }[]

beforeEach(() => {
  sent = []
  apiMock.mockImplementation((path, init) => {
    const url = new URL(path, "http://x")
    const q = (url.searchParams.get("search") ?? "").toLowerCase()
    if (init?.method) {
      sent.push({ path, body: JSON.parse(init.body as string) })
      return Promise.resolve({ id: "p1" })
    }
    if (path.includes("/parts/")) {
      const parts = ALL.filter((p) => p.name.toLowerCase().includes(q))
      return Promise.resolve({
        groups: parts.length
          ? [{ title: "Interfaces", more: false, parts }]
          : [],
      })
    }
    if (path.includes("/people/"))
      return Promise.resolve({
        results: [
          { id: 1, username: "bo", display_name: "Bo Friis", team: true },
        ],
      })
    return Promise.resolve({
      results: [],
      count: 0,
      values: {},
      defaults: {},
      user_set: [],
    })
  })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function show(ui: ReactNode) {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/",
        component: () => ui,
      }),
      createRoute({ getParentRoute: () => root, path: "/$" }),
    ]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
}

const chosen: ChosenParts = new Map()
function Note() {
  const [text, setText] = useState("")
  return (
    <MentionTextarea
      aria-label="Note"
      value={text}
      onChange={setText}
      chosen={chosen}
      parts="/api/problems/p1/parts/"
      people="/api/problems/p1/people/"
    />
  )
}
const box = () => screen.getByLabelText<HTMLTextAreaElement>("Note")
const type = (text: string) =>
  fireEvent.change(box(), { target: { value: text } })
const key = (k: string) => fireEvent.keyDown(box(), { key: k })
const active = () =>
  document.querySelector("[role=option][aria-selected=true]")?.textContent

describe("the field of a note", () => {
  beforeEach(async () => {
    chosen.clear()
    show(<Note />)
    await screen.findByLabelText("Note")
  })

  it("offers the parts after #, and takes one with the keys", async () => {
    type("Look at #")
    await waitFor(() => expect(active()).toContain("Eth1/1"))
    expect(screen.getByText("Open alert")).toBeTruthy()
    key("ArrowDown")
    expect(active()).toContain("Eth1/10")
    key("ArrowDown")
    key("ArrowDown") // around, to the first
    expect(active()).toContain("Eth1/1")
    key("ArrowUp")
    expect(active()).toContain("VLAN 12")
    key("ArrowUp")
    key("Enter")
    expect(box().value).toBe("Look at #Eth1/10 ")
    expect(screen.queryByRole("listbox")).toBeNull()
    expect(withPartIds(box().value, chosen)).toBe("Look at #[interface:i2] ")
    // Writing on doesn't open it again.
    type("Look at #Eth1/10 again")
    expect(screen.queryByRole("listbox")).toBeNull()
  })

  it("keeps a typed number as text", async () => {
    type("Ticket #12")
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(1))
    expect(active()).toBeUndefined()
    key("Enter")
    expect(box().value).toBe("Ticket #12")
    expect(withPartIds("Ticket #12", chosen)).toBe("Ticket #12")
  })

  it("stays closed after Escape", async () => {
    type("#")
    await screen.findByRole("listbox")
    key("Escape")
    expect(screen.queryByRole("listbox")).toBeNull()
    type("#e")
    expect(screen.queryByRole("listbox")).toBeNull()
    type("#e and #")
    await screen.findByRole("listbox")
  })

  it("never picks from the answer to an earlier letter", async () => {
    type("#")
    await screen.findByRole("listbox")
    type("#vlan")
    key("Enter")
    expect(box().value).toBe("#vlan")
    await waitFor(() => expect(active()).toContain("VLAN 12"))
    key("Enter")
    expect(box().value).toBe("#VLAN 12 ")
  })

  it("has a button for both", async () => {
    type("Ask")
    fireEvent.click(screen.getByRole("button", { name: "Add person" }))
    expect(box().value).toBe("Ask @")
    await screen.findByText("Bo Friis")
    expect(screen.getByText("Team")).toBeTruthy()
    key("Enter")
    expect(box().value).toBe("Ask @bo ")
    fireEvent.click(screen.getByRole("button", { name: "Add part" }))
    expect(box().value).toContain("#")
    await screen.findByText("VLAN 12")
  })
})

describe("the words of a part", () => {
  it("tells two of the same name apart", () => {
    const map: ChosenParts = new Map([["Eth1/1", "interface:i1"]])
    expect(wordsFor(option("i1", "Eth1/1"), map)).toBe("Eth1/1")
    expect(wordsFor(option("i9", "Eth1/1"), map)).toBe("Eth1/1 interface")
    expect(wordsFor(option("i9", "Eth1/1", { where: "sw2" }), map)).toBe(
      "sw2 Eth1/1"
    )
  })
  it("finds whole names only", () => {
    const map: ChosenParts = new Map([
      ["Eth1/1", "interface:i1"],
      ["Eth1/1 b", "interface:i2"],
    ])
    expect(withPartIds("#Eth1/1. #Eth1/10 #Eth1/1.100 #Eth1/1 b", map)).toBe(
      "#[interface:i1]. #Eth1/10 #Eth1/1.100 #[interface:i2]"
    )
  })
})

describe("a named part", () => {
  it("is a link, and one that is hidden has no name", async () => {
    show(
      <NoteText
        text=""
        pieces={["See ", { part: "a" }, " and ", { part: null }, " @bo"]}
        parts={{ a: view("a", "Eth1/1", { where: "sw2" }) }}
      />
    )
    const link = await screen.findByRole("link", { name: "sw2 Eth1/1" })
    expect(link.getAttribute("href")).toBe("/interfaces/o-a")
    expect(screen.getByText("a part you can't open")).toBeTruthy()
    expect(screen.getByText("@bo")).toBeTruthy()
  })
  it("opens the tab of the device that shows it", async () => {
    show(
      <NoteText
        text=""
        pieces={[{ part: "a" }]}
        parts={{
          a: view("a", "PSU1", { url: "/devices/d1?tab=components&sub=power" }),
        }}
      />
    )
    const link = await screen.findByRole("link", { name: "PSU1" })
    expect(link.getAttribute("href")).toBe(
      "/devices/d1?tab=components&sub=power"
    )
  })
})

const problem = (over: Partial<ProblemDetail>): ProblemDetail =>
  ({
    id: "p1",
    status: "taken",
    parts: {
      a: view("a", "Eth1/1", { connected: "sw2 Eth9" }),
      b: view("b", "IOS XE", { deleted: true, url: null, version: "17.9" }),
    },
    suspected: {
      parts: [
        { id: "a", at_fault: false },
        { id: "b", at_fault: true },
      ],
      hidden: 2,
    },
    can: { suspect: true },
    ...over,
  }) as ProblemDetail

describe("Suspected", () => {
  it("lists them, and removes one", async () => {
    show(<SuspectedCard problem={problem({})} onFault={() => undefined} />)
    expect(await screen.findByText("sw2 Eth9")).toBeTruthy()
    expect(screen.getByText("2 more that you can't open")).toBeTruthy()
    expect(screen.queryByText("At fault")).toBeNull()
    fireEvent.click(screen.getAllByRole("button", { name: "Not this" })[0])
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toEqual({
      path: "/api/problems/p1/not-suspected/",
      body: { part: "a" },
    })
  })

  it("has what was at fault first once it is solved", async () => {
    show(
      <SuspectedCard
        problem={problem({ status: "solved" })}
        onFault={() => undefined}
      />
    )
    const [, first] = await screen.findAllByRole("row")
    expect(first.textContent).toContain("IOS XE 17.9At fault")
  })

  it("adds one with the keys", async () => {
    show(<SuspectedCard problem={problem({})} onFault={() => undefined} />)
    fireEvent.click(await screen.findByRole("button", { name: "Add part" }))
    const field = await screen.findByRole("combobox")
    await screen.findByText("VLAN 12")
    fireEvent.keyDown(field, { key: "ArrowUp" })
    fireEvent.keyDown(field, { key: "Enter" })
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].body).toEqual({ object_type: "vlan", object_id: "v1" })
  })

  it("is not there for who can't do anything with it", async () => {
    show(
      <>
        <p>page</p>
        <SuspectedCard
          problem={problem({ can: {}, suspected: { parts: [], hidden: 0 } })}
          onFault={() => undefined}
        />
      </>
    )
    await screen.findByText("page")
    expect(screen.queryByText("Suspected")).toBeNull()
  })

  it("says what was at fault", async () => {
    const change = vi.fn()
    show(<FaultField problem={problem({})} value={["b"]} onChange={change} />)
    expect(
      (await screen.findByLabelText("IOS XE")).getAttribute("aria-checked")
    ).toBe("true")
    fireEvent.click(screen.getByLabelText("Eth1/1"))
    expect(change).toHaveBeenCalledWith(["b", "a"])
  })
})
