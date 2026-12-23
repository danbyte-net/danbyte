import type { DiscoveryWhy as Why } from "@/lib/api"

const MINUTE = 60_000

/** "in 12 min", "in 3 h 5 min", "in 2 d 4 h". Never less than a minute: what
 * is due says so itself. */
export function untilText(ms: number): string {
  const minutes = Math.max(1, Math.ceil(ms / MINUTE))
  if (minutes < 60) return `in ${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) {
    const rest = minutes % 60
    return rest ? `in ${hours} h ${rest} min` : `in ${hours} h`
  }
  const rest = hours % 24
  return `in ${Math.floor(hours / 24)} d${rest ? ` ${rest} h` : ""}`
}

/** The longest that `untilText` gets while it counts down from here. */
export function widestUntil(everyMinutes: number): string {
  if (everyMinutes < 60) return "in 59 min"
  return everyMinutes < 24 * 60 ? "in 23 h 59 min" : "in 29 d 23 h"
}

/** Milliseconds until the text changes. */
export function nextChange(ms: number): number {
  return ms <= 0 ? 0 : ms % MINUTE || MINUTE
}

/** What the button says instead of a time. */
export function whyShort({ code }: Why): string {
  switch (code) {
    case "off":
      return "off in settings"
    case "no_addresses":
      return "no addresses"
    case "too_large":
      return "prefix too large"
    case "denied":
      return "not allowed"
    case "outpost_down":
      return "Outpost not connected"
    case "outpost_ssh":
      return "not on this Outpost"
    case "outpost_old":
      return "Outpost too old"
    case "scheduler_down":
      return "scheduler not running"
    case "job_off":
      return "job is off"
    default:
      return "last run failed"
  }
}

/** The same in a sentence or two, with what to do about it. */
export function whyLong(
  why: Why,
  engine: string | undefined,
  time: (iso: string) => string
): string {
  const last = why.at ? ` It was last seen on ${time(why.at)}.` : ""
  switch (why.code) {
    case "off":
      return "Address discovery is off for this tenant. An administrator can switch it on in Monitoring → Settings."
    case "no_addresses":
      return "This prefix has no addresses to scan."
    case "too_large":
      return `A /${why.length} is too large to scan. The largest allowed is a /${why.limit}.`
    case "denied":
      return "A deny subnet in Monitoring → Settings covers this prefix."
    case "outpost_down":
      return `The Outpost ${engine ?? ""} scans this prefix and is not connected.${last}`
    case "outpost_ssh":
      return `The Outpost ${engine ?? ""} is reached over SSH. Such an Outpost runs checks but can't discover addresses.`
    case "outpost_old":
      return `The Outpost ${engine ?? ""} runs release ${why.release}, which can't discover addresses. Update it.`
    case "scheduler_down":
      return `The scheduler on the Danbyte server is not running.${
        why.at ? ` Its last job started on ${time(why.at)}.` : ""
      }`
    case "job_off":
      return "The discovery job is switched off on the Danbyte server."
    default:
      return "The last discovery run failed. Its message is on the Jobs page. It tries again every 5 minutes."
  }
}

/** "4 s", "1 min 20 s". */
export function tookText(seconds: number): string {
  if (seconds < 1) return "under 1 s"
  const s = Math.round(seconds)
  if (s < 60) return `${s} s`
  return s % 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s / 60} min`
}

/** "2 new, 1 gone", or that nothing changed. */
export function foundText(last: { new?: number; gone?: number }): string {
  const parts = [
    last.new && `${last.new.toLocaleString()} new`,
    last.gone && `${last.gone.toLocaleString()} gone`,
  ].filter(Boolean)
  return parts.length ? parts.join(", ") : "no changes"
}
