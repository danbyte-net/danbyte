import { expect, it } from "vitest"

import {
  layOutSpans,
  mondayOf,
  placeIn,
  shiftMonth,
} from "@/lib/oncall-calendar"
import type { OnCallSpan } from "@/lib/oncall"

const span = (over: Partial<OnCallSpan>): OnCallSpan => ({
  team_id: "a",
  state: "on",
  contact: null,
  start: "2026-12-21T08:00:00Z",
  end: "2026-12-28T08:00:00Z",
  source: "rotation",
  reason: null,
  shift_id: null,
  instead_of: null,
  ...over,
})
const NOW = Date.parse("2026-12-26T12:00:00Z")
const week = (monday: string, spans: OnCallSpan[]) =>
  layOutSpans(monday, spans, ["a", "b"], "UTC", NOW)

it("splits a turn over the weeks it touches, at its hour", () => {
  const [first] = week("2026-12-21", [span({})])
  expect(first.left).toBeCloseTo(8 / 168)
  expect(first.left + first.width).toBe(1)
  expect(first.continuesBefore).toBe(false)
  expect(first.continuesAfter).toBe(true)
  const [rest] = week("2026-12-28", [span({})])
  expect(rest.left).toBe(0)
  expect(rest.width).toBeCloseTo(8 / 168)
  expect(rest.continuesBefore).toBe(true)
  expect(rest.continuesAfter).toBe(false)
  expect(week("2027-01-04", [span({})])).toEqual([])
})

it("does not run on past a week it fills exactly", () => {
  const [bar] = week("2026-12-21", [
    span({ start: "2026-12-21T00:00:00Z", end: "2026-12-28T00:00:00Z" }),
  ])
  expect(bar).toMatchObject({
    left: 0,
    width: 1,
    continuesBefore: false,
    continuesAfter: false,
  })
})

it("draws gaps ahead, and neither past gaps nor off hours", () => {
  const gap = { state: "gap" as const, team_id: "b" }
  const bars = week("2026-12-21", [
    span({ ...gap, end: "2026-12-22T00:00:00Z" }),
    span({ ...gap, start: "2026-12-27T00:00:00Z" }),
    span({ state: "off_hours" }),
    span({ team_id: "elsewhere" }),
  ])
  expect(bars.map((b) => [b.lane, b.span.start])).toEqual([
    [1, "2026-12-27T00:00:00Z"],
  ])
})

it("places a moment by the reader's clock", () => {
  expect(placeIn("2026-12-21", "2026-12-21T23:00:00Z", "Europe/Paris")).toBe(
    1 / 7
  )
})

it("steps through weeks and months", () => {
  expect(mondayOf("2026-12-27")).toBe("2026-12-21")
  expect(mondayOf("2026-12-21")).toBe("2026-12-21")
  expect(shiftMonth("2026-12-31", 1)).toBe("2027-01-01")
  expect(shiftMonth("2027-01-31", -1)).toBe("2026-12-01")
})

it("lays one day out over its whole width", () => {
  const [bar] = layOutSpans(
    "2026-12-21",
    [span({ end: "2026-12-21T20:00:00Z" })],
    ["a"],
    "UTC",
    NOW,
    1
  )
  expect(bar.left).toBeCloseTo(8 / 24)
  expect(bar.width).toBeCloseTo(12 / 24)
  expect(bar.continuesAfter).toBe(false)
})
