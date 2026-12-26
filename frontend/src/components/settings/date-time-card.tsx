import type { DateFormat, TimeStyle } from "@/lib/api"
import { FormSelect } from "@/components/forms"
import { LevelCard, useMirrored } from "@/components/settings/levels"
import { ZoneChoice } from "@/components/settings/zone-choice"

const DATE_FORMATS = [
  { value: "YYYY-MM-DD", label: "2026-01-31 (ISO)" },
  { value: "DD.MM.YYYY", label: "31.01.2026" },
  { value: "DD/MM/YYYY", label: "31/01/2026" },
  { value: "MM/DD/YYYY", label: "01/31/2026" },
  { value: "DD MMM YYYY", label: "31 Jan 2026" },
]

const CLOCKS = [
  { value: "24h", label: "24-hour (14:30)" },
  { value: "12h", label: "12-hour (2:30 PM)" },
]

interface DateTime extends Record<string, unknown> {
  date_format: DateFormat
  time_style: TimeStyle
  one_timezone: boolean
  display_timezone: string
}

/** How dates and times read, unless a user picked otherwise. */
export function DateTimeCard() {
  const stores = useMirrored<DateTime>("override_datetime", [
    "date_format",
    "time_style",
    "one_timezone",
    "display_timezone",
  ])
  return (
    <LevelCard<DateTime>
      title="Date & time"
      description="How dates and times are shown. Users can choose their own."
      group="datetime"
      stores={stores}
    >
      {(f) => (
        <>
          <FormSelect
            label="Date format"
            value={f.value.date_format}
            onChange={(v) => v && f.set("date_format", v as DateFormat)}
            options={DATE_FORMATS}
          />
          <FormSelect
            label="Clock"
            value={f.value.time_style}
            onChange={(v) => v && f.set("time_style", v as TimeStyle)}
            options={CLOCKS}
          />
          <ZoneChoice value={f.value} onChange={f.patch} />
        </>
      )}
    </LevelCard>
  )
}
