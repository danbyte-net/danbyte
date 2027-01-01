import { describe, expect, it } from "vitest"

import {
  alertSearch,
  atWall,
  badgeState,
  cantReach,
  coverDraft,
  gapDraft,
  hoursText,
  minutesText,
  nextHandoverDay,
  nextTurns,
  reachNow,
  refreshIn,
  rotationHoursProblems,
  rotationLines,
  rotationOn,
  sortNow,
  sourceText,
  turnMailsText,
  turnText,
} from "@/lib/oncall"
import type {
  OnCallContact,
  OnCallGap,
  OnCallNow,
  OnCallNowTeam,
  OnCallRotation,
  OnCallSpan,
} from "@/lib/oncall"

const person = (name: string): OnCallContact => ({
  id: name,
  name,
  phone: "+45 1234",
  email: `${name}@example.org`,
  user_id: null,
})

const team = (over: Partial<OnCallNowTeam>): OnCallNowTeam => ({
  id: over.name ?? "t",
  name: "Network",
  color: "#2563eb",
  state: "on",
  contact: person("ann"),
  start: "2026-12-21T07:00:00Z",
  end: "2026-12-28T07:00:00Z",
  reason: null,
  uses_fallback: false,
  fallback: person("eve"),
  next: null,
  ...over,
})

const now = (over: Partial<OnCallNow>): OnCallNow => ({
  enabled: true,
  hide_when_empty: false,
  active: true,
  teams: [team({})],
  ...over,
})

describe("the badge", () => {
  const gap = team({ state: "gap", contact: null, reason: "nobody" })
  const off = team({ state: "off_hours", contact: null })

  it("says whether somebody is on call", () => {
    expect(badgeState(now({ teams: [gap, team({})] }))).toBe("active")
    expect(badgeState(now({ active: false, teams: [gap, off] }))).toBe("nobody")
    expect(badgeState(now({ active: false, teams: [off] }))).toBe("off_hours")
  })

  it("is not there without teams, turned off, or hidden while empty", () => {
    expect(badgeState(undefined)).toBeNull()
    expect(badgeState(now({ teams: [] }))).toBeNull()
    expect(badgeState(now({ enabled: false }))).toBeNull()
    expect(
      badgeState(now({ active: false, hide_when_empty: true, teams: [gap] }))
    ).toBeNull()
    expect(badgeState(now({ hide_when_empty: true }))).toBe("active")
  })
})

it("puts gaps first and off hours last, by name", () => {
  const rows = [
    team({ name: "Team 10" }),
    team({ name: "Alpha", state: "off_hours" }),
    team({ name: "Team 2" }),
    team({ name: "Zulu", state: "gap" }),
  ]
  expect(sortNow(rows).map((t) => t.name)).toEqual([
    "Zulu",
    "Team 2",
    "Team 10",
    "Alpha",
  ])
})

it("names the fallback only where it is used", () => {
  expect(reachNow(team({}))?.name).toBe("ann")
  expect(reachNow(team({ state: "gap", contact: null }))?.name).toBe("eve")
  const bob = { id: "b", name: "bob" }
  expect(
    reachNow(
      team({
        state: "gap",
        standby: bob,
        uses_standby: true,
      } as Partial<OnCallNowTeam>)
    )?.name
  ).toBe("bob")
  const off = { state: "off_hours", contact: null } as const
  expect(reachNow(team(off))).toBeNull()
  expect(reachNow(team({ ...off, uses_fallback: true }))?.name).toBe("eve")
})

it("asks again at the handover, or in a minute", () => {
  const at = Date.parse("2026-12-28T06:59:50Z")
  expect(refreshIn(now({}), at)).toBe(11_000)
  expect(refreshIn(now({}), at - 3_600_000)).toBe(60_000)
  // A handover that has passed doesn't make it ask without end.
  expect(refreshIn(now({}), at + 3_600_000)).toBe(60_000)
  expect(refreshIn(undefined, at)).toBe(60_000)
})

