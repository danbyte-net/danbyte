import { formatDateTime, useDateFormat } from "@/lib/datetime"

/** The window is kept and compared in UTC. What it is on the reader's own
 * clock follows from today's offset, so summer time is in it. */
export function WindowInUtc({ from, to }: { from: string; to: string }) {
  const { formatTime, settings } = useDateFormat()
  const day = new Date().toISOString().slice(0, 10)
  const at = (time: string) => formatTime(`${day}T${time}:00Z`)
  const noon = `${day}T12:00:00Z`
  const differs =
    formatDateTime(noon, settings) !==
    formatDateTime(noon, { ...settings, timezone: "UTC" })
  return (
    <p className="text-[11px] text-muted-foreground">
      Days and times are in UTC.
      {from && to && differs
        ? ` In your time zone today: ${at(from)} to ${at(to)}.`
        : ""}
    </p>
  )
}
