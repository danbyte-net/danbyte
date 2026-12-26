import * as React from "react"
import { Clock } from "lucide-react"

import { PickerField, PickerFooter } from "@/components/ui/picker-field"
import type { PickerProps } from "@/components/ui/picker-field"
import { readTime, writeTime } from "@/lib/date-input"
import { useDateFormat } from "@/lib/datetime"
import { cn } from "@/lib/utils"

// A time of day: a box to type any minute in and columns to pick from, on the
// person's 12 or 24-hour clock. The value is always 24-hour `HH:MM`. It has no
// day and no zone; a moment is ui/date-time-picker.

const pad = (n: number) => String(n).padStart(2, "0")
const DAY = 24 * 60
const minutesOf = (t: string) =>
  Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5))
export const timeOf = (minutes: number) => {
  const m = ((minutes % DAY) + DAY) % DAY
  return `${pad(Math.floor(m / 60))}:${pad(m % 60)}`
}

export interface TimePickerProps extends PickerProps {
  /** Minutes between the times to pick from. Default 5; any can be typed. */
  step?: number
}

/** `value`, `min` and `max` are `HH:MM` (seconds tolerated). */
export function TimePicker({
  value,
  onChange,
  min,
  max,
  step = 5,
  clearable = true,
  placeholder,
  ...field
}: TimePickerProps) {
  const { settings } = useDateFormat()
  const style = settings.time_style
  const [draft, setDraft] = React.useState<string | null>(null)
  const time = value ? value.slice(0, 5) : ""
  const typed = draft === null ? null : readTime(draft)
  const put = (next: string) => {
    setDraft(null)
    if (next !== time) onChange(next)
  }
  const wrong = (t: string) =>
    min && t < min.slice(0, 5)
      ? `Must be ${writeTime(min, style)} or later.`
      : max && t > max.slice(0, 5)
        ? `Must be ${writeTime(max, style)} or earlier.`
        : ""

  return (
    <PickerField
      {...field}
      text={writeTime(time, style)}
      icon={Clock}
      pick="Pick a time"
      placeholder={placeholder ?? (style === "12h" ? "h:mm AM" : "HH:MM")}
      draft={draft}
      onDraft={setDraft}
      commit={(text) => {
        if (!text.trim()) {
          put("")
          return ""
        }
        const t = readTime(text)
        if (!t)
          return `Can't read “${text.trim()}”. Write it like ${writeTime("14:30", style)}.`
        const problem = wrong(t)
        if (!problem) put(t)
        return problem
      }}
      onStep={(caret, by) => {
        const next = time
          ? timeOf(minutesOf(time) + by * stepAt(writeTime(time, style), caret))
          : "09:00"
        if (!wrong(next)) put(next)
      }}
    >
      {(close) => (
        <>
          <TimeColumns
            value={typed ?? time}
            step={step}
            isOff={(t) => !!wrong(t)}
            onPick={put}
            onDone={close}
          />
          <PickerFooter
            onClear={
              clearable && time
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

/** The minutes one arrow key moves a written time by, for where the caret is:
 * the hour, the minute, or AM/PM. */
export function stepAt(text: string, caret: number): number {
  const colon = text.lastIndexOf(":")
  if (caret <= colon) return 60
  return caret > colon + 3 ? 12 * 60 : 1
}

/** Hour, minute and - on a 12-hour clock - AM/PM, side by side. Up and Down
 * pick the next one in a column, Left and Right change column. */
export function TimeColumns({
  value,
  step,
  isOff,
  onPick,
  onDone,
  base = "09:00",
}: {
  /** `HH:MM`, "" for none. */
  value: string
  step: number
  /** Whether a time cannot be picked. */
  isOff?: (time: string) => boolean
  onPick: (time: string) => void
  /** A minute was clicked, the last thing to pick. */
  onDone?: () => void
  /** Where picking starts when there is no value. */
  base?: string
}) {
  const { settings } = useDateFormat()
  const twelve = settings.time_style === "12h"
  const at = minutesOf(value || base)
  const [h, m] = [Math.floor(at / 60), at % 60]
  const half = h >= 12 ? 12 : 0

  const minutes = Array.from(
    { length: Math.ceil(60 / step) },
    (_, i) => i * step
  )
  // A minute between the steps was typed: it is in the list while it is set.
  if (value && !minutes.includes(m)) {
    minutes.push(m)
    minutes.sort((a, b) => a - b)
  }
  const hours = twelve
    ? Array.from({ length: 12 }, (_, i) => half + i)
    : Array.from({ length: 24 }, (_, i) => i)
  // An hour is off when none of its minutes can be picked; picked, it keeps
  // the minute if it can.
  const inHour = (hour: number) => {
    const all = [m, ...minutes].map((min) => `${pad(hour)}:${pad(min)}`)
    return all.find((t) => !isOff?.(t))
  }
  const pick = (t: string | undefined) => {
    if (t) onPick(t)
  }

  const move = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const columns = [
      ...e.currentTarget.querySelectorAll<HTMLElement>("[role=listbox]"),
    ]
    const i = columns.findIndex((c) => c.contains(e.target as Node))
    const by = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0
    if (!by || i < 0) return
    e.preventDefault()
    columns
      .at((i + by + columns.length) % columns.length)
      ?.querySelector<HTMLElement>("[tabindex='0']")
      ?.focus()
  }

  return (
    <div className="flex gap-1" onKeyDown={move}>
      <Column
        label="Hour"
        values={hours}
        current={h}
        set={!!value}
        display={(v) => (twelve ? String(((v + 11) % 12) + 1) : pad(v))}
        off={(v) => !inHour(v)}
        onPick={(v) => pick(inHour(v))}
      />
      <Column
        label="Minute"
        values={minutes}
        current={m}
        set={!!value}
        display={pad}
        off={(v) => !!isOff?.(`${pad(h)}:${pad(v)}`)}
        onPick={(v) => pick(`${pad(h)}:${pad(v)}`)}
        onClicked={onDone}
      />
      {twelve && (
        <Column
          label="AM or PM"
          title=""
          values={[0, 12]}
          current={half}
          set={!!value}
          display={(v) => (v ? "PM" : "AM")}
          off={(v) => !inHour((h % 12) + v)}
          onPick={(v) => pick(inHour((h % 12) + v))}
        />
      )}
    </div>
  )
}

function Column({
  label,
  title = label === "Minute" ? "Min" : label,
  values,
  current,
  set,
  display,
  off,
  onPick,
  onClicked,
}: {
  label: string
  /** The caption over it, when it is not the label. */
  title?: string
  values: number[]
  current: number
  /** There is a value: `current` is it, not only where picking starts. */
  set: boolean
  display: (v: number) => string
  off: (v: number) => boolean
  onPick: (v: number) => void
  onClicked?: () => void
}) {
  const list = React.useRef<HTMLDivElement>(null)
  // The option Tab lands on: the value, else the nearest before it.
  const start = values.filter((v) => v <= current).at(-1) ?? values[0]

  React.useLayoutEffect(() => {
    // Not `scrollIntoView`, which also scrolls the page behind.
    const el = list.current
    const option = el?.querySelector<HTMLElement>("[tabindex='0']")
    if (el && option)
      el.scrollTop =
        option.offsetTop - el.clientHeight / 2 + option.clientHeight / 2
  }, [start])

  const onKeyDown = (e: React.KeyboardEvent) => {
    const i = values.indexOf(start)
    const open = (from: number, by: number) => {
      for (let k = from; k >= 0 && k < values.length; k += by)
        if (!off(values[k])) return values[k]
    }
    const next =
      e.key === "ArrowDown"
        ? open(i + 1, 1)
        : e.key === "ArrowUp"
          ? open(i - 1, -1)
          : e.key === "Home"
            ? open(0, 1)
            : e.key === "End"
              ? open(values.length - 1, -1)
              : null
    if (next === null) return
    e.preventDefault()
    if (next === undefined) return
    onPick(next)
    requestAnimationFrame(() =>
      list.current?.querySelector<HTMLElement>("[tabindex='0']")?.focus()
    )
  }

  return (
    <div className="flex flex-col">
      <span
        aria-hidden
        className="h-4 pb-1 text-center text-[10px] text-muted-foreground"
      >
        {title}
      </span>
      <div
        ref={list}
        role="listbox"
        aria-label={label}
        onKeyDown={onKeyDown}
        className={cn(
          "relative w-12 overflow-y-auto overscroll-contain rounded-md p-0.5",
          values.length > 2 && "h-52 border border-border"
        )}
      >
        {values.map((v) => {
          const active = set && v === current
          const isOff = off(v)
          return (
            <button
              key={v}
              type="button"
              role="option"
              aria-selected={active}
              aria-disabled={isOff || undefined}
              tabIndex={v === start ? 0 : -1}
              data-start={(label === "Hour" && v === start) || undefined}
              className={cn(
                "num block w-full rounded-[4px] px-1 py-1 text-center text-[12px] outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
                active
                  ? "bg-primary text-primary-foreground"
                  : "hover:bg-accent",
                isOff && "pointer-events-none opacity-30"
              )}
              onClick={(e) => {
                if (isOff) return
                onPick(v)
                // Enter and Space click too; a mouse click is the last word.
                if (e.detail > 0) onClicked?.()
              }}
            >
              {display(v)}
            </button>
          )
        })}
      </div>
    </div>
  )
}
