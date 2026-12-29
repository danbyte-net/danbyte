import { X } from "lucide-react"

import type { BusinessHours, DateTimeSettings } from "@/lib/api"
import { addDays, dayIn, formatDateTime, useDateFormat } from "@/lib/datetime"
import { joinNights, splitNights } from "@/lib/nights"
import {
  WEEKDAY_NAMES,
  lastHandoverDay,
  nextHandoverDay,
  nextTurns,
  weekdayOf,
} from "@/lib/oncall"
import type { OnCallContact, OnCallRotation } from "@/lib/oncall"
import { mondayOf } from "@/lib/oncall-calendar"
import { BusinessHoursField } from "@/components/business-hours-field"
import {
  Field,
  FormDate,
  FormFromTo,
  FormRow,
  FormSection,
  FormSelect,
  FormText,
  FormTime,
} from "@/components/forms"
import { dash } from "@/components/cells/dash"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import { MembersField } from "./members-field"
import type { useOnCallPeople } from "./use-oncall"

const LENGTHS = [
  { value: "1", label: "Day" },
  { value: "7", label: "Week" },
  { value: "14", label: "Two weeks" },
  { value: "other", label: "Other" },
]

const PREVIEW = 4

type When = "always" | "daily" | "weekly"

/** One rotation as the form has it. */
export interface RotationDraft {
  key: string
  /** The one it changes: from another day it becomes a new one, and the old
   * one stands until then. */
  base: OnCallRotation | null
  name: string
  members: string[]
  /** The order it was opened with. */
  before: string[]
  standbys: Record<string, string | null>
  /** A value of LENGTHS. */
  length: string
  days: string
  time: string
  start: string
  when: When
  from: string
  to: string
  weekly: BusinessHours
}

const everyDay = (from: string, to: string): BusinessHours =>
  splitNights(
    Object.fromEntries(
      Array.from({ length: 7 }, (_, d) => [
        String(d),
        [[from, to === "00:00" ? "24:00" : to] as [string, string]],
      ])
    )
  )

/** The hours as they are saved. */
export function hoursOf(d: RotationDraft): BusinessHours {
  if (d.when === "always") return {}
  if (d.when === "weekly") return d.weekly
  return everyDay(d.from, d.to)
}

function whenOf(
  hours: BusinessHours
): Pick<RotationDraft, "when" | "from" | "to" | "weekly"> {
  const days = Object.values(joinNights(hours))
  const [first] = days.at(0) ?? []
  const same =
    days.length === 7 &&
    days.every(
      (d) => d.length === 1 && d[0][0] === first[0] && d[0][1] === first[1]
    )
  return {
    when: days.length === 0 ? "always" : same ? "daily" : "weekly",
    from: same ? first[0] : "08:00",
    to: same ? first[1].replace("24:00", "00:00") : "20:00",
    weekly: hours,
  }
}

export const turnDaysOf = (d: RotationDraft) =>
  Number(d.length === "other" ? d.days : d.length)

/** The rotation's people, whoever is next first: a change starts with the
 * first of the list, and somebody added at the end then changes no turn. */
function upNext(r: OnCallRotation, zone: string, now: number): string[] {
  const ids = r.members.map((m) => m.id)
  const next = nextTurns(r, zone, now, 2).find((t) => Date.parse(t.start) > now)
  const at = next ? ids.indexOf(next.member.id) : 0
  return [...ids.slice(at), ...ids.slice(0, at)]
}

export function draftOf(
  base: OnCallRotation,
  zone: string,
  today: string
): RotationDraft {
  const now = Date.now()
  const before = upNext(base, zone, now)
  const days = String(base.turn_days)
  return {
    key: base.id,
    base,
    name: base.name ?? "",
    members: before,
    before,
    standbys: Object.fromEntries(
      base.members.map((m) => [m.id, m.standby?.id ?? null])
    ),
    length: LENGTHS.some((l) => l.value === days) ? days : "other",
    days,
    time: base.handover_time.slice(0, 5),
    start:
      base.starts_on > today
        ? base.starts_on
        : nextHandoverDay(base, zone, now),
    ...whenOf(base.hours ?? {}),
  }
}

export function newDraft(
  key: string,
  today: string,
  over: Partial<RotationDraft> = {}
): RotationDraft {
  return {
    key,
    base: null,
    name: "",
    members: [],
    before: [],
    standbys: {},
    length: "7",
    days: "7",
    time: "08:00",
    start: mondayOf(today),
    ...whenOf({}),
    ...over,
  }
}

