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
  createRouter,
} from "@tanstack/react-router"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type {
  OnCallContact,
  OnCallHandOver,
  OnCallMyTurn,
  OnCallSpan,
} from "@/lib/oncall"
import { YourTurns } from "./own-turn"
import { SpanDialog } from "./span-dialog"
import { TakeOverButtons } from "./take-over"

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

const { apiMock, may } = vi.hoisted(() => ({
  may: { change: false },
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { id: 7, perms: [], permissions: {}, datetime: null },
    canDo: (_: string, action: string) => action === "view" || may.change,
    humanIds: false,
  }),
}))

const person = (id: string, name: string, user_id: number | null = null) =>
  ({ id, name, phone: "", email: "", user_id }) satisfies OnCallContact
const ANN = person("ann", "Ann Holm", 7)
const EVA = person("eva", "Eva Skov")
const BEN = person("ben", "Ben Keller")
const TEAM = {
  id: "t1",
  name: "Network",
  state: "on" as const,
  contact: ANN,
  end: "2099-12-28T07:00:00Z",
  next: null,
  can_hand_over: true,
}
const TURN: OnCallMyTurn = {
  start: "2026-12-28T07:00:00Z",
  end: "2099-12-28T07:00:00Z",
  asks: true,
  waiting_for: null,
  people: [
    { ...EVA, problem: "" },
    { ...BEN, problem: "Ben Keller is away in this time." },
  ],
  can_step_away: true,
  instead: [
    {
      contact: BEN,
      role: "fallback",
      problem: "no_email",
      start: "2026-12-28T07:00:00Z",
      end: "2099-12-28T07:00:00Z",
    },
  ],
}
const row = (over: Partial<OnCallHandOver>): OnCallHandOver => ({
  id: "h1",
  state: "open",
  start: TURN.start,
  end: TURN.end,
  team: { id: "t1", name: "Network", color: "" },
  asker: ANN,
  contact: EVA,
  note: "",
  for_me: false,
  ...over,
})

let rows: OnCallHandOver[]
let sent: [string, string, unknown][]
beforeEach(() => {
  may.change = false
  rows = []
  sent = []
  apiMock.mockImplementation((path, init) => {
    if (init?.method) {
      sent.push([
        init.method,
        path,
        init.body ? JSON.parse(init.body as string) : null,
      ])
      return Promise.resolve(row({}))
    }
    return Promise.resolve(path.includes("/my-turn/") ? TURN : rows)
  })
})
afterEach(cleanup)

