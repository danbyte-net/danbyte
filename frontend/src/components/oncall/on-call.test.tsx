// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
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

import type {
  OnCallContact,
  OnCallGap,
  OnCallNow,
  OnCallTeam,
  ShiftDraft,
} from "@/lib/oncall"
import { stepsText } from "@/components/columns/oncall-team-columns"
import { TooltipProvider } from "@/components/ui/tooltip"
import { AwayDialog } from "./away"
import { OnCallBadge } from "./on-call-badge"
import { GapList, OnCallNowSection } from "./on-call-now"
import { OnCallScheduleView } from "./on-call-schedule"
import { ShiftDialog } from "./shift-dialog"
import { TakeOverButtons } from "./take-over"
import { OnCallTeamForm } from "./team-form"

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

const { apiMock, denied } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  denied: new Set<string>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: {
      id: 7,
      username: "alice",
      perms: [],
      permissions: {},
      datetime: null,
    },
    canDo: (type: string, action: string) => !denied.has(`${type}.${action}`),
    humanIds: false,
  }),
}))

const person = (id: string, name: string, over = {}): OnCallContact => ({
  id,
  name,
  phone: "+45 20 11 22 33",
  email: `${id}@example.org`,
  user_id: null,
  ...over,
})
const ANN = person("ann", "Ann Holm")
const BEN = person("ben", "Ben Keller")
const EVE = person("eve", "Eve Madsen", { phone: "+45 70 10 10 10" })

const NOW: OnCallNow = {
  enabled: true,
  hide_when_empty: false,
  active: true,
  teams: [
    {
      id: "t1",
      name: "Network",
      color: "#2563eb",
      state: "on",
      contact: ANN,
      start: "2026-12-21T07:00:00Z",
      end: "2099-12-28T07:00:00Z",
      reason: null,
      uses_fallback: false,
      fallback: EVE,
      next: null,
    },
    {
      id: "t2",
      name: "Servers",
      color: "#16a34a",
      state: "gap",
      contact: null,
      start: "2026-12-21T07:00:00Z",
      end: null,
      reason: "nobody",
      uses_fallback: false,
      fallback: EVE,
      next: null,
    },
  ],
}

const list = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
})

let now: OnCallNow
let sent: { path: string; method: string; body: Record<string, unknown> }[]
/** What a write answers; throws to refuse. */
let write: (path: string) => unknown

beforeEach(() => {
  now = NOW
  sent = []
  denied.clear()
  write = () => ({ id: "t9", name: "New" })
  apiMock.mockImplementation((path, init) => {
    if (init?.method) {
      sent.push({
        path,
        method: init.method,
        body: init.body ? JSON.parse(init.body as string) : {},
      })
      return Promise.resolve().then(() => write(path))
    }
    if (path === "/api/oncall/current/") return Promise.resolve(now)
    if (path.startsWith("/api/contacts/"))
      return Promise.resolve(
        list([ANN, BEN, EVE, { ...person("dea", "Dea Friis"), email: "" }])
      )
    if (path.startsWith("/api/timezones/"))
      return Promise.resolve({ timezones: ["UTC"] })
    return Promise.resolve(list([]))
  })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function show(ui: ReactNode, at = "/") {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/",
        component: () => ui,
      }),
    ]),
    history: createMemoryHistory({ initialEntries: [at] }),
  })
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RouterProvider router={router as never} />
      </TooltipProvider>
    </QueryClientProvider>
  )
}

describe("the badge", () => {
  it("says Active and lists who to call, gaps first", async () => {
    show(<OnCallBadge />)
    fireEvent.click(await screen.findByRole("button", { name: /Active/ }))
    const rows = await screen.findAllByRole("listitem")
    expect(rows[0].textContent).toContain("ServersNobodyFallback: Eve Madsen")
    expect(rows[1].textContent).toContain("NetworkAHAnn Holm")
    expect(
      screen.getByRole("link", { name: "Call Eve Madsen" }).getAttribute("href")
    ).toBe("tel:+4570101010")
    // The number itself too: not every computer can call.
    expect(within(rows[0]).getByText(/^\+45/)).toBeTruthy()
    expect(
      screen.getByRole("link", { name: "Email Ann Holm" }).getAttribute("href")
    ).toBe("mailto:ann@example.org")
  })

  it("says Nobody when no team has anybody", async () => {
    now = { ...NOW, active: false, teams: [NOW.teams[1]] }
    show(<OnCallBadge />)
    await screen.findByRole("button", { name: /Nobody/ })
  })

  it("is not there, and asks nothing, without the right to view", async () => {
    denied.add("oncallteam.view")
    show(
      <>
        <p>bar</p>
        <OnCallBadge />
      </>
    )
    await screen.findByText("bar")
    expect(screen.queryByText("On-call")).toBeNull()
    expect(apiMock).not.toHaveBeenCalledWith("/api/oncall/current/")
  })
})

