// Time zones: what a zone's clock says, and whether that is this computer's.

const MINUTE = 60_000

/** The computer's own zone. */
export function browserZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"
}

/** "Kyiv" for `Europe/Kyiv`. */
export function placeOf(zone: string): string {
  return zone.split("/").at(-1)!.replaceAll("_", " ")
}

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

/** "Kyiv time" beside a time that isn't the computer's, else "". */
export function zoneSaid(iso: string, zone: string): string {
  return isOtherZone(iso, zone) ? `${placeOf(zone)} time` : ""
}

/** A repeating window in words, "Every day 21:55-07:00 until 27 Nov", with
 * its zone where that isn't the computer's. "" for a one-off. */
export function repeatText(e: {
  recurrence_summary: string
  timezone: string
  starts_at: string
}): string {
  if (!e.recurrence_summary) return ""
  const zone = e.timezone && zoneSaid(e.starts_at, e.timezone)
  return e.recurrence_summary + (zone ? `, ${zone}` : "")
}
