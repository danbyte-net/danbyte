import type { DateFormat, DateTimeSettings, TimeStyle } from "@/lib/api"
import { addDays, formatDate, isIsoDate } from "@/lib/datetime"

// Reading and writing dates and times the way the person has them set, for
// the three pickers (ui/date-picker, ui/time-picker, ui/date-time-picker).
// Values: a day is `YYYY-MM-DD`, a time of day `HH:MM`, a moment an ISO
// string in UTC. "" is none.

/** A clock on the wall somewhere: a day and a time, no zone. */
export interface Wall {
  date: string
  time: string
}

const pad = (n: number) => String(n).padStart(2, "0")
const MINUTE = 60_000

// ─── Zones ──────────────────────────────────────────────────────────────

const clocks = new Map<string, Intl.DateTimeFormat>()

function clock(zone: string): Intl.DateTimeFormat {
  let fmt = clocks.get(zone)
  if (!fmt) {
    const options: Intl.DateTimeFormatOptions = {
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }
    try {
      fmt = new Intl.DateTimeFormat("en-GB", { ...options, timeZone: zone })
    } catch {
      // A zone this browser does not know: its own, as in lib/datetime.
      fmt = new Intl.DateTimeFormat("en-GB", options)
    }
    clocks.set(zone, fmt)
  }
  return fmt
}

/** How far ahead of UTC a zone is at a moment, in milliseconds. */
export function offsetAt(ms: number, zone: string): number {
  const p: Record<string, number> = {}
  for (const part of clock(zone).formatToParts(new Date(ms)))
    if (part.type !== "literal") p[part.type] = Number(part.value)
  const wall = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second)
  return wall - Math.floor(ms / 1000) * 1000
}

/** What the clock says in a zone at a moment; null for no moment. */
export function wallOf(
  iso: string | null | undefined,
  zone: string
): Wall | null {
  const ms = iso ? Date.parse(iso) : NaN
  if (isNaN(ms)) return null
  const at = new Date(ms + offsetAt(ms, zone)).toISOString()
  return { date: at.slice(0, 10), time: at.slice(11, 16) }
}

/** The moments a zone's clock says this, earliest first: one, none in the
 * hour the clocks skip in spring, two in the hour they repeat in autumn. */
export function momentsOf(wall: Wall, zone: string): string[] {
  const asUtc = Date.parse(`${wall.date}T${wall.time}:00Z`)
  if (isNaN(asUtc)) return []
  const day = 24 * 60 * MINUTE
  const offsets = new Set([
    offsetAt(asUtc - day, zone),
    offsetAt(asUtc + day, zone),
  ])
  return [...offsets]
    .map((off) => ({ ms: asUtc - off, off }))
    .filter(({ ms, off }) => offsetAt(ms, zone) === off)
    .map(({ ms }) => ms)
    .sort((a, b) => a - b)
    .map((ms) => new Date(ms).toISOString())
}

/** The moment this many minutes from now, on the minute. */
export function fromNow(minutes: number): string {
  const now = Math.floor(Date.now() / MINUTE) * MINUTE
  return new Date(now + minutes * MINUTE).toISOString()
}

/** The zone's short name at a moment: "CET", "GMT-5". */
export function zoneName(iso: string, zone: string): string {
  const options = { hour: "2-digit", timeZoneName: "short" } as const
  try {
    return (
      new Intl.DateTimeFormat("en-GB", { ...options, timeZone: zone })
        .formatToParts(new Date(iso))
        .find((p) => p.type === "timeZoneName")?.value ?? zone
    )
  } catch {
    return zone
  }
}

/** Whether the zone's clock says something else than the browser's own. */
export function isOtherZone(iso: string, zone: string): boolean {
  const ms = Date.parse(iso)
  return offsetAt(ms, zone) !== -new Date(ms).getTimezoneOffset() * MINUTE
}

// ─── Writing ────────────────────────────────────────────────────────────

/** "23:00" or "11:00 PM". */
export function writeTime(time: string, style: TimeStyle): string {
  const m = /^(\d{2}):(\d{2})/.exec(time)
  if (!m) return ""
  if (style === "24h") return `${m[1]}:${m[2]}`
  const h = Number(m[1])
  return `${((h + 11) % 12) + 1}:${m[2]} ${h % 24 < 12 ? "AM" : "PM"}`
}

export function writeDate(date: string, s: DateTimeSettings): string {
  return isIsoDate(date) ? formatDate(date, s) : ""
}

export function writeWall(wall: Wall | null, s: DateTimeSettings): string {
  if (!wall) return ""
  return `${writeDate(wall.date, s)} ${writeTime(wall.time, s.time_style)}`
}

// ─── Reading ────────────────────────────────────────────────────────────

const MONTHS = [
  "january",
  "february",
  "march",
  "april",
  "may",
  "june",
  "july",
  "august",
  "september",
  "october",
  "november",
  "december",
]
const NEAR: Record<string, number> = { yesterday: -1, today: 0, tomorrow: 1 }

/** A typed day as `YYYY-MM-DD`: in the person's format (any separator),
 * year first, with a month's name, or a word like "tomorrow". Null when it
 * reads as none - never a guess. */
