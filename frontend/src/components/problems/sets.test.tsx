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
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/api"
import type { ChangeSetChanges } from "@/lib/api"
import { workIn, workingSet } from "@/lib/change-set"
import type { ProblemDetail, ProblemSet } from "@/lib/problems"
import { ItsProblems } from "@/components/change-sets/its-problems"
import { ChangeSetsCard } from "./change-sets"
import { standing } from "./merge-field"
import { useProblemActions } from "./problem-actions"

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

const aSet = (id: string, over: Partial<ProblemSet> = {}): ProblemSet => ({
  id,
  name: `P-12 ${id}`,
  state: "open",
  state_label: "Open",
  changes: 2,
  can_merge: true,
  ...over,
})
type Sets = ProblemDetail["change_sets"]
const problem = (sets: Partial<Sets> = {}, over: Partial<ProblemDetail> = {}) =>
  ({
    id: "p1",
    number: "P-12",
    object: { object_type: "device", id: "d1", name: "srv1" },
    status: "taken",
    public_message: "",
    parts: {},
    suspected: { parts: [], hidden: 0 },
    change_sets: {
      sets: [],
      hidden: 0,
      make: true,
      link: true,
      ask: null,
      ...sets,
    },
    can: { solve: true, suspect: true },
    ...over,
  }) as ProblemDetail

const COUNTS = { create: 0, update: 2, delete: 0, restore: 0, kept: 0 }
const changes = (over: Record<string, unknown> = {}) =>
  ({
    changes: [{}, {}],
    hidden: 0,
    run: null,
    outdated: null,
    review: {
      ok: true,
      errors: [],
      counts: { ...COUNTS, problems: 0, waiting: 0 },
      token: "t1",
      stale: false,
      rules: null,
    },
    approval: { required: false, met: true, outside: false },
    ...over,
  }) as unknown as ChangeSetChanges

let sent: { path: string; body: Record<string, unknown> }[]
let ofSet: ChangeSetChanges
let refuse: ApiError | null

