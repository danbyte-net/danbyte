import { wallOf, wallStamp } from "@/lib/date-input"
import { addDays, daysBetween } from "@/lib/datetime"
import { weekdayOf } from "@/lib/oncall"
import type { OnCallSpan } from "@/lib/oncall"

// Where the turns are drawn on the on-call calendar. A bar starts and ends at
// its hour, so a handover at 08:00 is a third into the day.

export function mondayOf(day: string): string {
  return addDays(day, -weekdayOf(day))
}

/** A moment's place in the `days` that start on `monday`, 0 to 1, by the clock
 * of the zone the page's times are in. */
export function placeIn(
  monday: string,
  iso: string,
  zone: string,
  days = 7
): number {
  const wall = wallOf(iso, zone)
  if (!wall) return 0
  const minutes =
    Number(wall.time.slice(0, 2)) * 60 + Number(wall.time.slice(3, 5))
  const at = (daysBetween(monday, wall.date) + minutes / 1440) / days
  return Math.min(1, Math.max(0, at))
}

export interface SpanBar {
  span: OnCallSpan
  /** Its team's row. */
  lane: number
  left: number
  width: number
  continuesBefore: boolean
  continuesAfter: boolean
}

/** One week's bars, a row for each team. Time outside the hours is left empty,
 * and so is a gap that has passed: nobody can fill it. */
export function layOutSpans(
  monday: string,
  spans: readonly OnCallSpan[],
  teams: readonly string[],
  zone: string,
  now: number,
  days = 7
): SpanBar[] {
  return spans.flatMap((span) => {
    const lane = teams.indexOf(span.team_id)
    if (lane < 0 || span.state === "off_hours") return []
    if (span.state === "gap" && Date.parse(span.end) <= now) return []
    const left = placeIn(monday, span.start, zone, days)
    const right = placeIn(monday, span.end, zone, days)
    if (right <= left) return []
    return [
      {
        span,
        lane,
        left,
        width: right - left,
        continuesBefore: wallStamp(span.start, zone) < `${monday}T00:00`,
        continuesAfter:
          wallStamp(span.end, zone) > `${addDays(monday, days)}T00:00`,
      },
    ]
  })
}

/** The month a day is in, counted from 0 as `monthCells` takes it. */
export function monthOf(day: string): { year: number; month: number } {
  const [year, month] = day.split("-").map(Number)
  return { year, month: month - 1 }
}

/** The first of the month `by` months on. */
export function shiftMonth(day: string, by: number): string {
  const { year, month } = monthOf(day)
  const at = new Date(Date.UTC(year, month + by, 1))
  return at.toISOString().slice(0, 10)
}
