import { dash } from "@/components/cells/dash"
import { daysBetween, todayIso, useDateFormat } from "@/lib/datetime"

/** "36 days ago" for a bare day. Counted in days: a day has no hour. */
export function dayAgo(day: string, today: string): string {
  const days = daysBetween(day, today)
  if (days <= 0) return "today"
  return days === 1 ? "yesterday" : `${days} days ago`
}

/** A bare day (`YYYY-MM-DD`) and how long ago that is. */
export function DayCell({ value }: { value: string | null | undefined }) {
  const { formatDate, settings } = useDateFormat()
  if (!value) return dash
  return (
    <span className="num text-xs whitespace-nowrap">
      {formatDate(value)}{" "}
      <span className="text-muted-foreground">
        {dayAgo(value, todayIso(settings.timezone))}
      </span>
    </span>
  )
}

/** Only "36 days ago", the day itself on hover. */
export function DayAgo({ value }: { value: string }) {
  const { formatDate, settings } = useDateFormat()
  return (
    <span className="num" title={formatDate(value)}>
      {dayAgo(value, todayIso(settings.timezone))}
    </span>
  )
}
