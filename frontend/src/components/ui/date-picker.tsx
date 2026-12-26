import * as React from "react"
import {
  Calendar as CalendarIcon,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import { PickerField, PickerFooter } from "@/components/ui/picker-field"
import type { PickerProps } from "@/components/ui/picker-field"
import { readDate, writeDate } from "@/lib/date-input"
import { addDays, isIsoDate, useDateFormat } from "@/lib/datetime"
import { cn } from "@/lib/utils"

// A day: a box to type in and a month to pick from, in the person's date
// format and time zone - never the browser's own field, which follows the
// browser's language. A time of day is ui/time-picker, both together
// ui/date-time-picker.

// Monday-first weekday header.
export const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]

/** The 42 days (six Monday-first weeks) a month grid shows for month `m`
 * (0-11) of year `y`, spilling into the months either side. Local dates. */
export function monthCells(y: number, m: number): Date[] {
  const first = new Date(y, m, 1)
  const lead = (first.getDay() + 6) % 7 // days shown from the previous month
  const cells: Date[] = []
  for (let i = 0; i < 42; i++) cells.push(new Date(y, m, 1 - lead + i))
  return cells
}

/** `iso` moved by whole months, on the same day or the month's last. */
function addMonths(iso: string, months: number): string {
  const [y, m, d] = iso.split("-").map(Number)
  const last = new Date(Date.UTC(y, m + months, 0)).getUTCDate()
  return new Date(Date.UTC(y, m - 1 + months, Math.min(d, last)))
    .toISOString()
    .slice(0, 10)
}