function show(node: ReactNode) {
  const root = createRootRoute({ component: () => <>{node}</> })
  const router = createRouter({
    routeTree: root,
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider router={router as never} />
    </QueryClientProvider>
  )
}
const press = async (name: string) =>
  fireEvent.click(await screen.findByRole("button", { name }))

describe("handing over", () => {
  it("asks somebody of the team, and says who can't take it", async () => {
    show(<TakeOverButtons team={TEAM} />)
    await press("Hand over")
    fireEvent.click(
      await screen.findByRole("combobox", { name: /Who takes the turn/ })
    )
    fireEvent.click(await screen.findByText("Ben Keller"))
    await screen.findByText("Ben Keller is away in this time.")
    const ask = screen.getByRole<HTMLButtonElement>("button", { name: "Ask" })
    expect(ask.disabled).toBe(true)
    fireEvent.click(
      screen.getByRole("combobox", { name: /Who takes the turn/ })
    )
    fireEvent.click(await screen.findByText("Eva Skov"))
    await waitFor(() => expect(ask.disabled).toBe(false))
    fireEvent.click(ask)
    await waitFor(() =>
      expect(sent).toEqual([
        [
          "POST",
          "/api/oncall/teams/t1/hand-over/",
          { contact_id: "eva", note: "" },
        ],
      ])
    )
  })

  it("is away, after it said that nobody gets the alerts", async () => {
    show(<TakeOverButtons team={{ ...TEAM, can_step_away: true }} />)
    await press("I can't be on call")
    await screen.findByText(
      "Ben Keller has no email address. Nobody gets the alerts."
    )
    // The other way is in the same dialog.
    screen.getByRole("button", { name: "Ask somebody" })
    const save = screen
      .getAllByRole("button", { name: "I'm away" })
      .find((b) => b.getAttribute("type") === "submit")!
    fireEvent.click(save)
    await waitFor(() =>
      expect(sent).toEqual([
        ["POST", "/api/oncall/teams/t1/step-away/", { note: "" }],
      ])
    )
  })
})

it("has both for who may change the team in one button", async () => {
  show(
    <TakeOverButtons
      team={{
        ...TEAM,
        can_hand_over: false,
        can_take_over: true,
        can_step_away: true,
      }}
    />
  )
  await press("I can't be on call")
  await press("Hand over")
  await screen.findByText("Until")
  screen.getByText("Note")
  expect(screen.queryByText("Alerts go to")).toBeNull()
})

describe("a turn on the calendar", () => {
  const span = (contact: OnCallContact): OnCallSpan => ({
    team_id: "t1",
    state: "on",
    contact,
    start: "2099-12-27T07:00:00Z",
    end: "2099-12-28T07:00:00Z",
    source: null,
    reason: null,
    shift_id: null,
    instead_of: null,
  })
  const onClose = vi.fn()
  const open = (contact: OnCallContact) =>
    show(
      <SpanDialog
        span={span(contact)}
        team={{ id: "t1", name: "Network", color: "", timezone: "UTC" }}
        onClose={onClose}
        onCover={() => {}}
        onEditShift={() => {}}
      />
    )

  it("is yours to hand over, also when you may change the team", async () => {
    may.change = true
    open(ANN)
    await screen.findByRole("button", { name: "Cover this turn" })
    await press("Hand over")
    fireEvent.click(
      await screen.findByRole("combobox", { name: /Who takes the turn/ })
    )
    fireEvent.click(await screen.findByText("Eva Skov"))
    expect(onClose).not.toHaveBeenCalled()
    await press("Ask")
    // What it showed is over.
    await waitFor(() => expect(onClose).toHaveBeenCalledOnce())
  })

  it("names who gets the alerts when nobody can be reached", async () => {
    const end = "2099-12-28T07:00:00Z"
    show(
      <SpanDialog
        span={{
          ...span(ANN),
          state: "gap",
          reason: "no_email",
          alerts_to: [
            {
              contact: BEN,
              role: "standby",
              problem: "",
              start: "2099-12-27T07:00:00Z",
              end,
            },
          ],
        }}
        team={{
          id: "t1",
          name: "Network",
          color: "",
          timezone: "UTC",
          fallback: EVA,
        }}
        onClose={onClose}
        onCover={() => {}}
        onEditShift={() => {}}
      />
    )
    await screen.findByText("The standby, Ben Keller")
    expect(screen.queryByText(/fallback/)).toBeNull()
  })

  it("is not, when it is somebody else's", async () => {
    may.change = true
    open(EVA)
    await screen.findByRole("button", { name: "Cover this turn" })
    expect(screen.queryByRole("button", { name: "Hand over" })).toBeNull()
  })
})

describe("your turns", () => {
  it("is not there without any", async () => {
    show(
      <>
        <p>there</p>
        <YourTurns />
      </>
    )
    await screen.findByText("there")
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(screen.queryByText("Your turns")).toBeNull()
  })

  it.each([
    [{ for_me: true }, "Ann Holm asks you", "Accept", "POST", "answer/"],
    [{ for_me: true }, "Ann Holm asks you", "Decline", "POST", "answer/"],
    [{}, "Waiting for Eva Skov", "Withdraw", "DELETE", ""],
    [
      { state: "away" as const, contact: null },
      "Away",
      "I'm back",
      "POST",
      "back/",
    ],
  ])("%j", async (over, says, name, method, path) => {
    rows = [row(over)]
    show(<YourTurns />)
    await screen.findByText(says)
    await press(name)
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].slice(0, 2)).toEqual([
      method,
      `/api/oncall/hand-overs/h1/${path}`,
    ])
  })
})