describe("a gap becomes a shift", () => {
  const gap: OnCallGap = {
    team: { id: "t1", name: "Network", color: "" },
    start: "2026-12-28T07:00:00Z",
    end: "2026-12-29T07:00:00Z",
    reason: "nobody",
    contact: null,
    fallback: person("eve"),
  }

  it("with its team and times", () => {
    expect(gapDraft(gap, Date.parse("2026-12-26T12:00:00Z"))).toEqual({
      team_id: "t1",
      contact_id: null,
      start: gap.start,
      end: gap.end,
      is_cover: false,
      note: "",
    })
  })

  it("from now on when it has begun", () => {
    expect(gapDraft(gap, Date.parse("2026-12-28T09:30:40Z")).start).toBe(
      "2026-12-28T09:30:00.000Z"
    )
  })

  it("as a cover for somebody who can't be reached", () => {
    const off = {
      ...gap,
      reason: "account_off" as const,
      contact: person("ann"),
    }
    expect(gapDraft(off, 0).is_cover).toBe(true)
  })
})

it("covers a turn for as long as it lasts", () => {
  const span: OnCallSpan = {
    team_id: "t1",
    state: "on",
    contact: person("ann"),
    start: "2026-12-28T07:00:00Z",
    end: "2027-01-04T07:00:00Z",
    source: "rotation",
    reason: null,
    shift_id: null,
    instead_of: null,
  }
  expect(coverDraft(span, 0)).toMatchObject({
    team_id: "t1",
    start: span.start,
    end: span.end,
    is_cover: true,
  })
  expect(sourceText(span)).toBe("Rotation")
  expect(sourceText({ source: "away_cover", instead_of: person("ann") })).toBe(
    "Cover for ann"
  )
})

const CPH = "Europe/Copenhagen"
const weekly = {
  starts_on: "2026-12-21",
  handover_time: "08:00",
  turn_days: 7,
  members: ["ann", "ben", "cas"],
}

describe("turns", () => {
  it("lists the turn there is now and the next ones", () => {
    const at = Date.parse("2026-12-30T12:00:00Z")
    expect(nextTurns(weekly, CPH, at, 3)).toEqual([
      {
        member: "ben",
        start: "2026-12-28T07:00:00.000Z",
        end: "2027-01-04T07:00:00.000Z",
      },
      {
        member: "cas",
        start: "2027-01-04T07:00:00.000Z",
        end: "2027-01-11T07:00:00.000Z",
      },
      {
        member: "ann",
        start: "2027-01-11T07:00:00.000Z",
        end: "2027-01-18T07:00:00.000Z",
      },
    ])
  })

  it("keeps the turn until the handover on the day itself", () => {
    const at = (iso: string) =>
      nextTurns(weekly, CPH, Date.parse(iso), 1)[0].member
    expect(at("2026-12-28T06:59:59Z")).toBe("ann")
    expect(at("2026-12-28T07:00:00Z")).toBe("ben")
  })

  it("starts with the first turn when none has begun", () => {
    const at = Date.parse("2026-12-01T00:00:00Z")
    expect(nextTurns(weekly, CPH, at, 1)[0].member).toBe("ann")
    expect(nextHandoverDay(weekly, CPH, at)).toBe("2026-12-21")
  })

  it("hands over at the same time of day after the clocks change", () => {
    const at = Date.parse("2026-03-24T12:00:00Z")
    const r = { ...weekly, starts_on: "2026-03-23" }
    expect(nextTurns(r, CPH, at, 2).map((t) => t.start)).toEqual([
      "2026-03-23T07:00:00.000Z",
      "2026-03-30T06:00:00.000Z",
    ])
    expect(nextHandoverDay(r, CPH, at)).toBe("2026-03-30")
  })

  it("takes the moment after a time the clock skips, and the first of two", () => {
    expect(atWall({ date: "2026-03-29", time: "02:30" }, CPH)).toBe(
      "2026-03-29T01:00:00.000Z"
    )
    expect(atWall({ date: "2026-10-25", time: "02:30" }, CPH)).toBe(
      "2026-10-25T00:30:00.000Z"
    )
  })

  it("has none without people or a length", () => {
    expect(nextTurns({ ...weekly, members: [] }, CPH, 0, 3)).toEqual([])
    expect(nextTurns({ ...weekly, turn_days: 0 }, CPH, 0, 3)).toEqual([])
  })

  it("counts the newest rotation that has started", () => {
    const row = (starts_on: string): OnCallRotation => ({
      ...weekly,
      id: starts_on,
      team_id: "t",
      starts_on,
      members: [],
    })
    const rows = [row("2027-02-01"), row("2026-12-01"), row("2026-01-01")]
    expect(rotationOn(rows, "2026-12-26")?.id).toBe("2026-12-01")
    expect(rotationOn(rows, "2025-12-26")).toBeNull()
  })
})