/** What keeps a rotation with people from being saved, by field. */
export function rotationLacks(d: RotationDraft): Record<string, string> {
  if (d.members.length === 0) return {}
  return {
    ...(!(turnDaysOf(d) >= 1) && { turn_days: "At least 1 day." }),
    ...(!d.start && { starts_on: "Choose a day." }),
    ...(d.when === "weekly" &&
      Object.keys(d.weekly).length === 0 && {
        hours: "Choose hours on at least one day.",
      }),
  }
}

/** Whether the order, the people, the length or the hours are other ones. */
export function changesTurns(d: RotationDraft): boolean {
  const { base } = d
  return (
    !base ||
    d.members.join() !== d.before.join() ||
    d.members.some(
      (m) =>
        (d.standbys[m] ?? null) !==
        (base.members.find((x) => x.id === m)?.standby?.id ?? null)
    ) ||
    turnDaysOf(d) !== base.turn_days ||
    d.time !== base.handover_time.slice(0, 5) ||
    JSON.stringify(joinNights(hoursOf(d))) !==
      JSON.stringify(joinNights(base.hours ?? {}))
  )
}

/** One that has not begun may be moved to another day. */
export const isMoved = (d: RotationDraft, today: string) =>
  !!d.base && d.base.starts_on > today && d.start !== d.base.starts_on

/** The day of that weekday near `day`: one to come for a change, and for a new
 * rotation one that has begun, so that somebody is on call at once. */
function onWeekday(
  day: string,
  weekday: number,
  today: string,
  isNew: boolean
) {
  const there = addDays(mondayOf(day), weekday)
  if (isNew) return day <= today && there > today ? addDays(there, -7) : there
  return there < today ? addDays(there, 7) : there
}

/** The people, turns and hours of one rotation. With more than one in the
 * team, each has a name. */