export function readDate(
  text: string,
  format: DateFormat,
  today: string
): string | null {
  const t = text.trim().toLowerCase().replace(/,/g, " ")
  if (Object.hasOwn(NEAR, t)) return addDays(today, NEAR[t])
  const make = (y: string, m: string | number, d: string) => {
    const iso = `${y}-${pad(Number(m))}-${pad(Number(d))}`
    return isIsoDate(iso) ? iso : null
  }
  let m = /^(\d{4})[-./ ](\d{1,2})[-./ ](\d{1,2})$/.exec(t)
  if (m) return make(m[1], m[2], m[3])
  m = /^(\d{1,2})[-./ ](\d{1,2})[-./ ](\d{4})$/.exec(t)
  if (m)
    return format === "MM/DD/YYYY"
      ? make(m[3], m[1], m[2])
      : make(m[3], m[2], m[1])
  // "23 Dec 2026", "Dec 23 2026".
  m = /^(\d{1,2})[-. ]+([a-z]+)[-. ]+(\d{4})$/.exec(t)
  const flipped = m ? null : /^([a-z]+)[-. ]+(\d{1,2})[-. ]+(\d{4})$/.exec(t)
  if (!m && !flipped) return null
  const [name, day, year] = m ? [m[2], m[1], m[3]] : flipped!.slice(1)
  const month = MONTHS.findIndex((long) => long.startsWith(name))
  return name.length < 3 || month < 0 ? null : make(year, month + 1, day)
}

const TIME = String.raw`(\d{1,2})(?:[:.h](\d{2})(?::\d{2}(?:\.\d+)?)?)?(?:\s*([ap])\.?(?:m\.?)?)?`

/** A typed time of day as `HH:MM`: "23:00", "2300", "23", "11pm",
 * "11:30 PM". Null when it reads as none. */
export function readTime(text: string): string | null {
  const t = text.trim().toLowerCase()
  const packed = /^(\d{1,2})(\d{2})(?:\s*([ap])\.?m\.?)?$/.exec(t)
  const m = packed && t.replace(/\D/g, "").length > 2 ? packed : null
  const p = m ?? new RegExp(`^${TIME}$`).exec(t)
  if (!p) return null
  let h = Number(p[1])
  const min = Number(p[2] || 0)
  if (p[3]) {
    if (h < 1 || h > 12) return null
    h = (h % 12) + (p[3] === "p" ? 12 : 0)
  }
  return h < 24 && min < 60 ? `${pad(h)}:${pad(min)}` : null
}

export interface ReadContext {
  settings: DateTimeSettings
  /** Today where the person is. */
  today: string
  /** The day a time on its own belongs to; today when left out. */
  day?: string
  /** The time a day on its own keeps, when the field has one. */
  time?: string
}

/** A typed day and time. `at` is a pasted moment with its own offset
 * ("2026-12-23T22:00Z"). A day without a time is asked for one. */
export function readDateTime(
  text: string,
  ctx: ReadContext
): Wall | { at: string } | "no-time" | null {
  const t = text.trim()
  if (
    /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?\s*(Z|[+-]\d{2}:?\d{2})$/i.test(
      t
    )
  ) {
    const ms = Date.parse(
      t
        .replace(/^(\S{10}) /, "$1T")
        .replace(/\s+/g, "")
        .replace(/([+-]\d{2})(\d{2})$/, "$1:$2")
    )
    return isNaN(ms)
      ? null
      : { at: new Date(Math.floor(ms / MINUTE) * MINUTE).toISOString() }
  }
  const day = (s: string) => readDate(s, ctx.settings.date_format, ctx.today)
  const whole = day(t)
  if (whole) return ctx.time ? { date: whole, time: ctx.time } : "no-time"
  // "23.12" could be a day as well as a time.
  const alone = /^\d{1,2}\.\d{2}$/.test(t) ? null : readTime(t)
  if (alone) return { date: ctx.day ?? ctx.today, time: alone }
  // The day, then the time - or the other way round.
  const words = t.replace(/^(\d{4}-\d{2}-\d{2})T/i, "$1 ").split(/[\s,]+/)
  for (let i = 1; i < words.length; i++) {
    const [a, b] = [words.slice(0, i), words.slice(i)]
    if (a.at(-1)?.toLowerCase() === "at") a.pop()
    const [head, tail] = [a.join(" "), b.join(" ")]
    const last = day(head) && readTime(tail)
    if (last) return { date: day(head)!, time: last }
    const first = day(tail) && readTime(head)
    if (first) return { date: day(tail)!, time: first }
  }
  return null
}

// ─── Pairs ──────────────────────────────────────────────────────────────

export type PickerKind = "date" | "time" | "datetime"

/** How the two compare: below zero when "to" is before "from". */
function gap(kind: PickerKind, from: string, to: string): number {
  if (kind === "time") return minutesOf(to) - minutesOf(from)
  return Date.parse(to) - Date.parse(from)
}

const minutesOf = (t: string) =>
  Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))

/** Where "to" goes when "from" is picked: along, by the same length. It
 * stays when either was empty or it was before "from" already. */
export function moveTo(
  kind: PickerKind,
  from: string,
  to: string,
  next: string
): string {
  if (!from || !to || !next) return to
  const length = gap(kind, from, to)
  if (isNaN(length) || length < 0) return to
  if (kind === "date")
    return addDays(next, Math.round(length / (24 * 60 * MINUTE)))
  if (kind === "datetime")
    return new Date(Date.parse(next) + length).toISOString()
  // A time of day does not run past midnight.
  const end = minutesOf(next) + length
  return end < 24 * 60 ? `${pad(Math.floor(end / 60))}:${pad(end % 60)}` : to
}

/** What is wrong with a pair, or "". A day may end the day it starts. */
export function pairError(kind: PickerKind, from: string, to: string): string {
  if (!from || !to) return ""
  const length = gap(kind, from, to)
  if (length < 0) return "Ends before it starts."
  return length === 0 && kind !== "date" ? "Ends when it starts." : ""
}
