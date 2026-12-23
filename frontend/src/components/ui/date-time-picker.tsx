import * as React from "react"
import { CalendarClock } from "lucide-react"

import { Button } from "@/components/ui/button"
import { MonthGrid } from "@/components/ui/date-picker"
import { PickerField, PickerFooter } from "@/components/ui/picker-field"
import { TimeColumns, stepAt } from "@/components/ui/time-picker"
import type { TimePickerProps } from "@/components/ui/time-picker"
import {
  fromNow,
  isOtherZone,
  momentsOf,
  readDateTime,
  wallOf,
  writeDate,
  writeTime,
  writeWall,
  zoneName,
} from "@/lib/date-input"
import type { Wall } from "@/lib/date-input"
import { addDays, useDateFormat } from "@/lib/datetime"

// A moment: a day and a time in one box, the calendar and the clock side by
// side in one popover, in the person's format and time zone. The value is an
// ISO string in UTC, as the API has it.

const MINUTE = 60_000

/** `value`, `min` and `max` are ISO strings; `onChange` hands back one in
 * UTC, on the minute. */
export function DateTimePicker({
  value,
  onChange,
  min,
  max,
  step = 5,
  clearable = true,
  placeholder,
  ...field
}: TimePickerProps) {
  const { settings, today } = useDateFormat()
  const zone = settings.timezone
  const [draft, setDraft] = React.useState<string | null>(null)
  const held = wallOf(value, zone)
  const iso = held ? value! : ""

  const read = (text: string) =>
    readDateTime(text, { settings, today, day: held?.date, time: held?.time })
  const typed = draft === null ? null : read(draft)
  // What the popover shows: the typed text once it reads as something.
  const shown: Wall | null =
    typed && typeof typed === "object"
      ? "at" in typed
        ? wallOf(typed.at, zone)
        : typed
      : held

  const put = (next: string) => {
    setDraft(null)
    if (next !== iso) onChange(next)
  }
  const wrong = (at: string) =>
    min && Date.parse(at) < Date.parse(min)
      ? `Must be ${writeWall(wallOf(min, zone), settings)} or later.`
      : max && Date.parse(at) > Date.parse(max)
        ? `Must be ${writeWall(wallOf(max, zone), settings)} or earlier.`
        : ""
  /** Take a day and a time. Returns what is wrong with them. */
  const putWall = (wall: Wall): string => {
    if (held && wall.date === held.date && wall.time === held.time) {
      put(iso)
      return ""
    }
    const moments = momentsOf(wall, zone)
    if (moments.length === 0)
      return `${writeTime(wall.time, settings.time_style)} doesn't exist on ${writeDate(wall.date, settings)}: the clocks go forward.`
    const problem = wrong(moments[0])
    if (!problem) put(moments[0])
    return problem
  }
  // Picked in the popover. A time that cannot be stands in the box as typed
  // text, where leaving it says why.
  const pick = (wall: Wall) => {
    if (putWall(wall)) setDraft(writeWall(wall, settings))
  }

  const now = fromNow(0)
  /** A time to start from, for a day picked before one: the next step. */
  const soon = () => {
    const t = wallOf(now, zone)!.time
    const at = Number(t.slice(0, 2)) * 60 + Number(t.slice(3))
    const next = Math.min(Math.ceil(at / step) * step, 24 * 60 - step)
    return `${String(Math.floor(next / 60)).padStart(2, "0")}:${String(next % 60).padStart(2, "0")}`
  }

  // Said twice on the night the clocks go back: which one is it.
  const twice = shown ? momentsOf(shown, zone) : []
  const isTwice = twice.length > 1
  const place = zone.split("/").at(-1)!.replaceAll("_", " ")
  const note = !iso
    ? undefined
    : isOtherZone(iso, zone)
      ? `${place} time, ${zoneName(iso, zone)}`
      : momentsOf(held!, zone).length > 1
        ? zoneName(iso, zone)
        : undefined

  return (
    <PickerField
      {...field}
      text={writeWall(held, settings)}
      icon={CalendarClock}
      pick="Pick a date and time"
      placeholder={
        placeholder ??
        `${settings.date_format} ${settings.time_style === "12h" ? "h:mm AM" : "HH:MM"}`
      }
      note={draft === null ? note : undefined}
      draft={draft}
      onDraft={setDraft}
      commit={(text) => {
        if (!text.trim()) {
          put("")
          return ""
        }
        const got = read(text)
        if (got === "no-time")
          return `Add a time, like ${writeTime("14:30", settings.time_style)}.`
        if (!got)
          return `Can't read “${text.trim()}”. Write it like ${writeWall({ date: today, time: "14:30" }, settings)}.`
        if (!("at" in got)) return putWall(got)
        const problem = wrong(got.at)
        if (!problem) put(got.at)
        return problem
      }}
      onStep={(caret, by) => {
        if (!held) {
          if (!wrong(now)) put(now)
          return
        }
        const dateLength = writeDate(held.date, settings).length
        if (caret <= dateLength) {
          const at = momentsOf(
            { ...held, date: addDays(held.date, by) },
            zone
          ).at(0)
          if (at && !wrong(at)) put(at)
          return
        }
        // Real minutes: the clock's own jumps come out right.
        const minutes = stepAt(
          writeTime(held.time, settings.time_style),
          caret - dateLength - 1
        )
        const at = new Date(
          Date.parse(iso) + by * minutes * MINUTE
        ).toISOString()
        if (!wrong(at)) put(at)
      }}
    >
      {(close) => (
        <>
          <div className="flex gap-3">
            <MonthGrid
              selected={shown?.date ?? ""}
              today={today}
              min={wallOf(min, zone)?.date}
              max={wallOf(max, zone)?.date}
              onPick={(date) => pick({ date, time: shown?.time ?? soon() })}
            />
            <TimeColumns
              value={shown?.time ?? ""}
              base={soon()}
              step={step}
              isOff={(time) => {
                const at = momentsOf(
                  { date: shown?.date ?? today, time },
                  zone
                ).at(0)
                return !at || !!wrong(at)
              }}
              onPick={(time) => pick({ date: shown?.date ?? today, time })}
            />
          </div>
          {isTwice && (
            <div className="flex items-center gap-1 text-xs">
              <span className="text-muted-foreground">The clocks go back:</span>
              {twice.map((at) => (
                <Button
                  key={at}
                  type="button"
                  size="sm"
                  variant={at === iso ? "secondary" : "ghost"}
                  aria-pressed={at === iso}
                  className="h-6 px-2 text-xs"
                  onClick={() => put(at)}
                >
                  {zoneName(at, zone)}
                </Button>
              ))}
            </div>
          )}
          <PickerFooter
            now="Now"
            nowDisabled={!!wrong(now)}
            onNow={() => {
              put(now)
              close()
            }}
            onClear={
              clearable && iso
                ? () => {
                    put("")
                    close()
                  }
                : undefined
            }
          >
            {isOtherZone(iso || now, zone) && (
              <span className="text-[11px] text-muted-foreground">{zone}</span>
            )}
          </PickerFooter>
        </>
      )}
    </PickerField>
  )
}
