import { useMemo, useState } from "react"
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  BusinessHours,
  DeviceRoleOption,
  DeviceTypeOption,
  ManufacturerOption,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { patchVersioned, useOpened } from "@/lib/edit-conflict"
import { KINDS, NIGHT, countOf, fieldsFor, kindOf } from "@/lib/problems"
import type {
  ProblemKind,
  ProblemRule,
  RuleField,
  RuleNight,
  RulePick,
  RulePreview,
} from "@/lib/problems"
import { useDebounced } from "@/lib/use-debounced"
import { useSiteOptions } from "@/lib/use-site-options"
import { asRecord } from "@/lib/utils"
import { BusinessHoursField } from "@/components/business-hours-field"
import { IdMultiSelect, withKnown } from "@/components/cells/id-multi-select"
import type { IdOption } from "@/components/cells/id-multi-select"
import {
  Field,
  FormCheckbox,
  FormColumn,
  FormColumns,
  FormCombobox,
  FormFooter,
  FormSection,
  FormSelect,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { ScopeField, useScopeState } from "@/components/local-catalog"
import { useOnCallTeams } from "@/components/oncall/use-oncall"
import { SimpleTable } from "@/components/ui/simple-table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { ProblemObjectLink } from "./badges"
import { PickField } from "./pick-field"
import { problemKey, useRefreshProblems } from "./use-problems"
import { VisibleField } from "./visible-field"

/** Monday to Friday, 08:00 to 16:00. */
const WORKDAYS: BusinessHours = Object.fromEntries(
  [0, 1, 2, 3, 4].map((d) => [String(d), [["08:00", "16:00"]]])
)

const idsOf = (rows: readonly { id: string }[] | undefined) =>
  (rows ?? []).map((r) => r.id)

export function ProblemRuleForm({
  rule,
  team,
  onSaved,
  onCancel,
}: {
  rule?: ProblemRule
  /** The team a new rule starts with. */
  team?: string
  onSaved: () => void
  onCancel: () => void
}) {
  const opened = useOpened(rule)
  const refresh = useRefreshProblems()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const scope = useScopeState(!!rule)

  const [name, setName] = useState(rule?.name ?? "")
  const [enabled, setEnabled] = useState(rule?.enabled ?? true)
  const [teamId, setTeamId] = useState(rule?.team?.id ?? team ?? null)
  const [text, setText] = useState(rule?.text ?? "")
  const [kinds, setKinds] = useState<ProblemKind[]>(rule?.object_types ?? [])
  const [ids, setIds] = useState<
    Record<Exclude<RuleField, "tag_ids">, string[]>
  >({
    site_ids: idsOf(rule?.sites),
    role_ids: idsOf(rule?.roles),
    device_type_ids: idsOf(rule?.device_types),
    manufacturer_ids: idsOf(rule?.manufacturers),
  })
  const [tagIds, setTagIds] = useState(
    () => rule?.tags.map((t) => Number(t.id)) ?? []
  )
  const [picks, setPicks] = useState<RulePick[]>(rule?.picks ?? [])
  const [night, setNight] = useState<RuleNight>(rule?.night ?? "everybody")
  const [hours, setHours] = useState<BusinessHours>(
    rule ? asRecord(rule.hours) : WORKDAYS
  )
  // Null: not chosen yet, so it follows the team.
  const [chosen, setLimited] = useState<boolean | null>(
    rule ? Object.keys(rule.hours).length > 0 : null
  )
  const [visible, setVisible] = useState<ProblemRule["visible"]>(
    rule?.visible ?? ""
  )
  const [groups, setGroups] = useState(
    () => rule?.visible_groups.map((g) => g.id) ?? []
  )

  const offered = fieldsFor(kinds)
  const teams = useOnCallTeams()
  // A team that waits for its own hours is never asked outside them.
  const picked = teams.data?.results.find((t) => t.id === teamId)
  const teamWaits =
    !!picked &&
    picked.outside_hours === "wait" &&
    Object.keys(picked.hours).length > 0
  const limited = chosen ?? !teamWaits
  const sites = useSiteOptions()
  const roles = useQuery({
    queryKey: ["device-roles-picker"],
    queryFn: () => apiAll<DeviceRoleOption>("/api/device-roles/?picker=1"),
    staleTime: 10 * 60_000,
    enabled: offered.includes("role_ids"),
  })
  const types = useQuery({
    queryKey: ["device-types-picker"],
    queryFn: () => apiAll<DeviceTypeOption>("/api/device-types/?picker=1"),
    staleTime: 10 * 60_000,
    enabled: offered.includes("device_type_ids"),
  })
  const makers = useQuery({
    queryKey: ["manufacturers-picker"],
    queryFn: () => apiAll<ManufacturerOption>("/api/manufacturers/?picker=1"),
    staleTime: 10 * 60_000,
    enabled: offered.includes("manufacturer_ids"),
  })

  // What the rule matches. A field that a chosen kind doesn't have is off the
  // form, so it isn't sent either.
  const match = {
    object_types: kinds,
    ...Object.fromEntries(
      (Object.keys(ids) as (keyof typeof ids)[]).map((f) => [
        f,
        offered.includes(f) ? ids[f] : [],
      ])
    ),
    tag_ids: offered.includes("tag_ids") ? tagIds : [],
    picks: picks.map(({ object_type, object_id, exclude }) => ({
      object_type,
      object_id,
      exclude,
    })),
  }
  const empty = kinds.length === 0 && !picks.some((p) => !p.exclude)

  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        enabled,
        team_id: teamId,
        text: text.trim(),
        ...match,
        night,
        hours: limited ? hours : {},
        visible,
        visible_group_ids: visible === "some" ? groups : [],
        ...scope.payload,
      }
      return rule
        ? patchVersioned(`/api/problems/rules/${rule.id}/`, body, opened)
        : api("/api/problems/rules/", {
            method: "POST",
            body: JSON.stringify(body),
          })
    },
    onSuccess: () => {
      toast.success(rule ? `Saved ${name.trim()}` : `Created ${name.trim()}`)
      void refresh()
      onSaved()
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
  })

  const many = (
    field: keyof typeof ids,
    label: string,
    noun: string,
    options: IdOption[],
    known: IdOption[] | undefined
  ) =>
    offered.includes(field) && (
      <Field label={label} error={fieldErrors[field]}>
        <IdMultiSelect
          options={withKnown(options, known)}
          value={ids[field]}
          onChange={(next) => setIds((v) => ({ ...v, [field]: next }))}
          placeholder={`Add ${noun}…`}
          searchPlaceholder={`Search ${label.toLowerCase()}…`}
          emptyText={`No ${label.toLowerCase()}.`}
        />
      </Field>
    )
  const setPicked = (exclude: boolean) => (next: Omit<RulePick, "exclude">[]) =>
    setPicks([
      ...picks.filter((p) => p.exclude !== exclude),
      ...next.map((p) => ({ ...p, exclude })),
    ])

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
          <FormSection title="Rule" card>
            <FormText
              label="Name"
              required
              autoFocus={!rule}
              placeholder="Servers"
              value={name}
              onChange={setName}
              error={fieldErrors.name}
            />
            <FormCombobox
              label="Goes to"
              required
              value={teamId}
              onChange={setTeamId}
              options={withKnown(
                teams.data?.results ?? [],
                rule?.team ? [rule.team] : []
              ).map((t) => ({
                value: t.id,
                label: t.name,
                color: t.color ?? undefined,
                badge: true,
              }))}
              placeholder="Select an on-call team…"
              error={fieldErrors.team_id}
            />
            {scope.show && (
              <ScopeField
                value={scope.scope}
                onChange={scope.setScope}
                error={fieldErrors.owning_site_id}
              />
            )}
            <FormTextarea
              label="Text for the user"
              info="Shown above the form, for example what to try first."
              rows={3}
              value={text}
              onChange={setText}
              error={fieldErrors.text}
            />
            <FormCheckbox
              label="Enabled"
              checked={enabled}
              onChange={setEnabled}
            />
          </FormSection>

          <FormSection title="Responsible for" card>
            {rule?.problem === "limit_gone" && (
              <p role="alert" className="text-[13px] text-destructive">
                What this rule was limited to has been deleted, so it matches
                nothing. Choose something else, or save it without a limit.
              </p>
            )}
            <Field
              label="Kinds of objects"
              error={fieldErrors.object_types}
              group
            >
              <ToggleGroup
                type="multiple"
                variant="outline"
                size="sm"
                className="flex-wrap"
                value={kinds}
                onValueChange={(v) =>
                  // In the order of the table, whatever was pressed first.
                  setKinds(
                    KINDS.map((k) => k.kind).filter((k) => v.includes(k))
                  )
                }
                aria-label="Kinds of objects"
              >
                {KINDS.map((k) => (
                  <ToggleGroupItem key={k.kind} value={k.kind} className="px-3">
                    {k.many}
                  </ToggleGroupItem>
                ))}
              </ToggleGroup>
            </Field>
            {many("site_ids", "Sites", "site", sites.options, rule?.sites)}
            {many(
              "role_ids",
              "Roles",
              "role",
              (roles.data?.results ?? []).map((r) => ({
                id: r.id,
                name: r.name,
                color: r.color,
              })),
              rule?.roles.map((r) => ({ ...r, color: r.color ?? null }))
            )}
            {many(
              "device_type_ids",
              "Device types",
              "device type",
              (types.data?.results ?? []).map((t) => ({
                id: t.id,
                name: t.name,
              })),
              rule?.device_types
            )}
            {many(
              "manufacturer_ids",
              "Manufacturers",
              "manufacturer",
              makers.data?.results ?? [],
              rule?.manufacturers
            )}
            {offered.includes("tag_ids") && (
              <FormTags
                label="Tags"
                value={tagIds}
                onChange={setTagIds}
                error={fieldErrors.tag_ids}
              />
            )}
            <PickField
              label="Also these"
              info="An object chosen here belongs to this rule, also when an earlier rule matches it."
              value={picks.filter((p) => !p.exclude)}
              onChange={setPicked(false)}
              error={fieldErrors.picks}
            />
            <PickField
              label="Except"
              value={picks.filter((p) => p.exclude)}
              onChange={setPicked(true)}
            />
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Matches" card>
            {empty ? (
              <p className="text-[13px] text-muted-foreground">
                Choose kinds of objects, or add single ones.
              </p>
            ) : (
              <Preview body={{ ...match, id: rule?.id }} />
            )}
          </FormSection>

          <FormSection title="When the team is asked" card>
            {rule?.problem === "never_open" && (
              <p role="alert" className="text-[13px] text-destructive">
                These hours and the hours of the team never meet, so nobody can
                report a problem. Change one of them.
              </p>
            )}
            <FormSelect
              label="Reports"
              value={limited ? "hours" : "always"}
              onChange={(v) => setLimited(v === "hours")}
              options={[
                { value: "always", label: "Always at once" },
                { value: "hours", label: "At once in these hours" },
              ]}
            />
            {teamWaits && (
              <p className="text-[13px] text-muted-foreground">
                {picked.name} has its own hours. Nobody is asked outside them.
              </p>
            )}
            {limited && (
              <>
                <BusinessHoursField
                  label="Hours"
                  value={hours}
                  onChange={setHours}
                  error={fieldErrors.hours}
                />
                <FormSelect
                  label="Outside these hours at once"
                  value={night}
                  onChange={(v) => setNight((v ?? "everybody") as RuleNight)}
                  options={NIGHT}
                  error={fieldErrors.night}
                />
              </>
            )}
          </FormSection>

          <FormSection title="While a problem is open" card>
            <VisibleField<ProblemRule["visible"]>
              value={visible}
              onChange={setVisible}
              options={[
                { value: "", label: "As in the settings" },
                { value: "all", label: "Everybody who can see the object" },
                { value: "some", label: "The team and chosen groups" },
              ]}
              groups={groups}
              onGroups={setGroups}
              known={rule?.visible_groups}
              errors={fieldErrors}
            />
          </FormSection>
        </FormColumn>
      </FormColumns>
      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={rule ? "Save changes" : "Create rule"}
        // A saved rule may hold objects the reader can't see: the server knows.
        disabled={!teamId || (!rule && empty)}
        writes={
          rule ? "PATCH /api/problems/rules/{}/" : "POST /api/problems/rules/"
        }
      />
    </form>
  )
}

