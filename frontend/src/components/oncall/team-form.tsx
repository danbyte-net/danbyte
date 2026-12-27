import { useMemo, useRef, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { BusinessHours } from "@/lib/api"
import { addDays, dayIn, formatDateTime, useDateFormat } from "@/lib/datetime"
import {
  WEEKDAY_NAMES,
  newestRotation,
  nextHandoverDay,
  nextTurns,
  weekdayOf,
} from "@/lib/oncall"
import type { OnCallRotation, OnCallTeam } from "@/lib/oncall"
import { mondayOf } from "@/lib/oncall-calendar"
import { useSaveObject } from "@/lib/save-object"
import { useSiteOptions } from "@/lib/use-site-options"
import { useTimezoneOptions } from "@/lib/use-timezones"
import { asRecord } from "@/lib/utils"
import { BusinessHoursField } from "@/components/business-hours-field"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import {
  Field,
  FormCheckbox,
  FormColor,
  FormColumn,
  FormColumns,
  FormCombobox,
  FormDate,
  FormFooter,
  FormRow,
  FormSection,
  FormSelect,
  FormTags,
  FormText,
  FormTextarea,
  FormTime,
  useFieldErrors,
} from "@/components/forms"
import { dash } from "@/components/cells/dash"
import { SimpleTable } from "@/components/ui/simple-table"
import { MembersField } from "./members-field"
import { useOnCallPeople, useOnCallTeams, useRefreshOnCall } from "./use-oncall"

/** Colors for new teams, in turn, that stay apart on the calendar. */
const TEAM_COLORS = [
  "#2563eb",
  "#16a34a",
  "#d97706",
  "#9333ea",
  "#0891b2",
  "#db2777",
  "#65a30d",
  "#4f46e5",
]

const LENGTHS = [
  { value: "1", label: "Day" },
  { value: "7", label: "Week" },
  { value: "14", label: "Two weeks" },
  { value: "other", label: "Other" },
]

const PREVIEW = 4

/** The rotation's people, whoever is next first: a change starts with the
 * first of the list, and somebody added at the end then changes no turn. */
function upNext(r: OnCallRotation, zone: string, now: number): string[] {
  const ids = r.members.map((m) => m.id)
  const next = nextTurns(r, zone, now, 2).find((t) => Date.parse(t.start) > now)
  const at = next ? ids.indexOf(next.member.id) : 0
  return [...ids.slice(at), ...ids.slice(0, at)]
}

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

export function OnCallTeamForm({
  team,
  onSaved,
  onCancel,
}: {
  team?: OnCallTeam
  onSaved: (t: { id: string }) => void
  onCancel: () => void
}) {
  const teams = useOnCallTeams()
  const { today, settings } = useDateFormat()
  const saveObject = useSaveObject()
  const refresh = useRefreshOnCall()
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const zones = useTimezoneOptions()
  const sites = useSiteOptions()

  const [name, setName] = useState(team?.name ?? "")
  const [picked, setColor] = useState<string | null>(team ? team.color : null)
  const color =
    picked ??
    TEAM_COLORS[(teams.data?.results.length ?? 0) % TEAM_COLORS.length]
  const [description, setDescription] = useState(team?.description ?? "")
  const [siteId, setSiteId] = useState(team?.site?.id ?? null)
  const site = siteId ?? (team ? null : sites.lockedId)
  const [zone, setZone] = useState(team ? team.timezone : settings.timezone)
  /** The clock the handovers are on; the tenant's isn't always known here. */
  const clock = zone || team?.effective_timezone || settings.timezone

  // The rotation this form changes, and the one that will be saved: from
  // another day it is a new one, and the old one stands until then.
  const base = newestRotation(team?.rotations ?? [])
  const [before] = useState(() => (base ? upNext(base, clock, Date.now()) : []))
  const [members, setMembers] = useState(before)
  const [standbysBefore] = useState(() =>
    Object.fromEntries(
      (base?.members ?? []).map((m) => [m.id, m.standby?.id ?? null])
    )
  )
  const [standbys, setStandbys] =
    useState<Record<string, string | null>>(standbysBefore)
  const [length, setLength] = useState(
    LENGTHS.some((l) => l.value === String(base?.turn_days ?? 7))
      ? String(base?.turn_days ?? 7)
      : "other"
  )
  const [days, setDays] = useState(String(base?.turn_days ?? 7))
  const turnDays = length === "other" ? Number(days) : Number(length)
  const [time, setTime] = useState(base?.handover_time.slice(0, 5) ?? "08:00")
  const [start, setStart] = useState(() => {
    if (!base) return mondayOf(today)
    if (base.starts_on > today) return base.starts_on
    return nextHandoverDay(base, clock, Date.now())
  })

  const [hours, setHours] = useState<BusinessHours>(asRecord(team?.hours))
  const [limited, setLimited] = useState(
    Object.keys(team?.hours ?? {}).length > 0
  )
  const [outside, setOutside] = useState<OnCallTeam["outside_hours"]>(
    team?.outside_hours ?? "wait"
  )
  const [step, setStep] = useState(String(team?.step_minutes ?? 15))
  const [second, setSecond] = useState(team?.second?.id ?? null)
  const [then, setThen] = useState<string>(
    team?.skip_second ? "fallback" : team?.second ? "person" : "next"
  )
  const [fallback, setFallback] = useState(team?.fallback.id ?? null)
  const [handoverMail, setHandoverMail] = useState(team?.handover_mail ?? true)
  const [beforeMail, setBeforeMail] = useState(team?.before_mail ?? false)
  const [endMail, setEndMail] = useState(team?.end_mail ?? false)
  const [workdayMails, setWorkdayMails] = useState(team?.workday_mails ?? false)
  const [tagIds, setTagIds] = useState(team?.tags?.map((t) => t.id) ?? [])
  const [customFields, setCustomFields] = useState(team?.custom_fields ?? {})

  const known = useMemo(
    () => [
      ...(base?.members ?? []),
      ...(base?.members ?? []).map((m) => m.standby),
      team?.second,
      team?.fallback,
    ],
    [base, team]
  )
  const people = useOnCallPeople(known)

  const changed =
    !base ||
    members.join() !== before.join() ||
    members.some((m) => (standbys[m] ?? null) !== standbysBefore[m]) ||
    turnDays !== base.turn_days ||
    time !== base.handover_time.slice(0, 5)
  // A rotation that has not begun may be moved to another day.
  const moved = !!base && base.starts_on > today && start !== base.starts_on
  const writesRotation = members.length > 0 && (changed || moved)

  /** The team made by a save whose rotation was then refused: the next try
   * changes it, and doesn't add a second one. */
  const made = useRef<OnCallTeam | null>(null)

  const save = useMutation({
    mutationFn: async () => {
      const target = team ?? made.current
      const saved = await saveObject<OnCallTeam>({
        objectType: "oncall.oncallteam",
        endpoint: "/api/oncall/teams/",
        id: target?.id,
        base: made.current ?? team,
        payload: {
          name: name.trim(),
          color,
          description: description.trim(),
          site_id: site,
          timezone: zone,
          hours: limited ? hours : {},
          outside_hours: outside,
          step_minutes: Number(step),
          handover_mail: handoverMail,
          before_mail: beforeMail,
          end_mail: endMail,
          workday_mails: workdayMails,
          second_id:
            then === "person" && second ? await people.contactId(second) : null,
          skip_second: then === "fallback",
          fallback_id: fallback && (await people.contactId(fallback)),
          tag_ids: tagIds,
          custom_fields: customFields,
        },
      })
      made.current = saved
      if (writesRotation) {
        const ids: string[] = []
        // One at a time: two of them could be the same new contact.
        const standbyIds: (string | null)[] = []
        for (const m of members) {
          ids.push(await people.contactId(m))
          const s = standbys[m]
          standbyIds.push(s ? await people.contactId(s) : null)
        }
        const body = JSON.stringify({
          team_id: saved.id,
          starts_on: start,
          handover_time: time,
          turn_days: turnDays,
          member_ids: ids,
          standby_ids: standbyIds,
        })
        const same = base && (moved || base.starts_on === start) ? base : null
        if (same)
          await api(`/api/oncall/rotations/${same.id}/`, {
            method: "PATCH",
            body,
          })
        else await api("/api/oncall/rotations/", { method: "POST", body })
      }
      return saved
    },
    onSuccess: (saved) => {
      toast.success(team ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
    onSettled: () => {
      void refresh()
      void qc.invalidateQueries({ queryKey: ["contacts-picker"] })
    },
  })

  const preview = nextTurns(
    { starts_on: start, handover_time: time, turn_days: turnDays, members },
    clock,
    Date.now(),
    PREVIEW
  )
  const personOf = (id: string) => {
    const o = people.optionOf(id)
    return (
      <span className="inline-flex items-center gap-1.5">
        {o?.leading}
        {o?.label ?? "…"}
      </span>
    )
  }
  const hasStandby = members.some((m) => standbys[m])
  const inTeamZone = { ...settings, timezone: clock }

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        reset()
        save.mutate()
      }}
    >
      <FormColumns>
        <FormColumn>
          <FormSection title="Team" card>
            <FormText
              label="Name"
              required
              autoFocus={!team}
              placeholder="Network"
              value={name}
              onChange={setName}
              error={fieldErrors.name}
            />
            <FormTextarea
              label="Description"
              rows={2}
              value={description}
              onChange={setDescription}
              error={fieldErrors.description}
            />
            <FormRow>
              <FormColor
                label="Color"
                value={color}
                onChange={setColor}
                error={fieldErrors.color}
              />
              <FormCombobox
                label="Site"
                value={site}
                onChange={setSiteId}
                options={sites.options.map((s) => ({
                  value: s.id,
                  label: s.name,
                }))}
                disabled={!!sites.lockedId}
                noneLabel="All sites"
                placeholder="All sites"
                error={fieldErrors.site_id}
              />
            </FormRow>
            <FormCombobox
              label="Time zone"
              value={zone || null}
              onChange={(v) => setZone(v ?? "")}
              options={zones}
              noneLabel="The tenant's"
              placeholder="The tenant's"
              error={fieldErrors.timezone}
            />
          </FormSection>

          <FormSection title="Hours" card>
            <FormSelect
              label="On call"
              value={limited ? "hours" : "always"}
              onChange={(v) => setLimited(v === "hours")}
              options={[
                { value: "always", label: "Always" },
                { value: "hours", label: "Only in these hours" },
              ]}
            />
            {limited && (
              <>
                <BusinessHoursField
                  label="Hours"
                  value={hours}
                  onChange={setHours}
                  error={fieldErrors.hours}
                />
                <FormSelect
                  label="Outside these hours"
                  value={outside}
                  onChange={(v) =>
                    setOutside(v === "fallback" ? "fallback" : "wait")
                  }
                  options={[
                    { value: "wait", label: "Wait until the hours start" },
                    { value: "fallback", label: "Go to the fallback" },
                  ]}
                  error={fieldErrors.outside_hours}
                />
              </>
            )}
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Rotation" card>
            <MembersField
              value={members}
              onChange={setMembers}
              standbys={standbys}
              onStandby={(person, standby) =>
                setStandbys((s) => ({ ...s, [person]: standby }))
              }
              people={people}
              error={
                base && members.length === 0
                  ? "Add at least one person."
                  : (fieldErrors.member_ids ?? fieldErrors.standby_ids)
              }
            />
            {members.length > 0 && (
              <>
                <FormRow cols={length === "other" ? 3 : 2}>
                  <FormSelect
                    label="Turn length"
                    value={length}
                    onChange={(v) => {
                      setLength(v ?? "7")
                      // Weeks begin on a Monday, shorter turns today.
                      if (!base)
                        setStart(
                          v === "7" || v === "14" ? mondayOf(today) : today
                        )
                    }}
                    options={LENGTHS}
                    error={
                      length === "other" ? undefined : fieldErrors.turn_days
                    }
                  />
                  {length === "other" && (
                    <FormText
                      label="Days"
                      type="number"
                      required
                      min={1}
                      max={90}
                      value={days}
                      onChange={setDays}
                      error={fieldErrors.turn_days}
                    />
                  )}
                  <FormTime
                    label="Handover time"
                    required
                    value={time}
                    onChange={setTime}
                    clearable={false}
                    error={fieldErrors.handover_time}
                  />
                </FormRow>
                <FormRow>
                  {turnDays % 7 === 0 && turnDays > 0 && (
                    <FormSelect
                      label="Handover day"
                      value={String(weekdayOf(start || today))}
                      onChange={(v) =>
                        setStart(
                          onWeekday(start || today, Number(v), today, !base)
                        )
                      }
                      options={WEEKDAY_NAMES.map((label, i) => ({
                        value: String(i),
                        label,
                      }))}
                    />
                  )}
                  <FormDate
                    label={base ? "Change from" : "Start"}
                    required
                    value={start}
                    onChange={setStart}
                    clearable={false}
                    info={
                      base
                        ? "The turns before this day stay as they are."
                        : undefined
                    }
                    error={fieldErrors.starts_on}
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
                      data={preview}
                      getRowKey={(t) => t.start}
                      columns={[
                        {
                          id: "from",
                          header: "From",
                          className: "num",
                          cell: (t) =>
                            `${WEEKDAY_NAMES[weekdayOf(dayIn(Date.parse(t.start), clock))].slice(0, 3)} ${formatDateTime(t.start, inTeamZone)}`,
                        },
                        {
                          id: "person",
                          header: "Person",
                          flex: true,
                          cell: (t) => personOf(t.member),
                        },
                        ...(members.some((m) => standbys[m])
                          ? [
                              {
                                id: "standby",
                                header: "Standby",
                                flex: true,
                                cell: (t: { member: string }) => {
                                  const s = standbys[t.member]
                                  return s ? personOf(s) : dash
                                },
                              },
                            ]
                          : []),
                      ]}
                    />
                  </Field>
                )}
              </>
            )}
          </FormSection>

          <FormSection title="Mails about turns" card>
            <FormCheckbox
              label="The day before"
              checked={beforeMail}
              onChange={setBeforeMail}
            />
            <FormCheckbox
              label="When a turn begins"
              checked={handoverMail}
              onChange={setHandoverMail}
            />
            <FormCheckbox
              label="When a turn ends"
              checked={endMail}
              onChange={setEndMail}
            />
            {(beforeMail || handoverMail || endMail) && (
              <FormCheckbox
                label="Only in working hours"
                info="A mail outside a person's working hours waits until their next workday starts. Without working hours it is Monday to Friday, 08:00 to 17:00. Alerts are always sent at once."
                checked={workdayMails}
                onChange={setWorkdayMails}
              />
            )}
          </FormSection>

          <FormSection title="If nobody acknowledges" card>
            <FormRow>
              <FormText
                label="After (minutes)"
                type="number"
                required
                min={1}
                max={1440}
                value={step}
                onChange={setStep}
                error={fieldErrors.step_minutes}
              />
              <FormSelect
                label={hasStandby ? "After the standby" : "Then"}
                value={then}
                onChange={(v) => setThen(v ?? "next")}
                options={[
                  { value: "next", label: "Next in the rotation" },
                  { value: "person", label: "A person" },
                  { value: "fallback", label: "The fallback" },
                ]}
                error={fieldErrors.skip_second}
              />
            </FormRow>
            {then === "person" && (
              <FormCombobox
                label="Person"
                required
                value={second}
                onChange={setSecond}
                options={people.options}
                tabs={people.tabs}
                placeholder="Select a person…"
                error={fieldErrors.second_id}
              />
            )}
            {members.length > 0 && Number(step) >= 1 && (
              <Field label="Who gets the alert" group>
                <SimpleTable
                  data={[
                    "The person on call",
                    ...(hasStandby ? ["The standby"] : []),
                    ...(then === "next" ? ["Next in the rotation"] : []),
                    ...(then === "person"
                      ? [second ? personOf(second) : "A person"]
                      : []),
                    "The fallback",
                  ]}
                  getRowKey={(_, i) => i}
                  columns={[
                    {
                      id: "when",
                      header: "When",
                      className: "num",
                      cell: (_, i) =>
                        i === 0 ? "At once" : `After ${i * Number(step)} min`,
                    },
                    { id: "who", header: "Who", flex: true, cell: (w) => w },
                  ]}
                />
              </Field>
            )}
          </FormSection>

          <FormSection title="If nobody is on call" card>
            <FormCombobox
              label="Fallback"
              required
              value={fallback}
              onChange={setFallback}
              options={people.options}
              tabs={people.tabs}
              placeholder="Select a person…"
              error={fieldErrors.fallback_id}
            />
          </FormSection>
        </FormColumn>
      </FormColumns>

      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={fieldErrors.tag_ids}
      />
      <CustomFieldInputs
        model="oncallteam"
        value={customFields}
        onChange={setCustomFields}
      />
      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={team ? "Save changes" : "Create team"}
        disabled={
          !fallback ||
          (then === "person" && !second) ||
          (members.length > 0 ? !(turnDays >= 1) || !start : !!base)
        }
        // A save with a rotation makes two requests; the stricter one counts.
        writes={
          writesRotation
            ? "POST /api/oncall/rotations/"
            : "POST /api/oncall/teams/"
        }
      />
    </form>
  )
}
