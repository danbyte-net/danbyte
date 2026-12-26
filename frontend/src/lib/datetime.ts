import { useMemo } from "react"

import type { DateFormat, DateTimeSettings, TimeStyle } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { browserZone, zoneSaid } from "@/lib/zones"

// Date/time formatting per the user's EFFECTIVE display settings (user pref →
// tenant default → deployment default), resolved server-side and read from
// /api/me/ (`me.datetime`). Formats via Intl - no date library.
//
// Components should reach for the `useDateFormat()` hook; the plain functions
// take an explicit settings object for non-hook call sites.

/** Fallback while /api/me/ is loading (or for anonymous pages): ISO + 24h in
 * the browser's own timezone. */
export function defaultDateTimeSettings(): DateTimeSettings {
  return {
    date_format: "YYYY-MM-DD",
    time_style: "24h",
    timezone: browserZone(),
  }
}

// A bare calendar date ("2026-01-31" - lifecycle dates, DRF DateFields). These
// have no instant, so they must NOT be timezone-shifted: 2026-01-31 stays
// 31 Jan regardless of the viewer's timezone.
const DATE_ONLY_RE = /^\d{4}-\d{2}-\d{2}$/

type DateInput = string | number | Date | null | undefined

function toDate(value: DateInput): Date | null {
  if (value === null || value === undefined || value === "") return null
  const d =
    typeof value === "string" && DATE_ONLY_RE.test(value)
      ? new Date(`${value}T00:00:00Z`) // fixed instant, rendered in UTC below
      : new Date(value)
  return isNaN(d.getTime()) ? null : d
}

function zoneFor(value: DateInput, timezone: string): string {
  // Date-only values render in UTC so the calendar day never shifts.
  return typeof value === "string" && DATE_ONLY_RE.test(value)
    ? "UTC"
    : timezone
}

const formatters = new Map<string, Intl.DateTimeFormat>()

/** One formatter per locale and options. Building one is slow, and a list
 * formats a date in every row. */
function formatter(
  locale: string,
  options: Intl.DateTimeFormatOptions
): Intl.DateTimeFormat {
  const key = locale + JSON.stringify(options)
  let fmt = formatters.get(key)
  if (!fmt) {
    fmt = new Intl.DateTimeFormat(locale, options)
    formatters.set(key, fmt)
  }
  return fmt
}

function dateParts(d: Date, timeZone: string) {
  let fmt: Intl.DateTimeFormat
  try {
    fmt = formatter("en-GB", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    })
  } catch {
    // Unknown zone from an older backend/browser - fall back to local.
    fmt = formatter("en-GB", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    })
  }
  const p: Record<string, string> = {}
  for (const part of fmt.formatToParts(d)) p[part.type] = part.value
  return { y: p.year, m: p.month, d: p.day }
}

function monthShort(d: Date, timeZone: string): string {
  try {
    return formatter("en-GB", {
      timeZone,
      month: "short",
    }).format(d)
  } catch {
    return formatter("en-GB", { month: "short" }).format(d)
  }
}

function assembleDate(d: Date, pattern: DateFormat, timeZone: string): string {
  const { y, m, d: dd } = dateParts(d, timeZone)
  switch (pattern) {
    case "DD.MM.YYYY":
      return `${dd}.${m}.${y}`
    case "DD/MM/YYYY":
      return `${dd}/${m}/${y}`
    case "MM/DD/YYYY":
      return `${m}/${dd}/${y}`
    case "DD MMM YYYY":
      return `${dd} ${monthShort(d, timeZone)} ${y}`
    case "YYYY-MM-DD":
    default:
      return `${y}-${m}-${dd}`
  }
}

function assembleTime(d: Date, style: TimeStyle, timeZone: string): string {
  const opts: Intl.DateTimeFormatOptions =
    style === "12h"
      ? { hour: "numeric", minute: "2-digit", hour12: true }
      : { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }
  try {
    return formatter("en-US", { ...opts, timeZone }).format(d)
  } catch {
    return formatter("en-US", opts).format(d)
  }
}

/** "31.01.2026" - per the effective date format + timezone. */
export function formatDate(value: DateInput, s: DateTimeSettings): string {
  const d = toDate(value)
  if (!d) return ""
  return assembleDate(d, s.date_format, zoneFor(value, s.timezone))
}

/** "14:30" or "2:30 PM" - per the effective clock + timezone. */
export function formatTime(value: DateInput, s: DateTimeSettings): string {
  const d = toDate(value)
  if (!d) return ""
  return assembleTime(d, s.time_style, zoneFor(value, s.timezone))
}

/** "31.01.2026 14:30" - date + time in one string. */
export function formatDateTime(value: DateInput, s: DateTimeSettings): string {
  const d = toDate(value)
  if (!d) return ""
  const tz = zoneFor(value, s.timezone)
  return `${assembleDate(d, s.date_format, tz)} ${assembleTime(d, s.time_style, tz)}`
}