/** What the rule on the form matches, as it is typed. */
function Preview({ body }: { body: Record<string, unknown> }) {
  const now = JSON.stringify(body)
  const asked = useDebounced(now, 400)
  const q = useQuery({
    queryKey: problemKey("preview", asked),
    queryFn: () =>
      api<RulePreview>("/api/problems/rules/preview/", {
        method: "POST",
        body: asked,
      }),
    placeholderData: keepPreviousData,
    retry: false,
  })
  const kinds = useMemo(
    () =>
      KINDS.flatMap(({ kind }) => {
        const n = q.data?.by_type[kind]
        return n ? [countOf(kind, n)] : []
      }),
    [q.data]
  )
  if (q.isError)
    return (
      <p className="text-[13px] text-muted-foreground">
        The matches can't be counted now.
      </p>
    )
  if (!q.data)
    return <p className="text-[13px] text-muted-foreground">Counting…</p>
  const { count, first, taken_by_earlier: taken } = q.data
  return (
    <div className="grid gap-2">
      <p aria-live="polite" className="num text-[13px]">
        <span className="font-medium">
          {count === 1 ? "1 object" : `${count} objects`}
        </span>
        {kinds.length > 1 && (
          <span className="text-muted-foreground"> {kinds.join(", ")}</span>
        )}
        {taken > 0 && (
          <span className="block text-muted-foreground">
            {taken === count ? "All" : taken} of them go to an earlier rule.
          </span>
        )}
      </p>
      {first.length > 0 && (
        <SimpleTable
          data={first}
          getRowKey={(o) => o.id}
          columns={[
            {
              id: "name",
              header: "Name",
              flex: true,
              cell: (o) => <ProblemObjectLink object={o} />,
            },
            {
              id: "kind",
              header: "Kind",
              cell: (o) => kindOf(o.object_type).one,
            },
          ]}
        />
      )}
      {count > first.length && first.length > 0 && (
        <p className="num text-xs text-muted-foreground">
          The first {first.length} of {count}
        </p>
      )}
    </div>
  )
}
