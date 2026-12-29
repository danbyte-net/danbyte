import { useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { BusinessHours, HolidayCalendar, Paginated } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { rotationHoursProblems, rotationLines } from "@/lib/oncall"
import type { OnCallRotation, OnCallTeam } from "@/lib/oncall"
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
  FormFooter,
  FormRow,
  FormSection,
  FormSelect,
  FormTags,
  FormText,
  FormTextarea,
  showFirstError,
  useFieldErrors,
} from "@/components/forms"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import {
  RotationFields,
  changesTurns,
  draftOf,
  hoursOf,
  isMoved,
  newDraft,
  rotationLacks,
  turnDaysOf,
} from "./rotation-fields"
import type { RotationDraft } from "./rotation-fields"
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

  // The rotations beside each other, each as it will be saved.
  const [rotations, setRotations] = useState<RotationDraft[]>(() => {
    const lines = rotationLines(team?.rotations ?? [])
    return lines.length
      ? lines.map((r) => draftOf(r, clock, today))
      : [newDraft("new-0", today)]
  })
  const [removed, setRemoved] = useState<RotationDraft[]>([])
  const added = useRef(0)
  const several = rotations.length > 1

  const addRotation = () => {
    const key = `new-${++added.current}`
    setRotations((rows) => {
      const only = rows.length === 1 ? rows[0] : null
      // The usual reason for a second one is the night.
      return only && only.when === "always"
        ? [
            { ...only, name: only.name || "Day", when: "daily" },
            newDraft(key, today, {
              name: "Night",
              when: "daily",
              from: "20:00",
              to: "08:00",
              time: "20:00",
            }),
          ]
        : [...rows, newDraft(key, today)]
    })
  }
  const removeRotation = (d: RotationDraft) => {
    setRotations((rows) => rows.filter((x) => x.key !== d.key))
    if (d.base) setRemoved((rows) => [...rows, d])
  }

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
  const [selfAway, setSelfAway] = useState(team?.self_away ?? false)
  const [holidays, setHolidays] = useState(team?.holiday_calendar?.id ?? null)
  const calendars = useQuery({
    queryKey: ["holiday-calendars"],
    queryFn: () =>
      api<Paginated<HolidayCalendar>>(
        "/api/monitoring/holiday-calendars/?page_size=200"
      ),
    // Who may not see them keeps the one that is set.
    retry: false,
  })
  const calendarOptions = (
    calendars.data?.results ??
    (team?.holiday_calendar ? [team.holiday_calendar] : [])
  ).map((c) => ({ value: c.id, label: c.name }))
  const [tagIds, setTagIds] = useState(team?.tags?.map((t) => t.id) ?? [])
  const [customFields, setCustomFields] = useState(team?.custom_fields ?? {})

  const known = useMemo(
    () => [
      ...(team?.rotations ?? []).flatMap((r) => [
        ...r.members,
        ...r.members.map((m) => m.standby),
      ]),
      team?.second,
      team?.fallback,
    ],
    [team]
  )
  const people = useOnCallPeople(known)

  /** Who has the turn of this rotation now, unless somebody took over or a
   * shift counts. */
  const holderOf = (d: RotationDraft) => {
    const now = team?.now
    const line = d.base?.name ?? ""
    if (!d.base || now?.state !== "on" || now.cover) return null
    return (now.rotation ?? "") === line &&
      team?.rotations.some(
        (r) =>
          (r.name ?? "") === line &&
          r.members.some((m) => m.id === now.contact?.id)
      )
      ? now.contact
      : null
  }

  const writesTurns = (d: RotationDraft) =>
    d.members.length > 0 && (changesTurns(d) || isMoved(d, today))
  const isRenamed = (d: RotationDraft) =>
    !!d.base && d.name.trim() !== (d.base.name ?? "")
  const writesRotation =
    removed.length > 0 || rotations.some((d) => writesTurns(d) || isRenamed(d))

  /** The team made by a save whose rotation was then refused: the next try
   * changes it, and doesn't add a second one. */
  const made = useRef<OnCallTeam | null>(null)
  /** What such a save got done of the rotations: the ids it made by key, and
   * the ids it deleted. */
  const madeRotations = useRef(new Map<string, string>())
  const gone = useRef(new Set<string>())
  /** The rotation that was refused; its errors stand with it. */
  const [refused, setRefused] = useState<string | null>(null)

  const saveRotation = async (teamId: string, d: RotationDraft) => {
    const ids: string[] = []
    // One at a time: two of them could be the same new contact.
    const standbyIds: (string | null)[] = []
    for (const m of d.members) {
      ids.push(await people.contactId(m))
      const s = d.standbys[m]
      standbyIds.push(s ? await people.contactId(s) : null)
    }
    const body = JSON.stringify({
      team_id: teamId,
      name: d.name.trim(),
      hours: hoursOf(d),
      starts_on: d.start,
      handover_time: d.time,
      turn_days: turnDaysOf(d),
      member_ids: ids,
      standby_ids: standbyIds,
    })
    const same =
      madeRotations.current.get(d.key) ??
      (d.base && (isMoved(d, today) || d.start <= d.base.starts_on)
        ? d.base.id
        : null)
    if (same)
      await api(`/api/oncall/rotations/${same}/`, { method: "PATCH", body })
    else {
      const row = await api<OnCallRotation>("/api/oncall/rotations/", {
        method: "POST",
        body,
      })
      madeRotations.current.set(d.key, row.id)
    }
  }

  const save = useMutation({
    mutationFn: async () => {
      setRefused(null)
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
          self_away: selfAway,
          holiday_calendar_id: holidays,
          second_id:
            then === "person" && second ? await people.contactId(second) : null,
          skip_second: then === "fallback",
          fallback_id: fallback && (await people.contactId(fallback)),
          tag_ids: tagIds,
          custom_fields: customFields,
        },
      })
      made.current = saved
      for (const d of removed)
        for (const r of team?.rotations ?? [])
          if (
            (r.name ?? "") === (d.base?.name ?? "") &&
            !gone.current.has(r.id)
          ) {
            await api<void>(`/api/oncall/rotations/${r.id}/`, {
              method: "DELETE",
            })
            gone.current.add(r.id)
          }
      // All names first: a new rotation may take the name another one had.
      for (const d of rotations)
        if (d.base && isRenamed(d)) {
          setRefused(d.key)
          await api(`/api/oncall/rotations/${d.base.id}/`, {
            method: "PATCH",
            body: JSON.stringify({ name: d.name.trim() }),
          })
        }
      for (const d of rotations)
        if (writesTurns(d)) {
          setRefused(d.key)
          await saveRotation(saved.id, d)
        }
      setRefused(null)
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

  const personOf = (id: string) => {
    const o = people.optionOf(id)
    return (
      <span className="inline-flex items-center gap-1.5">
        {o?.leading}
        {o?.label ?? "…"}
      </span>
    )
  }
  const filled = rotations.filter((d) => d.members.length > 0)
  const hasStandby = filled.some((d) => d.members.some((m) => d.standbys[m]))
  const hoursProblems = rotationHoursProblems(
    filled.map((d) => ({ name: d.name.trim(), hours: hoursOf(d) })),
    limited ? hours : {}
  )
  const names = rotations.map((d) => d.name.trim().toLowerCase())
  const rotationsReady = rotations.every((d) =>
    d.members.length > 0
      ? Object.keys(rotationLacks(d)).length === 0 &&
        (!several || !!d.name.trim())
      : !d.base && !several
  )
  const sameName = several && new Set(names).size < names.length
  /** What is missing is said once the button was pressed. */
  const [tried, setTried] = useState(false)
  const teamErrors: Partial<Record<string, string>> = {
    ...(refused ? {} : fieldErrors),
    ...(tried && !fallback && { fallback_id: "Select a person." }),
    ...(tried && !second && { second_id: "Select a person." }),
  }
  const ready =
    !!fallback && (then !== "person" || !!second) && rotationsReady && !sameName

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        reset()
        setTried(true)
        if (ready) save.mutate()
        else showFirstError()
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
              error={teamErrors.name}
            />
            <FormTextarea
              label="Description"
              rows={2}
              value={description}
              onChange={setDescription}
              error={teamErrors.description}
            />
            <FormRow>
              <FormColor
                label="Color"
                value={color}
                onChange={setColor}
                error={teamErrors.color}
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
                error={teamErrors.site_id}
              />
            </FormRow>
            <FormCombobox
              label="Time zone"
              value={zone || null}
              onChange={(v) => setZone(v ?? "")}
              options={zones}
              noneLabel="The tenant's"
              placeholder="The tenant's"
              error={teamErrors.timezone}
            />
            <FormCombobox
              label="Holidays"
              info="These days are shown on the calendar. Mails about turns don't count them as workdays."
              value={holidays}
              onChange={setHolidays}
              options={calendarOptions}
              noneLabel="None"
              placeholder="None"
              emptyText="Make a holiday calendar under Monitoring, SLAs."
              error={teamErrors.holiday_calendar_id}
            />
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
              error={teamErrors.fallback_id}
            />
            <FormCheckbox
              label="People can say that they can't be on call"
              info="For their own turn, without asking anybody. Alerts then go to the standby, or else to the fallback. The team gets a mail."
              checked={selfAway}
              onChange={setSelfAway}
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
                  error={teamErrors.hours}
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
                  error={teamErrors.outside_hours}
                />
              </>
            )}
          </FormSection>

          <FormSection title="If nobody acknowledges" card>
            <FormRow>
              <FormText
                label="Minutes per person"
                type="number"
                required
                min={1}
                max={1440}
                value={step}
                onChange={setStep}
                error={teamErrors.step_minutes}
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
                error={teamErrors.skip_second}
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
                error={teamErrors.second_id}
              />
            )}
            {filled.length > 0 && Number(step) >= 1 && (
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
        </FormColumn>

        <FormColumn>
          {rotations.map((d) => (
            <RotationFields
              key={d.key}
              draft={d}
              onChange={(next) =>
                setRotations((rows) =>
                  rows.map((x) => (x.key === d.key ? next : x))
                )
              }
              onRemove={several ? () => removeRotation(d) : undefined}
              several={several}
              people={people}
              clock={clock}
              holder={holderOf(d)}
              holderUntil={team?.now?.next?.start}
              holderStandby={team?.now?.standby}
              errors={{
                ...(refused === d.key ? fieldErrors : {}),
                ...(tried ? rotationLacks(d) : {}),
              }}
            />
          ))}
          {sameName && (
            <p role="alert" className="text-[13px] text-destructive">
              Give each rotation a name of its own.
            </p>
          )}
          {(several || rotations.some((d) => d.when !== "always")) &&
            hoursProblems.map((text) => (
              <p
                key={text}
                role="alert"
                className="text-[13px] text-amber-700 dark:text-amber-400"
              >
                {text}
              </p>
            ))}
          {filled.length > 0 && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="justify-self-start"
              onClick={addRotation}
            >
              <Plus className="h-3.5 w-3.5" /> Add a rotation
            </Button>
          )}
        </FormColumn>
      </FormColumns>

      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={teamErrors.tag_ids}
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