/** "2026-12-23 23:00 to 23:30", the day once when it is the same one. In a
 * zone that isn't the computer's it says whose time it is: "… Kyiv time". For
 * a time somebody acts on - a planned change, a maintenance window. */
export function formatSpan(
  from: string,
  to: string | null | undefined,
  s: DateTimeSettings
): string {
  const sameDay = to && formatDate(from, s) === formatDate(to, s)
  const end = to && (sameDay ? formatTime(to, s) : formatDateTime(to, s))
  const zone = zoneSaid(from, s.timezone)
  return `${formatDateTime(from, s)}${end ? ` to ${end}` : ""}${zone && ` ${zone}`}`
}

/** A caller-shaped Intl format - a chart axis wants "14:00" or "3 Feb", not
 * a full timestamp - rendered in the EFFECTIVE timezone. The options are the
 * caller's; the zone never is, so an axis and the rows beside it agree on
 * which hour a point sits in. Bare calendar dates stay on their day. */
export function formatCustom(
  value: DateInput,
  opts: Intl.DateTimeFormatOptions,
  s: DateTimeSettings
): string {
  const d = toDate(value)
  if (!d) return ""
  const timeZone = zoneFor(value, s.timezone)
  opts = withClock(opts, s.time_style)
  try {
    return formatter("en-US", { ...opts, timeZone }).format(d)
  } catch {
    return formatter("en-US", opts).format(d)
  }
}

/** An hour in a caller's options follows the effective clock unless the
 * caller pinned one: "19:00" on 24-hour, "07 PM" on 12-hour. A bare 24-hour
 * hour gets its minutes, or an axis would read "19". */
function withClock(
  opts: Intl.DateTimeFormatOptions,
  style: TimeStyle
): Intl.DateTimeFormatOptions {
  if (!opts.hour || opts.hour12 !== undefined || opts.hourCycle) return opts
  if (style === "12h") return { ...opts, hour12: true }
  return { ...opts, hourCycle: "h23", minute: opts.minute ?? "2-digit" }
}

/** Today's calendar date as `YYYY-MM-DD` **in the given timezone** - the
 * reference point for "overdue", "due today" and calendar highlighting. Using
 * the effective display zone (not the browser's) keeps a Copenhagen team and a
 * Denver team agreeing on which cell is today. */
export function todayIso(timezone: string): string {
  return dayIn(Date.now(), timezone)
}

/** The day a moment falls on in a timezone, as `YYYY-MM-DD`. */
export function dayIn(at: number, timezone: string): string {
  const { y, m, d } = dateParts(new Date(at), timezone)
  return `${y}-${m}-${d}`
}

/** Whole days from `from` to `to`, both bare `YYYY-MM-DD` dates. Negative when
 * `to` is in the past. Compared at UTC midnight, so no DST drift. */
export function daysBetween(from: string, to: string): number {
  const a = Date.parse(`${from}T00:00:00Z`)
  const b = Date.parse(`${to}T00:00:00Z`)
  if (isNaN(a) || isNaN(b)) return 0
  return Math.round((b - a) / 86_400_000)
}

/** Whether `v` is a real `YYYY-MM-DD` calendar date. `Date.parse` alone is
 * not enough: it rolls "2026-02-30" over into March. */
export function isIsoDate(v: string): boolean {
  if (!DATE_ONLY_RE.test(v)) return false
  const t = Date.parse(`${v}T00:00:00Z`)
  return !isNaN(t) && new Date(t).toISOString().slice(0, 10) === v
}

/** A bare `YYYY-MM-DD` date moved by `days` (negative goes back). Counted at
 * UTC midnight, so no DST drift; "" for an invalid date. */
export function addDays(iso: string, days: number): string {
  if (!isIsoDate(iso)) return ""
  const t = Date.parse(`${iso}T00:00:00Z`) + days * 86_400_000
  return new Date(t).toISOString().slice(0, 10)
}

/** The effective settings + bound formatters. Reads `me.datetime` (already
 * resolved user → tenant → deployment on the server). */
export function useDateFormat() {
  const { me } = useMe()
  const settings = me.datetime
  return useMemo(() => {
    const s = settings ?? defaultDateTimeSettings()
    return {
      settings: s,
      /** Today in the effective timezone, as `YYYY-MM-DD`. */
      today: todayIso(s.timezone),
      formatDate: (v: DateInput) => formatDate(v, s),
      formatTime: (v: DateInput) => formatTime(v, s),
      formatDateTime: (v: DateInput) => formatDateTime(v, s),
      formatSpan: (from: string, to?: string | null) => formatSpan(from, to, s),
      /** Intl options of your own, the effective timezone regardless. */
      formatCustom: (v: DateInput, opts: Intl.DateTimeFormatOptions) =>
        formatCustom(v, opts, s),
    }
  }, [settings])
}