it("writes turn lengths and hours in words", () => {
  expect([1, 7, 14, 10].map(turnText)).toEqual([
    "Every day",
    "Every week",
    "Every 2 weeks",
    "Every 10 days",
  ])
  expect(hoursText({})).toBe("Always")
  expect(
    hoursText({
      "0": [["08:00", "17:00"]],
      "1": [["08:00", "17:00"]],
      "2": [["08:00", "17:00"]],
      "5": [
        ["09:00", "12:00"],
        ["13:00", "15:00"],
      ],
    })
  ).toBe("Mon-Wed 08:00-17:00, Sat 09:00-12:00 and 13:00-15:00")
})

it("says how long an acknowledgement took", () => {
  expect([0, 4, 60, 80, 1440, 1630].map(minutesText)).toEqual([
    "0 min",
    "4 min",
    "1 h",
    "1 h 20 min",
    "1 d",
    "1 d 3 h",
  ])
})

it("finds the alert of a mail in the list of alerts", () => {
  const q = (target: string) => alertSearch({ target, status: "firing" }).q
  expect(q("10.0.0.7, core-01")).toBe("10.0.0.7")
  expect(q("2001:db8::7, core-01")).toBe("2001:db8::7")
  expect(q("shop.example.org:443 (www.example.org)")).toBe("shop.example.org")
})

it("says which mails about turns go out", () => {
  expect(turnMailsText({})).toBe("Off")
  expect(turnMailsText({ workday_mails: true })).toBe("Off")
  expect(turnMailsText({ handover_mail: true })).toBe("Start")
  expect(
    turnMailsText({ before_mail: true, end_mail: true, workday_mails: true })
  ).toBe("Day before, end, in working hours")
})

describe("several rotations", () => {
  const all = (...spans: [string, string][]) =>
    Object.fromEntries(Array.from({ length: 7 }, (_, d) => [String(d), spans]))
  const DAY = { name: "Day", hours: all(["08:00", "20:00"]) }
  const NIGHT = {
    name: "Night",
    hours: all(["00:00", "08:00"], ["20:00", "24:00"]),
  }

  it("have no problem when they share the day", () => {
    expect(rotationHoursProblems([DAY, NIGHT], {})).toEqual([])
    expect(rotationHoursProblems([], {})).toEqual([])
  })

  it("say when nobody is on call, within the hours of the team", () => {
    const late = { name: "Day", hours: all(["10:00", "20:00"]) }
    expect(rotationHoursProblems([late, NIGHT], {})).toEqual([
      "Nobody is on call: Mon-Sun 08:00-10:00.",
    ])
    expect(
      rotationHoursProblems([late, NIGHT], all(["12:00", "16:00"]))
    ).toEqual([])
  })

  it("say when two are on call, and which one counts", () => {
    const long = { name: "Day", hours: all(["08:00", "22:00"]) }
    expect(rotationHoursProblems([NIGHT, long], {})).toEqual([
      "Night and Day are both on call: Mon-Sun 20:00-22:00. Day then counts.",
    ])
  })

  it("one that always counts fills in for the others", () => {
    const always = { name: "Base", hours: {} }
    expect(rotationHoursProblems([always, NIGHT], {})).toEqual([])
    expect(
      rotationHoursProblems([always, { name: "X", hours: {} }], {})
    ).toEqual([
      "Base and X are both on call: Mon-Sun 00:00-24:00. Base then counts.",
    ])
  })

  it("are the newest of each name that has begun", () => {
    const row = (id: string, name: string, starts_on: string) =>
      ({ id, name, starts_on }) as OnCallRotation
    const rows = [
      row("a", "Night", "2027-01-01"),
      row("b", "Day", "2027-01-01"),
      row("c", "Night", "2027-02-01"),
    ]
    const ids = (day?: string) => rotationLines(rows, day).map((r) => r.id)
    expect(ids()).toEqual(["b", "c"])
    expect(ids("2027-01-15")).toEqual(["b", "a"])
  })
})

it("says it when the one who gets the alerts has lost the tenant", () => {
  expect(
    cantReach({
      contact: person("eve"),
      role: "fallback",
      problem: "no_access",
      start: "",
      end: "",
    })
  ).toBe("The account of eve may not open this tenant. Nobody gets the alerts.")
})