describe("on call now", () => {
  const many = (n: number) =>
    Array.from({ length: n }, (_, i) => ({
      ...NOW.teams[0],
      id: `t${i}`,
      name: `Team ${i}`,
    }))

  it("is a grid for a few teams and a list for more", async () => {
    const few = show(<OnCallNowSection teams={many(5)} />)
    await screen.findByText("Team 0")
    expect(screen.queryByRole("table")).toBeNull()
    few.unmount()
    show(<OnCallNowSection teams={many(6)} />)
    await screen.findByRole("table")
  })

  it("keeps Take over in view in the list", async () => {
    show(
      <OnCallNowSection
        teams={many(6).map((t) => ({ ...t, can_take_over: true }))}
      />
    )
    const [button] = await screen.findAllByRole("button", { name: "Take over" })
    expect(button.closest("td")?.className).toContain("sticky")
  })

  it("keeps what somebody chose", async () => {
    show(<OnCallNowSection teams={many(2)} />)
    fireEvent.click(await screen.findByText("List"))
    screen.getByRole("table")
    await waitFor(() =>
      expect(sent).toEqual([
        {
          path: "/api/me/prefs/",
          method: "PUT",
          body: { on_call_view: "list" },
        },
      ])
    )
  })
})

it("fills a gap with a shift for its team and time", async () => {
  const gap: OnCallGap = {
    team: { id: "t2", name: "Servers", color: "#16a34a" },
    start: "2099-12-28T07:00:00.000Z",
    end: "2099-12-29T07:00:00.000Z",
    reason: "no_email",
    contact: ANN,
    fallback: EVE,
    alerts_to: [
      {
        contact: BEN,
        role: "standby",
        problem: "",
        start: "2099-12-28T07:00:00.000Z",
        end: "2099-12-28T19:00:00.000Z",
      },
      {
        contact: EVE,
        role: "fallback",
        problem: "no_access",
        start: "2099-12-28T19:00:00.000Z",
        end: "2099-12-29T07:00:00.000Z",
      },
    ],
  }
  const onFill = vi.fn<(d: ShiftDraft) => void>()
  const list_ = show(<GapList gaps={[gap]} onFill={onFill} />)
  await screen.findByText("Ann Holm: no email")
  // The standby before the fallback, as when an alert comes.
  expect(screen.getByText("standby").parentElement?.textContent).toMatch(
    /^.*Ben Keller/
  )
  expect(screen.getByText(/^fallback, from /)).toBeTruthy()
  expect(screen.getByText("No access to this tenant")).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "Add person" }))
  const draft = onFill.mock.calls[0][0]
  list_.unmount()

  const onClose = vi.fn()
  show(<ShiftDialog draft={draft} teams={[gap.team]} onClose={onClose} />)
  fireEvent.click(await screen.findByRole("combobox", { name: /Person/ }))
  // Somebody who can't be reached says why.
  await screen.findByRole("option", { name: /Dea Friis.*No email$/ })
  fireEvent.click(screen.getByText("Ben Keller"))
  fireEvent.click(screen.getByRole("button", { name: "Add" }))
  await waitFor(() => expect(onClose).toHaveBeenCalled())
  expect(sent).toEqual([
    {
      path: "/api/oncall/shifts/",
      method: "POST",
      body: {
        team_id: "t2",
        contact_id: "ben",
        start: gap.start,
        end: gap.end,
        is_cover: true,
        note: "",
      },
    },
  ])
})

const TEAM: OnCallTeam = {
  id: "t1",
  name: "Network",
  color: "#2563eb",
  description: "",
  site: null,
  timezone: "UTC",
  fallback: EVE,
  hours: {},
  outside_hours: "wait",
  step_minutes: 15,
  second: null,
  rotations: [
    {
      id: "r1",
      team_id: "t1",
      starts_on: "2099-01-05",
      handover_time: "08:00",
      turn_days: 7,
      members: [ANN, BEN],
    },
  ],
  now: null,
}