export function RotationFields({
  draft: d,
  onChange,
  onRemove,
  several,
  people,
  clock,
  holder,
  holderUntil,
  holderStandby,
  errors,
}: {
  draft: RotationDraft
  onChange: (next: RotationDraft) => void
  /** Not there for the only one. */
  onRemove?: () => void
  several: boolean
  people: ReturnType<typeof useOnCallPeople>
  /** The clock the handovers are on. */
  clock: string
  /** Who has the turn of this rotation now, by the plan that is saved. */
  holder?: OnCallContact | null
  /** When somebody else is on call, by that plan. */
  holderUntil?: string
  /** The standby of who has the turn now. */
  holderStandby?: OnCallContact | null
  errors: Partial<Record<string, string>>
}) {
  const { settings, today } = useDateFormat()
  const set = (over: Partial<RotationDraft>) => onChange({ ...d, ...over })
  const turnDays = turnDaysOf(d)
  const preview = nextTurns(
    {
      starts_on: d.start,
      handover_time: d.time,
      turn_days: turnDays,
      members: d.members,
    },
    clock,
    Date.now(),
    PREVIEW
  )
  // Until the change begins, who is on call now stays: also somebody the new
  // list leaves out.
  const waits =
    !!holder && preview.length > 0 && Date.parse(preview[0].start) > Date.now()
  const leaves =
    waits &&
    !d.members.some((m) => people.same(m, holder.id)) &&
    (!holderUntil || Date.parse(holderUntil) >= Date.parse(preview[0].start))
  const inTeamZone: DateTimeSettings = { ...settings, timezone: clock }
  const personOf = (id: string) => {
    const o = people.optionOf(id)
    return (
      <span className="inline-flex items-center gap-1.5">
        {o?.leading}
        {o?.label ?? "…"}
      </span>
    )
  }
  return (
    <FormSection title={several && d.name ? d.name : "Rotation"} card>
      {(several || d.name) && (
        <FormText
          label="Name of the rotation"
          required={several}
          placeholder="Night"
          value={d.name}
          onChange={(name) => set({ name })}
          error={errors.name}
        />
      )}
      <MembersField
        value={d.members}
        onChange={(members) => set({ members })}
        standbys={d.standbys}
        onStandby={(person, standby) =>
          set({ standbys: { ...d.standbys, [person]: standby } })
        }
        people={people}
        error={
          (d.base || several) && d.members.length === 0
            ? "Add at least one person."
            : (errors.member_ids ?? errors.standby_ids)
        }
      />
      {(several || d.when !== "always") && (
        <>
          <FormSelect
            label="On call"
            value={d.when}
            onChange={(v) => {
              const when = v as When
              set({
                when,
                // The days start with what the simple choice said.
                ...(when === "weekly" &&
                  d.when === "daily" && { weekly: hoursOf(d) }),
              })
            }}
            options={[
              { value: "always", label: "Always" },
              { value: "daily", label: "The same hours every day" },
              { value: "weekly", label: "Other hours per day" },
            ]}
            error={errors.hours}
          />
          {d.when === "daily" && (
            <FormRow>
              <FormFromTo
                kind="time"
                fromLabel="From"
                toLabel="To"
                required
                from={d.from}
                to={d.to}
                overnight
                onChange={(from, to) =>
                  set({
                    from: from || d.from,
                    to: to || d.to,
                    // The handover goes with the start of the hours, or a
                    // night would be cut in two.
                    ...(from && d.time === d.from && { time: from }),
                  })
                }
              />
            </FormRow>
          )}
          {d.when === "weekly" && (
            <BusinessHoursField
              label="Hours"
              value={d.weekly}
              onChange={(weekly) => set({ weekly })}
            />
          )}
        </>
      )}
      {d.members.length > 0 && (
        <>
          <FormRow cols={d.length === "other" ? 3 : 2}>
            <FormSelect
              label="Turn length"
              value={d.length}
              onChange={(v) => {
                const length = v ?? "7"
                set({
                  length,
                  // Weeks begin on a Monday, shorter turns today.
                  ...(!d.base && {
                    start:
                      length === "7" || length === "14"
                        ? mondayOf(today)
                        : today,
                  }),
                })
              }}
              options={LENGTHS}
              error={d.length === "other" ? undefined : errors.turn_days}
            />
            {d.length === "other" && (
              <FormText
                label="Days"
                type="number"
                required
                min={1}
                max={90}
                value={d.days}
                onChange={(days) => set({ days })}
                error={errors.turn_days}
              />
            )}
            <FormTime
              label="Handover time"
              required
              value={d.time}
              onChange={(time) => set({ time })}
              clearable={false}
              error={errors.handover_time}
            />
          </FormRow>
          <FormRow>
            {turnDays % 7 === 0 && turnDays > 0 && (
              <FormSelect
                label="Handover day"
                value={String(weekdayOf(d.start || today))}
                onChange={(v) =>
                  set({
                    start: onWeekday(
                      d.start || today,
                      Number(v),
                      today,
                      !d.base
                    ),
                  })
                }
                options={WEEKDAY_NAMES.map((label, i) => ({
                  value: String(i),
                  label,
                }))}
              />
            )}
            <FormDate
              label={d.base ? "Change from" : "Start"}
              required
              value={d.start}
              onChange={(start) => set({ start })}
              clearable={false}
              info={
                d.base
                  ? "The turns before this day stay as they are."
                  : undefined
              }
              error={errors.starts_on}
            />
          </FormRow>
          {preview.length > 0 && (
            <Field
              label={
                Date.parse(preview[0].start) > Date.now()
                  ? "First turns"
                  : "Next turns"
              }
              group
            >
              <SimpleTable
                data={
                  waits
                    ? [{ member: holder.id, start: "", end: "" }, ...preview]
                    : preview
                }
                getRowKey={(t) => t.start}
                columns={[
                  {
                    id: "from",
                    header: "From",
                    className: "num",
                    cell: (t) =>
                      t.start === "" ? (
                        <Badge variant="success">Now</Badge>
                      ) : (
                        `${WEEKDAY_NAMES[weekdayOf(dayIn(Date.parse(t.start), clock))].slice(0, 3)} ${formatDateTime(t.start, inTeamZone)}`
                      ),
                  },
                  {
                    id: "person",
                    header: "Person",
                    flex: true,
                    cell: (t) => personOf(t.member),
                  },
                  ...(d.members.some((m) => d.standbys[m]) ||
                  (waits && holderStandby)
                    ? [
                        {
                          id: "standby",
                          header: "Standby",
                          flex: true,
                          cell: (t: { member: string; start: string }) => {
                            const s =
                              t.start === ""
                                ? holderStandby?.id
                                : d.standbys[t.member]
                            return s ? personOf(s) : dash
                          },
                        },
                      ]
                    : []),
                ]}
              />
              {leaves && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
                  <span>
                    {holder.name} stays on call until{" "}
                    <span className="num">
                      {formatDateTime(preview[0].start, inTeamZone)}
                    </span>
                    .
                  </span>
                  <Button
                    type="button"
                    size="xs"
                    variant="outline"
                    onClick={() =>
                      set({
                        start: lastHandoverDay(
                          {
                            starts_on: d.start,
                            handover_time: d.time,
                            turn_days: turnDays,
                          },
                          clock,
                          Date.now()
                        ),
                      })
                    }
                  >
                    Change now
                  </Button>
                </div>
              )}
            </Field>
          )}
        </>
      )}
      {onRemove && (
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="justify-self-start text-muted-foreground"
          onClick={onRemove}
        >
          <X className="h-3.5 w-3.5" /> Remove this rotation
        </Button>
      )}
    </FormSection>
  )
}