const localIso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`

const MONTH_LABEL = new Intl.DateTimeFormat("en-GB", {
  month: "long",
  year: "numeric",
})
const DAY_LABEL = new Intl.DateTimeFormat("en-GB", { dateStyle: "full" })

const WEEKDAY_NAMES = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
]

/** One month of days, `YYYY-MM-DD`. Arrows move by a day or a week, Home and
 * End to the ends of the week, Page Up and Down by a month, with Shift by a
 * year; Enter picks. */
export function MonthGrid({
  selected,
  onPick,
  today,
  min,
  max,
}: {
  selected: string
  onPick: (day: string) => void
  /** Days before `min` or after `max` cannot be picked. */
  min?: string
  max?: string
  /** Today in the *effective display timezone*, not the browser's: a grid
   *  that highlights the browser's today contradicts the value beside it. */
  today: string
}) {
  // The day the keyboard is on; its month is the one shown.
  const [cursor, setCursor] = React.useState(selected || today)
  const grid = React.useRef<HTMLDivElement>(null)
  const follow = React.useRef(false)
  // Typed or set outside while open: show that month.
  React.useEffect(() => {
    if (selected) setCursor(selected)
  }, [selected])
  React.useEffect(() => {
    if (!follow.current) return
    follow.current = false
    grid.current?.querySelector<HTMLElement>("[tabindex='0']")?.focus()
  }, [cursor])

  const [y, m] = cursor.split("-").map(Number)
  // 6 fixed rows keep the popover height stable while paging months.
  const cells = monthCells(y, m - 1)

  const onKeyDown = (e: React.KeyboardEvent) => {
    const weekday = (new Date(`${cursor}T00:00:00Z`).getUTCDay() + 6) % 7
    const to: Record<string, () => string> = {
      ArrowLeft: () => addDays(cursor, -1),
      ArrowRight: () => addDays(cursor, 1),
      ArrowUp: () => addDays(cursor, -7),
      ArrowDown: () => addDays(cursor, 7),
      Home: () => addDays(cursor, -weekday),
      End: () => addDays(cursor, 6 - weekday),
      PageUp: () => addMonths(cursor, e.shiftKey ? -12 : -1),
      PageDown: () => addMonths(cursor, e.shiftKey ? 12 : 1),
    }
    if (!Object.hasOwn(to, e.key)) return
    e.preventDefault()
    follow.current = true
    setCursor(to[e.key]())
  }

  const nav = (label: string, months: number, Icon: typeof ChevronLeft) => (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="size-6 text-muted-foreground"
      aria-label={label}
      onClick={() => setCursor(addMonths(cursor, months))}
    >
      <Icon className="size-4" />
    </Button>
  )
  const month = MONTH_LABEL.format(new Date(y, m - 1, 1))

  return (
    <div>
      <div className="flex items-center justify-between">
        <div className="flex">
          {nav("Previous year", -12, ChevronsLeft)}
          {nav("Previous month", -1, ChevronLeft)}
        </div>
        <div className="text-xs font-medium" aria-live="polite">
          {month}
        </div>
        <div className="flex">
          {nav("Next month", 1, ChevronRight)}
          {nav("Next year", 12, ChevronsRight)}
        </div>
      </div>
      <div
        ref={grid}
        role="grid"
        aria-label={month}
        className="mt-2 text-center"
        onKeyDown={onKeyDown}
      >
        <div role="row" className="grid grid-cols-7">
          {WEEKDAYS.map((d, i) => (
            <div
              key={d}
              role="columnheader"
              aria-label={WEEKDAY_NAMES[i]}
              className="py-1 text-[10px] text-muted-foreground"
            >
              {d}
            </div>
          ))}
        </div>
        {[0, 1, 2, 3, 4, 5].map((week) => (
          <div key={week} role="row" className="grid grid-cols-7">
            {cells.slice(week * 7, week * 7 + 7).map((d) => {
              const iso = localIso(d)
              const isSelected = iso === selected
              const out = (!!min && iso < min) || (!!max && iso > max)
              return (
                <div key={iso} role="gridcell" aria-selected={isSelected}>
                  <button
                    type="button"
                    tabIndex={iso === cursor ? 0 : -1}
                    data-start={iso === cursor || undefined}
                    aria-label={DAY_LABEL.format(d)}
                    aria-current={iso === today ? "date" : undefined}
                    aria-disabled={out || undefined}
                    onClick={() => !out && onPick(iso)}
                    className={cn(
                      "num mx-auto flex size-7 items-center justify-center rounded-md text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring",
                      d.getMonth() !== m - 1
                        ? "text-muted-foreground/50"
                        : "text-foreground",
                      isSelected
                        ? "bg-primary text-primary-foreground"
                        : "hover:bg-accent hover:text-accent-foreground",
                      iso === today &&
                        !isSelected &&
                        "font-semibold text-primary",
                      out && "pointer-events-none opacity-30"
                    )}
                  >
                    {d.getDate()}
                  </button>
                </div>
              )
            })}
          </div>
        ))}
      </div>
    </div>
  )
}

/** `value`, `min` and `max` are `YYYY-MM-DD`. */
export function DatePicker({
  value,
  onChange,
  min,
  max,
  clearable = true,
  placeholder,
  ...field
}: PickerProps) {
  const { settings, today } = useDateFormat()
  const [draft, setDraft] = React.useState<string | null>(null)
  const day = value && isIsoDate(value) ? value : ""
  const typed =
    draft === null ? null : readDate(draft, settings.date_format, today)
  const put = (next: string) => {
    setDraft(null)
    if (next !== day) onChange(next)
  }
  const wrong = (d: string) =>
    min && d < min
      ? `Must be ${writeDate(min, settings)} or later.`
      : max && d > max
        ? `Must be ${writeDate(max, settings)} or earlier.`
        : ""

  return (
    <PickerField
      {...field}
      text={writeDate(day, settings)}
      icon={CalendarIcon}
      pick="Pick a date"
      placeholder={placeholder ?? settings.date_format}
      draft={draft}
      onDraft={setDraft}
      commit={(text) => {
        if (!text.trim()) {
          put("")
          return ""
        }
        const d = readDate(text, settings.date_format, today)
        if (!d)
          return `Can't read “${text.trim()}”. Write it like ${writeDate(today, settings)}.`
        const problem = wrong(d)
        if (!problem) put(d)
        return problem
      }}
      onStep={(_caret, by) => {
        const next = day ? addDays(day, by) : today
        if (!wrong(next)) put(next)
      }}
    >
      {(close) => (
        <>
          <MonthGrid
            selected={typed ?? day}
            today={today}
            min={min}
            max={max}
            onPick={(d) => {
              put(d)
              close()
            }}
          />
          <PickerFooter
            now="Today"
            nowDisabled={!!wrong(today)}
            onNow={() => {
              put(today)
              close()
            }}
            onClear={
              clearable && day
                ? () => {
                    put("")
                    close()
                  }
                : undefined
            }
          />
        </>
      )}
    </PickerField>
  )
}