it("says in short who is asked in turn", () => {
  expect(stepsText(TEAM)).toBe("Next, fallback · 15 min")
  expect(stepsText({ ...TEAM, second: BEN })).toBe(
    "Ben Keller, fallback · 15 min"
  )
  expect(stepsText({ ...TEAM, skip_second: true })).toBe("Fallback · 15 min")
})

describe("the team form", () => {
  it("leaves the rotation alone when it didn't change", async () => {
    const onSaved = vi.fn()
    show(<OnCallTeamForm team={TEAM} onSaved={onSaved} onCancel={vi.fn()} />)
    fireEvent.change(await screen.findByLabelText(/^Name/), {
      target: { value: "Net" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(sent.map((s) => `${s.method} ${s.path}`)).toEqual([
      "PATCH /api/oncall/teams/t1/",
    ])
    expect(sent[0].body).toMatchObject({ name: "Net", fallback_id: "eve" })
  })

  it("mails when a turn begins unless it is turned off", async () => {
    show(<OnCallTeamForm team={TEAM} onSaved={vi.fn()} onCancel={vi.fn()} />)
    const box = await screen.findByRole("checkbox", {
      name: "When a turn begins",
    })
    expect(box.getAttribute("aria-checked")).toBe("true")
    fireEvent.click(box)
    // Nothing is mailed now, so there is nothing to hold back.
    expect(
      screen.queryByRole("checkbox", { name: /Only in working hours/ })
    ).toBeNull()
    fireEvent.click(screen.getByRole("checkbox", { name: "The day before" }))
    fireEvent.click(
      screen.getByRole("checkbox", { name: /Only in working hours/ })
    )
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].body).toMatchObject({
      handover_mail: false,
      before_mail: true,
      end_mail: false,
      workday_mails: true,
    })
  })

  it("changes a rotation that has not begun, in the new order", async () => {
    const onSaved = vi.fn()
    show(<OnCallTeamForm team={TEAM} onSaved={onSaved} onCancel={vi.fn()} />)
    fireEvent.click(
      await screen.findByRole("button", { name: "Move Ben Keller up" })
    )
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(sent[1]).toMatchObject({
      method: "PATCH",
      path: "/api/oncall/rotations/r1/",
      body: { starts_on: "2099-01-05", member_ids: ["ben", "ann"] },
    })
  })

  it("keeps a standby with their person, and skips the second", async () => {
    const rotation = {
      ...TEAM.rotations[0],
      members: [{ ...ANN, standby: EVE }, BEN],
    }
    show(
      <OnCallTeamForm
        team={{ ...TEAM, skip_second: true, rotations: [rotation] }}
        onSaved={vi.fn()}
        onCancel={vi.fn()}
      />
    )
    expect(
      (await screen.findByLabelText(/^Standby for Ann/)).textContent
    ).toContain(EVE.name)
    screen.getByText("After the standby")
    fireEvent.click(screen.getByRole("button", { name: "Move Ben Keller up" }))
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
    await waitFor(() => expect(sent).toHaveLength(2))
    expect(sent[0].body).toMatchObject({ skip_second: true, second_id: null })
    expect(sent[1].body).toMatchObject({
      member_ids: ["ben", "ann"],
      standby_ids: [null, "eve"],
    })
  })

  it("shows who gets the alert, the standby before the next one", async () => {
    const rotation = {
      ...TEAM.rotations[0],
      members: [{ ...ANN, standby: EVE }, BEN],
    }
    show(
      <OnCallTeamForm
        team={{ ...TEAM, step_minutes: 15, rotations: [rotation] }}
        onSaved={vi.fn()}
        onCancel={vi.fn()}
      />
    )
    const row = async (who: string) =>
      (await screen.findByText(who)).closest("tr")!.textContent
    expect(await row("The person on call")).toContain("At once")
    expect(await row("The standby")).toContain("After 15 min")
    expect(
      screen
        .getAllByText("Next in the rotation")
        .some((e) => e.closest("tr")?.textContent.includes("After 30 min"))
    ).toBe(true)
  })

  it("adds a new rotation from the next handover to one that runs", async () => {
    const begun = { ...TEAM.rotations[0], starts_on: "2020-01-06" }
    show(
      <OnCallTeamForm
        team={{ ...TEAM, rotations: [begun] }}
        onSaved={vi.fn()}
        onCancel={vi.fn()}
      />
    )
    fireEvent.click(
      (await screen.findAllByRole("button", { name: /^Move .* down$/ }))[0]
    )
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
    await waitFor(() => expect(sent).toHaveLength(2))
    expect(sent[1]).toMatchObject({
      method: "POST",
      path: "/api/oncall/rotations/",
    })
    const start = Date.parse(`${sent[1].body.starts_on as string}T08:00:00Z`)
    expect(start).toBeGreaterThan(Date.now())
    expect(start - Date.now()).toBeLessThanOrEqual(7 * 86_400_000)
  })

  it("adds a night beside the rotation, which becomes the day", async () => {
    const onSaved = vi.fn()
    const begun = { ...TEAM.rotations[0], starts_on: "2020-01-06" }
    show(
      <OnCallTeamForm
        team={{ ...TEAM, rotations: [begun] }}
        onSaved={onSaved}
        onCancel={vi.fn()}
      />
    )
    fireEvent.click(
      await screen.findByRole("button", { name: "Add a rotation" })
    )
    expect(
      screen
        .getAllByLabelText(/Name of the rotation/)
        .map((e) => (e as HTMLInputElement).value)
    ).toEqual(["Day", "Night"])
    // Without its people it can't be saved.
    const save = screen.getByRole<HTMLButtonElement>("button", {
      name: "Save changes",
    })
    fireEvent.click(save)
    expect(sent).toEqual([])
    const adds = screen.getAllByRole("combobox", { name: /Add a person/ })
    fireEvent.click(adds[1])
    fireEvent.click(await screen.findByRole("option", { name: /Ben Keller/ }))
    // Both have their hours, so nobody is missing.
    expect(screen.queryByText(/Nobody is on call:/)).toBeNull()
    fireEvent.click(save)
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(sent.map((s) => `${s.method} ${s.path}`)).toEqual([
      "PATCH /api/oncall/teams/t1/",
      "PATCH /api/oncall/rotations/r1/",
      "POST /api/oncall/rotations/",
      "POST /api/oncall/rotations/",
    ])
    expect(sent[1].body).toEqual({ name: "Day" })
    expect(sent[2].body).toMatchObject({
      name: "Day",
      hours: { "0": [["08:00", "20:00"]] },
    })
    expect(sent[3].body).toMatchObject({
      name: "Night",
      handover_time: "20:00",
      member_ids: ["ben"],
      hours: {
        "0": [
          ["00:00", "08:00"],
          ["20:00", "24:00"],
        ],
      },
    })
  })

  it("removes a rotation with all it was before", async () => {
    const [r] = TEAM.rotations
    show(
      <OnCallTeamForm
        team={{
          ...TEAM,
          rotations: [
            { ...r, id: "d", name: "Day" },
            { ...r, id: "n1", name: "Night", starts_on: "2020-01-06" },
            { ...r, id: "n2", name: "Night" },
          ],
        }}
        onSaved={vi.fn()}
        onCancel={vi.fn()}
      />
    )
    fireEvent.click(
      (
        await screen.findAllByRole("button", { name: "Remove this rotation" })
      )[1]
    )
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
    await waitFor(() => expect(sent).toHaveLength(3))
    expect(sent.slice(1).map((s) => `${s.method} ${s.path}`)).toEqual([
      "DELETE /api/oncall/rotations/n1/",
      "DELETE /api/oncall/rotations/n2/",
    ])
  })

  it("says at the field what is missing, and sends nothing", async () => {
    show(<OnCallTeamForm onSaved={vi.fn()} onCancel={vi.fn()} />)
    fireEvent.change(await screen.findByLabelText(/^Name/), {
      target: { value: "New" },
    })
    expect(screen.queryByText("Select a person.")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Create team" }))
    await screen.findByText("Select a person.")
    const fallback = screen.getByRole("combobox", { name: /Fallback/ })
    await waitFor(() => expect(document.activeElement).toBe(fallback))
    expect(sent).toEqual([])
    fireEvent.click(fallback)
    fireEvent.click(await screen.findByRole("option", { name: /Eve Madsen$/ }))
    expect(screen.queryByText("Select a person.")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Create team" }))
    await waitFor(() => expect(sent).toHaveLength(1))
  })

  it("does not add the team twice when its rotation was refused", async () => {
    write = (path) => {
      if (path.includes("rotations")) throw new Error("refused")
      return { id: "t9", name: "New" }
    }
    show(<OnCallTeamForm onSaved={vi.fn()} onCancel={vi.fn()} />)
    fireEvent.change(await screen.findByLabelText(/^Name/), {
      target: { value: "New" },
    })
    for (const [field, who] of [
      ["Add a person", "Ann Holm"],
      [/Fallback/, "Eve Madsen"],
    ] as const) {
      fireEvent.click(screen.getByRole("combobox", { name: field }))
      fireEvent.click(
        await screen.findByRole("option", { name: new RegExp(`${who}$`) })
      )
    }
    const save = screen.getByRole("button", { name: "Create team" })
    fireEvent.click(save)
    await waitFor(() => expect(sent).toHaveLength(2))
    await waitFor(() => expect(save).toHaveProperty("disabled", false))
    fireEvent.click(save)
    await waitFor(() => expect(sent).toHaveLength(4))
    expect(sent.map((s) => `${s.method} ${s.path}`)).toEqual([
      "POST /api/oncall/teams/",
      "POST /api/oncall/rotations/",
      "PATCH /api/oncall/teams/t9/",
      "POST /api/oncall/rotations/",
    ])
  })
})

describe("the calendar", () => {
  const open = async (members: OnCallContact[]) => {
    const answer = apiMock.getMockImplementation()!
    const turn = (team_id: string, contact: OnCallContact, from: number) => ({
      team_id,
      contact,
      state: "on",
      start: `2026-12-${from}T07:00:00Z`,
      end: `2026-12-${from + 1}T07:00:00Z`,
      source: "rotation",
      reason: null,
      shift_id: null,
      instead_of: null,
    })
    const spans = [
      turn("t1", members[0], 21),
      turn("t1", members[1], 22),
      turn("t2", members[0], 21),
    ]
    apiMock.mockImplementation((path, init) => {
      if (path === "/api/oncall/teams/")
        return Promise.resolve(
          list([{ ...TEAM, rotations: [{ ...TEAM.rotations[0], members }] }])
        )
      if (path.startsWith("/api/oncall/schedule/"))
        return Promise.resolve({
          teams: NOW.teams.map((t) => ({ ...t, timezone: "UTC" })),
          spans,
        })
      if (path.startsWith("/api/oncall/gaps/")) return Promise.resolve([])
      return answer(path, init)
    })
    show(
      <OnCallScheduleView
        adding={null}
        onAdding={vi.fn()}
        away={null}
        onAway={vi.fn()}
      />,
      "/?day=2026-12-21"
    )
    await screen.findAllByRole("button", { name: /^Network: Ann Holm/ })
    fireEvent.click(screen.getByRole("combobox", { name: "Team" }))
  }

  it("can show only your own turns", async () => {
    await open([ANN, { ...BEN, user_id: 7 }])
    fireEvent.click(await screen.findByRole("option", { name: "Only me" }))
    await waitFor(() =>
      expect(screen.queryAllByRole("button", { name: /: Ann Holm/ })).toEqual(
        []
      )
    )
    const turn = screen.getByRole("button", { name: /^Network: Ben Keller/ })
    // All of them are yours, so the bar says which team.
    expect(turn.textContent).toBe("Network")
    // The server is not asked for a team "me".
    expect(apiMock.mock.calls.some(([p]) => p.includes("team=me"))).toBe(false)
  })

  it("has no Only me for who is in no team", async () => {
    await open([ANN, BEN])
    await screen.findByRole("option", { name: "Servers" })
    expect(screen.queryByRole("option", { name: "Only me" })).toBeNull()
  })
})

describe("time away", () => {
  const open = async (members: OnCallContact[]) => {
    const answer = apiMock.getMockImplementation()!
    const teams = [{ ...TEAM, rotations: [{ ...TEAM.rotations[0], members }] }]
    apiMock.mockImplementation((path, init) =>
      path === "/api/oncall/teams/"
        ? Promise.resolve(list(teams))
        : answer(path, init)
    )
    show(<AwayDialog open absence={null} onClose={vi.fn()} />)
    return screen.findByRole("combobox", { name: /Person/ })
  }

  it("is your own at first, when you are in a team", async () => {
    const box = await open([ANN, { ...BEN, user_id: 7 }])
    await waitFor(() => expect(box.textContent).toContain("Ben Keller"))
    fireEvent.click(screen.getByRole("button", { name: "Add" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].body).toMatchObject({ contact_id: "ben", cover_id: null })
  })

  it("asks who, when you are in none, and says who covers", async () => {
    const box = await open([ANN, BEN])
    expect(box.textContent).toContain("Select a person")
    screen.getByText("Standby, else next in the rotation")
  })
})

describe("taking over", () => {
  const team = {
    ...NOW.teams[0],
    end: "2099-12-28T07:00:00Z",
    next: { contact: BEN, start: "2099-12-29T07:00:00Z" },
    can_take_over: true,
  }

  it("is for yourself without the right to change the team", async () => {
    denied.add("oncallteam.change")
    write = () => ({ state: "on", contact: BEN })
    show(<TakeOverButtons team={team} />)
    fireEvent.click(await screen.findByRole("button", { name: "Take over" }))
    await screen.findByText("Take over from Ann Holm")
    expect(screen.queryByLabelText(/Who takes over/)).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Take over" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toMatchObject({
      path: "/api/oncall/teams/t1/take-over/",
      body: { until: "2099-12-29T07:00:00Z", instead_of_id: "ann" },
    })
    expect(sent[0].body).not.toHaveProperty("contact_id")
  })

  it("hands your own turn to somebody you choose", async () => {
    show(
      <TakeOverButtons
        team={{ ...team, contact: person("ann", "Ann Holm", { user_id: 7 }) }}
      />
    )
    fireEvent.click(await screen.findByRole("button", { name: "Hand over" }))
    fireEvent.click(
      await screen.findByRole("combobox", { name: /Who takes over/ })
    )
    fireEvent.click(await screen.findByText("Ben Keller"))
    fireEvent.click(screen.getByRole("button", { name: "Hand over" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].body).toMatchObject({ contact_id: "ben" })
  })

  it("gives back, and shows nothing to who may do neither", async () => {
    write = () => ({ state: "on", contact: ANN })
    const one = show(
      <TakeOverButtons
        team={{ ...team, can_take_over: false, can_give_back: true }}
      />
    )
    fireEvent.click(await screen.findByRole("button", { name: "Give back" }))
    await waitFor(() =>
      expect(sent.map((s) => s.path)).toEqual([
        "/api/oncall/teams/t1/give-back/",
      ])
    )
    one.unmount()
    show(
      <>
        <p>there</p>
        <TakeOverButtons team={{ ...team, can_take_over: false }} />
      </>
    )
    await screen.findByText("there")
    expect(screen.queryByRole("button")).toBeNull()
  })
})

it("says who stays on call until a change begins, and changes it now", async () => {
  const running = { ...TEAM.rotations[0], starts_on: "2020-01-06" }
  const later = {
    ...TEAM.rotations[0],
    id: "r2",
    starts_on: "2099-01-05",
    members: [BEN],
  }
  show(
    <OnCallTeamForm
      team={{
        ...TEAM,
        rotations: [running, later],
        now: {
          state: "on",
          contact: ANN,
          standby: BEN,
          start: null,
          end: null,
          reason: null,
          next: null,
        },
      }}
      onSaved={vi.fn()}
      onCancel={vi.fn()}
    />
  )
  await screen.findByText(/Ann Holm stays on call until/)
  const row = screen.getByText("Now").closest("tr")!
  expect(row.textContent).toContain(BEN.name)
  fireEvent.click(screen.getByRole("button", { name: "Change now" }))
  expect(screen.queryByText(/stays on call until/)).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
  await waitFor(() => expect(sent).toHaveLength(2))
  expect(sent[1]).toMatchObject({
    method: "PATCH",
    path: "/api/oncall/rotations/r2/",
  })
  const start = Date.parse(`${sent[1].body.starts_on as string}T08:00:00Z`)
  expect(start).toBeLessThanOrEqual(Date.now())
  expect(Date.now() - start).toBeLessThan(7 * 86_400_000)
})
