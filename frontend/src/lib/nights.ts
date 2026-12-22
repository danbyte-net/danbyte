import type { BusinessHours } from "@/lib/api"

// Hours are stored per calendar day, so a night's work is two spans: Monday
// 22:00-24:00 and Tuesday 00:00-06:00. In a form it is one line on Monday that
// ends before it starts.

type Span = [string, string]
const END = "24:00"

/** Seven lists, Monday first. */
const week = (hours: BusinessHours): Span[][] =>
  Array.from({ length: 7 }, (_, d) => {
    const spans = (hours as Partial<BusinessHours>)[String(d)] ?? []
    return spans.map(([start, end]) => [start, end])
  })

const stored = (days: Span[][]): BusinessHours =>
  Object.fromEntries(
    days
      .map((spans, d): [string, Span[]] => [
        String(d),
        spans.sort((a, b) => a[0].localeCompare(b[0])),
      ])
      .filter(([, spans]) => spans.length > 0)
  )

/** Stored hours as a form shows them. Whole days stay as they are. */
export function joinNights(hours: BusinessHours): BusinessHours {
  const given = week(hours)
  const days = week(hours)
  given.forEach((spans, d) => {
    const next = (d + 1) % 7
    const night = spans.find(([start, end]) => end === END && start !== "00:00")
    const morning = given[next].find(
      ([start, end]) => start === "00:00" && end !== END
    )
    if (!night || !morning) return
    days[d] = days[d].map(([start, end]) =>
      start === night[0] ? [start, morning[1]] : [start, end]
    )
    days[next] = days[next].filter(([start]) => start !== "00:00")
  })
  return stored(days)
}

/** A form's hours as they are stored. */
export function splitNights(form: BusinessHours): BusinessHours {
  const days: Span[][] = week({})
  week(form).forEach((spans, d) => {
    for (const [start, end] of spans) {
      if (end >= start) {
        days[d].push([start, end])
        continue
      }
      days[d].push([start, END])
      if (end !== "00:00") days[(d + 1) % 7].push(["00:00", end])
    }
  })
  return stored(days)
}
