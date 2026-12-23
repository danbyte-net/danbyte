import type { DateTimeSettings, PersonHours } from "@/lib/api"
import {
  addDays,
  daysBetween,
  formatCustom,
  formatDate,
  formatTime,
} from "@/lib/datetime"

// A person's hours and last visit in words, on the reader's own clock.

/** The day `at` falls on for the reader, as `YYYY-MM-DD`. */
const dayOf = (at: Date, s: DateTimeSettings) =>
  formatDate(at, { ...s, date_format: "YYYY-MM-DD" })

/** "at 08:00", "tomorrow at 08:00", "Monday at 08:00" or with the date. */
function whenText(at: Date, s: DateTimeSettings, now: Date): string {
  const days = daysBetween(dayOf(now, s), dayOf(at, s))
  const time = formatTime(at, s)
  if (days === 0) return `at ${time}`
  if (days === 1) return `tomorrow at ${time}`
  if (days < 7) return `${formatCustom(at, { weekday: "long" }, s)} at ${time}`
  return `${formatDate(at, s)} at ${time}`
}

/** "until 16:00" while they are available, else "Back tomorrow at 08:00";
 * "" when that never changes or is not known. The hours beside it are stated
 * in the person's zone: where the reader's clock shows another time, it says
 * whose it is. */
export function changesText(
  hours: Pick<PersonHours, "open" | "changes_at" | "tz">,
  s: DateTimeSettings,
  now = new Date()
): string {
  if (!hours.changes_at || hours.open === null) return ""
  const at = new Date(hours.changes_at)
  const same =
    formatTime(at, s) === formatTime(at, { ...s, timezone: hours.tz })
  const when = whenText(at, s, now) + (same ? "" : ", your time")
  return hours.open ? `until ${when.replace(/^at /, "")}` : `Back ${when}`
}

/** "Now", "5 min ago", "3 h ago", "Yesterday", then the date. */
export function lastSeenText(
  iso: string,
  s: DateTimeSettings,
  now = new Date()
): string {
  const at = new Date(iso)
  const minutes = Math.floor((now.getTime() - at.getTime()) / 60_000)
  // Written once a minute at most, so this is somebody at work.
  if (minutes < 2) return "Now"
  if (minutes < 60) return `${minutes} min ago`
  const today = dayOf(now, s)
  if (dayOf(at, s) === today) return `${Math.floor(minutes / 60)} h ago`
  if (dayOf(at, s) === addDays(today, -1)) return "Yesterday"
  return formatDate(at, s)
}
