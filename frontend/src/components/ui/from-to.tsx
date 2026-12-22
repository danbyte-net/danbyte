import type { ComponentType } from "react"

import { DatePicker } from "@/components/ui/date-picker"
import { DateTimePicker } from "@/components/ui/date-time-picker"
import { TimePicker } from "@/components/ui/time-picker"
import type { TimePickerProps } from "@/components/ui/time-picker"
import { moveTo, pairError } from "@/lib/date-input"
import type { PickerKind } from "@/lib/date-input"
import { cn } from "@/lib/utils"

/** The picker of each kind, all with the same props. */
export const PICKERS: Record<PickerKind, ComponentType<TimePickerProps>> = {
  date: DatePicker,
  time: TimePicker,
  datetime: DateTimePicker,
}

export interface PairProps {
  kind: PickerKind
  from: string
  to: string
  onChange: (from: string, to: string) => void
  /** Picking "from" moves "to" along by the same length. Default for days and
   * moments; hours of the day keep their end. */
  keepLength?: boolean
  /** The end may be the next morning: 22:00 to 06:00. */
  overnight?: boolean
}

/** How the two ends of a pair answer each other, for a layout of its own. */
export function pairOf({
  kind,
  from,
  to,
  onChange,
  keepLength = kind !== "time",
  overnight = false,
}: PairProps) {
  return {
    setFrom: (next: string) =>
      onChange(next, keepLength ? moveTo(kind, from, to, next) : to),
    setTo: (next: string) => onChange(from, next),
    /** What is wrong with the pair; it belongs to the end. */
    error: overnight ? "" : pairError(kind, from, to),
  }
}

/** Two pickers on one line, "08:00 to 17:00", for a row or a toolbar. A form
 * has `FormFromTo`, with a label for each. */
export function FromTo({
  label,
  fromPlaceholder,
  toPlaceholder,
  stacked,
  className,
  pickerClassName,
  disabled,
  step,
  clearable,
  ...pair
}: PairProps & {
  /** Names the pair for a screen reader: "Monday". */
  label: string
  fromPlaceholder?: string
  toPlaceholder?: string
  /** One under the other, for a narrow rail. */
  stacked?: boolean
  className?: string
  pickerClassName?: string
  disabled?: boolean
  step?: number
  clearable?: boolean
}) {
  const Picker = PICKERS[pair.kind]
  const { setFrom, setTo, error } = pairOf(pair)
  const shared = { disabled, step, clearable, className: pickerClassName }
  return (
    <div
      className={cn(
        stacked ? "grid gap-1.5" : "flex flex-wrap items-center gap-1.5",
        className
      )}
    >
      <Picker
        {...shared}
        value={pair.from}
        onChange={setFrom}
        placeholder={fromPlaceholder}
        aria-label={`${label} from`}
      />
      {!stacked && <span className="text-xs text-muted-foreground">to</span>}
      <Picker
        {...shared}
        value={pair.to}
        onChange={setTo}
        placeholder={toPlaceholder}
        aria-label={`${label} to`}
        error={error}
      />
    </div>
  )
}
