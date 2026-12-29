import { Clock, Plus, X } from "lucide-react"

import type { BusinessHours } from "@/lib/api"
import { joinNights, splitNights } from "@/lib/nights"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { FromTo } from "@/components/ui/from-to"
import { Field, FormCombobox } from "@/components/forms"
import { useTimezoneOptions } from "@/lib/use-timezones"

// 0 = Monday, matching the weekday numbering the digest settings already use
// and what the API stores.
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

type Span = [string, string]

const DEFAULT_SPAN: Span = ["08:00", "17:00"]

const preset = (days: number[], spans: Span[]): BusinessHours =>
  Object.fromEntries(
    days.map((d) => [String(d), spans.map((s) => [...s] as Span)])
  )

/** The spans for one day, tolerating the legacy flat pair (`["08:00","17:00"]`
 * instead of `[["08:00","17:00"]]`). The API still accepts that shape on write,
 * so a row authored that way must render as a span here rather than as an
 * empty clock - reading `span[0]` on a flat pair yields a whole string, which
 * the time picker cannot parse. */
function spansOf(raw: unknown): Span[] {
  if (!Array.isArray(raw) || raw.length === 0) return []
  if (typeof raw[0] === "string") return [raw as Span]
  return raw as Span[]
}

const WEEKDAYS = preset([0, 1, 2, 3, 4], [DEFAULT_SPAN])
const ALWAYS = preset([0, 1, 2, 3, 4, 5, 6], [["00:00", "24:00"]])

/** When a party is reachable: spans per day plus the zone the times are in.
 *
 * A day holds a *list* of spans, because a break ("08:00-12:00, 13:00-17:00")
 * is routine for support desks in much of the world. The second span is one
 * click away rather than always on screen, so the common single-span day stays
 * a single row.
 *
 * A night is typed as it is said, "22:00 to 06:00" on the day it starts, and
 * handed back as the two days the API keeps (`lib/nights.ts`). */
export function BusinessHoursField({
  label,
  hint,
  value: kept,
  tz,
  onChange: keep,
  onTzChange,
  error,
}: {
  label: string
  hint?: string
  value: BusinessHours
  /** The zone the hours are in, where the form has no field of its own for
   * it. */
  tz?: string
  onChange: (next: BusinessHours) => void
  onTzChange?: (next: string) => void
  error?: string
}) {
  const timezones = useTimezoneOptions()
  const value = joinNights(
    Object.fromEntries(
      Object.entries(kept).map(([d, raw]) => [d, spansOf(raw)])
    )
  )
  const onChange = (next: BusinessHours) => keep(splitNights(next))

  const setSpans = (day: number, spans: Span[]) => {
    const next = { ...value }
    if (spans.length) next[String(day)] = spans
    else delete next[String(day)]
    onChange(next)
  }
  const editSpan = (day: number, i: number, from: string, to: string) => {
    const spans = spansOf(value[String(day)]).map((s) => [...s] as Span)
    if (!spans[i]) return
    // The API's end of the day, 24:00, has no clock face and shows as 23:59;
    // it stays what it is until another end is picked.
    const end = spans[i][1] === "24:00" && to === "23:59" ? "24:00" : to
    spans[i] = [from || spans[i][0], end || spans[i][1]]
    setSpans(day, spans)
  }
  const anySet = Object.keys(value).length > 0

  return (
    <Field label={label} hint={hint} error={error} group>
      <div className="grid gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-6 px-2 text-[11px]"
            onClick={() => onChange(WEEKDAYS)}
          >
            Mon-Fri 08-17
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-6 px-2 text-[11px]"
            onClick={() => onChange(ALWAYS)}
          >
            24/7
          </Button>
          {anySet && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 px-2 text-[11px] text-muted-foreground"
              onClick={() => onChange({})}
            >
              Clear
            </Button>
          )}
        </div>

        <div className="grid gap-2 rounded-md border border-border p-3">
          {DAYS.map((name, day) => {
            const spans = spansOf(value[String(day)])
            const open = spans.length > 0
            return (
              <div key={name} className="flex items-start gap-2">
                <Checkbox
                  id={`${label}-${name}`}
                  className="mt-1.5"
                  checked={open}
                  onCheckedChange={(on) =>
                    setSpans(day, on ? [[...DEFAULT_SPAN]] : [])
                  }
                />
                <label
                  htmlFor={`${label}-${name}`}
                  className="mt-1 w-9 shrink-0 cursor-pointer text-xs"
                >
                  {name}
                </label>
                {open ? (
                  <div className="grid gap-1">
                    {spans.map((span, i) => (
                      <div key={i} className="flex items-center gap-1.5">
                        <FromTo
                          kind="time"
                          label={name}
                          from={span[0]}
                          to={span[1] === "24:00" ? "23:59" : span[1]}
                          onChange={(from, to) => editSpan(day, i, from, to)}
                          clearable={false}
                          overnight
                          pickerClassName="h-7 w-24 pl-2 text-xs md:text-xs"
                        />
                        {spans.length > 1 ? (
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            className="h-6 w-6 text-muted-foreground"
                            aria-label={`Remove this ${name} span`}
                            onClick={() =>
                              setSpans(
                                day,
                                spans.filter((_, x) => x !== i)
                              )
                            }
                          >
                            <X className="h-3 w-3" />
                          </Button>
                        ) : (
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            className="h-6 w-6 text-muted-foreground"
                            aria-label={`Add a second ${name} span`}
                            title="Add a break"
                            onClick={() =>
                              setSpans(day, [...spans, ["13:00", "17:00"]])
                            }
                          >
                            <Plus className="h-3 w-3" />
                          </Button>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <span className="mt-1 text-xs text-muted-foreground">
                    Closed
                  </span>
                )}
              </div>
            )
          })}
        </div>

        {onTzChange && (
          <FormCombobox
            label="Time zone"
            hint="required once hours are set"
            value={tz || null}
            onChange={(v) => onTzChange(v ?? "")}
            options={timezones}
            noneLabel="Not set"
            placeholder="Select a time zone…"
            searchPlaceholder="Search zones…"
            emptyText="No zones."
          />
        )}
      </div>
    </Field>
  )
}

/** The read side: the one-line summary plus whether they are reachable now.
 * Null `openNow` stays unlabelled - "we don't know their hours" must not look
 * like "closed". */
export function BusinessHoursSummary({
  display,
  openNow,
}: {
  display: string
  openNow: boolean | null
}) {
  if (!display) return <span className="text-muted-foreground">-</span>
  return (
    <span className="flex flex-wrap items-center gap-2">
      <span className="inline-flex items-center gap-1.5">
        <Clock className="h-3.5 w-3.5 text-muted-foreground" />
        {display}
      </span>
      {/* "Available", not "open": the same summary sits on a person's
          contact card and on a provider's support desk. */}
      {openNow !== null && (
        <Badge variant={openNow ? "success" : "secondary"}>
          {openNow ? "Available now" : "Outside hours"}
        </Badge>
      )}
    </span>
  )
}