beforeEach(() => {
  sent = []
  ofSet = changes()
  refuse = null
  workIn(null)
  apiMock.mockImplementation((path, init) => {
    if (init?.method) {
      const body = JSON.parse(init.body as string) as Record<string, unknown>
      sent.push({ path, body })
      if (path.endsWith("/merge/") && refuse) return Promise.reject(refuse)
      if (path.endsWith("/review/")) {
        ofSet = changes()
        return Promise.resolve(ofSet)
      }
      return Promise.resolve({
        id: "p1",
        ...(path.includes("make") && { made: { id: "s9", name: "P-12 srv1" } }),
      })
    }
    if (path.endsWith("/changes/")) return Promise.resolve(ofSet)
    if (path.startsWith("/api/change-sets/?"))
      return Promise.resolve({
        count: 2,
        results: [
          { ...aSet("a"), origin: null },
          { ...aSet("b", { name: "Rack move" }), origin: null },
        ],
      })
    if (path.startsWith("/api/change-sets/"))
      return Promise.resolve({ ...aSet("a"), counts: COUNTS })
    return Promise.resolve({ results: [], count: 0, values: {}, user_set: [] })
  })
})
afterEach(() => {
  cleanup()
  workIn(null)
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
const card = (p: ProblemDetail, onSolve = () => {}) =>
  show(<ChangeSetsCard problem={p} onSolve={onSolve} />)

function Actions({ p }: { p: ProblemDetail }) {
  const { actions, dialog } = useProblemActions(p)
  return (
    <>
      {actions}
      {dialog}
    </>
  )
}
async function solving(p: ProblemDetail) {
  show(<Actions p={p} />)
  fireEvent.click(await screen.findByRole("button", { name: "Solve" }))
}
const button = (name: string) =>
  screen.findByRole<HTMLButtonElement>("button", { name })

describe("The card Change sets", () => {
  it("makes one and works in it", async () => {
    card(problem())
    fireEvent.click(await button("Make a change set"))
    await waitFor(() =>
      expect(workingSet()).toEqual({ id: "s9", name: "P-12 srv1" })
    )
    expect(sent[0].path).toBe("/api/problems/p1/make-change-set/")
  })

  it("links one that isn't linked yet, and unlinks", async () => {
    card(problem({ sets: [aSet("a")] }))
    fireEvent.click(await button("Link"))
    fireEvent.click(await screen.findByText("Rack move"))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toEqual({
      path: "/api/problems/p1/link-change-set/",
      body: { change_set: "b" },
    })
    expect(screen.getAllByText("P-12 a")).toHaveLength(1)
    fireEvent.click(await button("Unlink"))
    await waitFor(() => expect(sent).toHaveLength(2))
    expect(sent[1].path).toBe("/api/problems/p1/unlink-change-set/")
  })

  it("has no buttons without the rights, and isn't there for nothing", async () => {
    card(problem({ make: false, link: false, hidden: 1 }))
    expect(await screen.findByText("1 that you can't open")).toBeTruthy()
    expect(screen.queryByRole("button")).toBeNull()
    expect(screen.queryByRole("table")).toBeNull()
    cleanup()
    card(problem({ make: false, link: false }))
    await waitFor(() => expect(document.body.textContent).toBe(""))
  })

  it("asks after a merge whether that solved it", async () => {
    const onSolve = vi.fn()
    const merged = aSet("a", { state: "merged", can_merge: false })
    card(problem({ sets: [merged], ask: "a" }), onSolve)
    expect(await screen.findByText("P-12 a is merged. Solved?")).toBeTruthy()
    fireEvent.click(await button("Solve"))
    expect(onSolve).toHaveBeenCalled()
  })
})

describe("Solve", () => {
  it("merges and solves in one request", async () => {
    await solving(problem({ sets: [aSet("a")] }))
    const both = await button("Merge and solve")
    await waitFor(() => expect(both.disabled).toBe(false))
    fireEvent.change(screen.getByLabelText(/What was it/), {
      target: { value: " Bad serial " },
    })
    fireEvent.click(both)
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toEqual({
      path: "/api/change-sets/a/merge/",
      body: {
        background: true,
        token: "t1",
        solve: { problem: "p1", text: "Bad serial", at_fault: [] },
      },
    })
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
  })

  it("says why it wasn't merged, and stays open", async () => {
    const detail = "A second person must approve this change set first."
    refuse = new ApiError(409, { detail, code: "not_approved" }, detail)
    await solving(problem({ sets: [aSet("a")] }))
    const both = await button("Merge and solve")
    await waitFor(() => expect(both.disabled).toBe(false))
    fireEvent.click(both)
    expect((await screen.findByRole("alert")).textContent).toBe(detail)
    expect(sent).toHaveLength(1)
  })

  it("solves without merging", async () => {
    await solving(problem({ sets: [aSet("a")] }))
    fireEvent.click(await button("Solve without merging"))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].path).toBe("/api/problems/p1/solve/")
  })

  it("reviews one that isn't reviewed first", async () => {
    ofSet = changes({ review: null })
    await solving(problem({ sets: [aSet("a")] }))
    const both = await button("Merge and solve")
    expect(both.disabled).toBe(true)
    fireEvent.click(await button("Review"))
    await waitFor(() => expect(both.disabled).toBe(false))
    expect(sent.map((s) => s.path)).toEqual(["/api/change-sets/a/review/"])
  })

  it("lets one choose between several, and leaves out what is merged", async () => {
    const merged = aSet("c", { state: "merged", can_merge: false })
    await solving(problem({ sets: [aSet("a"), aSet("b"), merged] }))
    fireEvent.click(await screen.findByRole("combobox"))
    fireEvent.click(await screen.findByText("P-12 b"))
    expect(screen.queryByText("P-12 c")).toBeNull()
    const both = await button("Merge and solve")
    await waitFor(() => expect(both.disabled).toBe(false))
    fireEvent.click(both)
    await waitFor(() => expect(sent[0]?.path).toBe("/api/change-sets/b/merge/"))
  })

  it("says that a set waits for somebody who may merge it", async () => {
    await solving(problem({ sets: [aSet("a", { can_merge: false })] }))
    expect(await screen.findByText("P-12 a isn't merged yet.")).toBeTruthy()
    expect(screen.queryByText("Merge and solve")).toBeNull()
  })

  it("is as before without a set to merge", async () => {
    const merged = aSet("c", { state: "merged", can_merge: false })
    await solving(problem({ sets: [merged] }))
    await screen.findByRole("dialog")
    expect(screen.queryByText("Merge and solve")).toBeNull()
  })
})

describe("What a set waits for", () => {
  const review = (over: object) => ({ ...changes().review, ...over })
  it.each([
    [{}, true, ""],
    [{ changes: [] }, false, "No changes yet."],
    [
      { hidden: 2 },
      false,
      "2 more you can't see, so you can't merge this set.",
    ],
    [{ review: null }, false, "Not reviewed yet."],
    [
      { review: null, outdated: { at: null, by: "" } },
      false,
      "Changed since the review.",
    ],
    [
      { review: review({ ok: false, counts: { ...COUNTS, problems: 1 } }) },
      false,
      "1 change can't go live.",
    ],
    [
      { approval: { required: true, met: false } },
      false,
      "A second person must approve this change set first.",
    ],
    [
      { approval: { required: true, met: true, outside: true } },
      false,
      "It is approved for tonight.",
    ],
    [
      { review: review({ rules: { blocked: 1, failing: [{}] } }) },
      false,
      "A rule that blocks merging would newly fail.",
    ],
    [
      { review: review({ rules: { blocked: 0, failing: [{}] } }) },
      true,
      "1 rule would newly fail.",
    ],
  ])("%j", (over, ready, says) => {
    expect(standing(changes(over), "tonight")).toMatchObject({ ready, says })
  })
})

describe("The page of the set", () => {
  const one = { id: "p1", number: "P-12", status: "taken", name: "srv1" }
  it("names its problems, and counts what one can't open", async () => {
    show(<ItsProblems problems={{ seen: [one], hidden: 1 }} />)
    const link = await screen.findByRole("link", { name: "P-12 srv1" })
    expect(link.getAttribute("href")).toBe("/monitoring/problems/p1")
    expect(document.body.textContent).toContain("1 more that you can't open")
    cleanup()
    show(<ItsProblems problems={{ seen: [], hidden: 1 }} />)
    expect(
      await screen.findByText(/1 problem that you can't open/)
    ).toBeTruthy()
  })
})
