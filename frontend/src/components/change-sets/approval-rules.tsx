import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  ApprovalKind,
  ApprovalRule,
  ApprovalRuleOptions,
  ApprovalStuck,
  ChangeSetField,
  TenantSettings,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { RowActions } from "@/components/row-actions"
import { IdMultiSelect } from "@/components/cells/id-multi-select"
import type { IdOption } from "@/components/cells/id-multi-select"
import {
  Field,
  FormCombobox,
  FormRow,
  FormSelect,
  useFieldErrors,
} from "@/components/forms"
import { useTenantSettings } from "@/components/settings/levels"
import { SettingsCard } from "@/components/settings/settings-card"
import { Stuck } from "@/components/change-sets/stuck"
import { FIELD_LABELS, RISKS } from "@/components/change-sets/plan"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { InfoTip } from "@/components/ui/info-tip"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"

// Tenant policy, Change sets: when they need approval and by whom
// (docs/features/change-sets.md#approval-rules).

const URL = "/api/change-sets/rules/"
const KEY = ["approval-rules"]

const WHEN: { value: ApprovalRule["when"]; label: string }[] = [
  { value: "always", label: "Always" },
  { value: "sites", label: "Changes something at a site" },
  { value: "types", label: "Changes a type of object" },
  { value: "tags", label: "Changes something with a tag" },
  { value: "roles", label: "Changes something with a device role" },
  { value: "risk", label: "Risk is at least" },
  { value: "deletes", label: "Deletes something" },
]

const people = (n: number) => `${n} ${n === 1 ? "user" : "users"}`

function needs(n: number, group: string) {
  if (!n) return <span className="text-muted-foreground">-</span>
  return group ? `${people(n)} from ${group}` : people(n)
}

export function ApprovalRulesCard() {
  const qc = useQueryClient()
  const rules = useQuery({
    queryKey: KEY,
    queryFn: () => api<ApprovalRule[]>(URL),
  })
  const [editing, setEditing] = useState<ApprovalRule | "new" | null>(null)
  const [deleting, setDeleting] = useState<ApprovalRule | null>(null)
  const remove = useMutation({
    mutationFn: (r: ApprovalRule) =>
      api<null>(`${URL}${r.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      setDeleting(null)
      void qc.invalidateQueries({ queryKey: KEY })
      void qc.invalidateQueries({ queryKey: ["change-sets"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const rows = rules.data ?? []
  const business = rows.some((r) => r.business > 0)
  /** What a set must say before a business approval; null: the default. */
  const settings = useTenantSettings()
  const chosen = settings.data?.change_set_fields ?? DEFAULT_FIELDS
  const { mutate: saveFields, isPending: saving } = useMutation({
    mutationFn: (change_set_fields: ChangeSetField[]) =>
      api<TenantSettings>("/api/tenant-settings/", {
        method: "PUT",
        body: JSON.stringify({ change_set_fields }),
      }),
    onSuccess: (data) => {
      qc.setQueryData(["tenant-settings"], data)
      toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })

  const columns: SimpleColumn<ApprovalRule>[] = [
    {
      id: "when",
      header: "When",
      flex: true,
      cell: (r) => (
        <span className="grid gap-0.5">
          <span className="font-medium">{r.condition}</span>
          {r.problem && (
            <span className="whitespace-normal text-destructive">
              {r.problem}
            </span>
          )}
          {r.stuck.map((s) => (
            <Stuck key={s.text} stuck={s} />
          ))}
        </span>
      ),
    },
    {
      id: "technical",
      header: "Technical approval",
      cell: (r) => needs(r.technical, r.technical_group_name),
    },
    {
      id: "business",
      header: "Business approval",
      cell: (r) => needs(r.business, r.business_group_name),
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (r) => (
        <RowActions
          onEdit={() => setEditing(r)}
          onDelete={() => setDeleting(r)}
        />
      ),
    },
  ]

  return (
    <SettingsCard
      title="Approval rules"
      badge={
        <InfoTip>
          <span className="grid gap-1.5">
            <span>
              All rules that match a change set count. The strictest one
              decides.
            </span>
            <span>
              Technical approval: from a user who can make the changes. Business
              approval: from a user who decides if and when they go live. This
              user does not need edit permission.
            </span>
            <span>Nobody can approve a change set they worked on.</span>
            <span>
              If a rule names a group, only its members can approve. A superuser
              outside the group can't.
            </span>
          </span>
        </InfoTip>
      }
      description="Which change sets need approval."
      layout="plain"
    >
      <div className="grid gap-4">
        {rules.isError ? (
          <QueryError error={rules.error} />
        ) : rules.isLoading ? (
          <Loading />
        ) : (
          <SimpleTable
            columns={columns}
            data={rows}
            getRowKey={(r) => r.id}
            empty="No rules. Change sets need no approval."
          />
        )}
        <div>
          <Button variant="outline" size="sm" onClick={() => setEditing("new")}>
            <Plus className="h-3.5 w-3.5" /> Add rule
          </Button>
        </div>
        {business && (
          <fieldset className="grid gap-2">
            <legend className="mb-2 text-xs font-medium">
              Comes before the business approval
            </legend>
            <div className="flex flex-wrap gap-x-5 gap-y-2">
              {(Object.keys(FIELD_LABELS) as ChangeSetField[]).map((f) => (
                <label
                  key={f}
                  className="flex items-center gap-2 text-[13px] whitespace-nowrap"
                >
                  <Checkbox
                    checked={chosen.includes(f)}
                    disabled={saving}
                    onCheckedChange={(on) =>
                      saveFields(
                        on ? [...chosen, f] : chosen.filter((x) => x !== f)
                      )
                    }
                  />
                  {FIELD_LABELS[f]}
                </label>
              ))}
            </div>
          </fieldset>
        )}
      </div>
      {editing && (
        <RuleDialog
          rule={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title="Delete this rule?"
        description={
          deleting &&
          (rows.length === 1
            ? "This is the only rule. Change sets then need no approval."
            : deleting.condition)
        }
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </SettingsCard>
  )
}

const DEFAULT_FIELDS: ChangeSetField[] = ["description", "risk", "planned"]

const PEOPLE = [
  { value: "0", label: "Not needed" },
  ...[1, 2, 3, 4, 5].map((n) => ({ value: String(n), label: people(n) })),
]

function RuleDialog({
  rule,
  onClose,
}: {
  /** Present = edit. */
  rule?: ApprovalRule
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [when, setWhen] = useState<ApprovalRule["when"]>(rule?.when ?? "always")
  const [match, setMatch] = useState<string[]>(rule?.match ?? [])
  const [ask, setAsk] = useState({
    technical: rule?.technical ?? 1,
    business: rule?.business ?? 0,
  })
  const [group, setGroup] = useState({
    technical: rule?.technical_group ?? null,
    business: rule?.business_group ?? null,
  })
  const { fieldErrors, handleApiError } = useFieldErrors()
  const options = useQuery({
    queryKey: [...KEY, "options"],
    queryFn: () => api<ApprovalRuleOptions>(`${URL}options/`),
  })
  const save = useMutation({
    mutationFn: () =>
      api<ApprovalRule>(rule ? `${URL}${rule.id}/` : URL, {
        method: rule ? "PATCH" : "POST",
        body: JSON.stringify({
          when,
          match: when === "always" || when === "deletes" ? [] : match,
          technical: ask.technical,
          business: ask.business,
          technical_group: ask.technical ? group.technical : null,
          business_group: ask.business ? group.business : null,
        }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: KEY })
      void qc.invalidateQueries({ queryKey: ["change-sets"] })
      void qc.invalidateQueries({ queryKey: ["change-set"] })
      onClose()
    },
    onError: (e) => {
      if (handleApiError(e)) apiErrorToast(e)
    },
  })
  const make = useMutation({
    mutationFn: () =>
      api<{ id: number; name: string }>(`${URL}group/`, { method: "POST" }),
    onSuccess: async (made) => {
      await qc.invalidateQueries({ queryKey: [...KEY, "options"] })
      setGroup((g) => ({ ...g, business: made.id }))
      toast.success(`Created ${made.name}`)
    },
    onError: (e) => apiErrorToast(e),
  })
  const complete =
    (when === "always" || when === "deletes" || match.length > 0) &&
    ask.technical + ask.business > 0

  /** So many people, and from where; how many there are to ask. */
  const kind = (k: ApprovalKind, label: string) => {
    const o = options.data
    const able =
      group[k] === null ? o?.anybody : o?.groups.find((g) => g.id === group[k])
    return (
      <div className="grid gap-1.5">
        <FormRow>
          <FormSelect
            label={label}
            value={String(ask[k])}
            onChange={(v) => setAsk((a) => ({ ...a, [k]: Number(v) }))}
            options={PEOPLE}
            error={fieldErrors[k]}
          />
          {ask[k] > 0 && (
            <FormCombobox
              label="From"
              value={group[k] === null ? null : String(group[k])}
              onChange={(v) =>
                setGroup((g) => ({ ...g, [k]: v ? Number(v) : null }))
              }
              noneLabel="Everyone with permission"
              placeholder="Everyone with permission"
              info="Only members of the group can approve, also not a superuser outside it. Nobody can approve their own change set, so the group needs at least two members."
              options={groupOptions(o?.groups ?? [], k)}
              error={fieldErrors[`${k}_group`]}
            />
          )}
        </FormRow>
        {ask[k] > 0 && able && able[k] < ask[k] && (
          <WhyNobody kind={k} group={group[k]} people={ask[k]} />
        )}
        {ask[k] > 0 && ask[k] === 1 && able?.only_you.includes(k) && (
          <p className="text-[13px] text-muted-foreground">
            Only you can approve this, so nobody can approve your own change
            sets.
          </p>
        )}
        {k === "business" && ask.business > 0 && o?.group_to_make && (
          <div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={make.isPending}
              onClick={() => make.mutate()}
            >
              {make.isPending
                ? "Creating…"
                : `Create the group ${o.group_to_make}`}
            </Button>
          </div>
        )}
      </div>
    )
  }

  return (
    <Dialog open onOpenChange={(o) => !o && !save.isPending && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>
            {rule ? "Edit approval rule" : "Add approval rule"}
          </DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (complete && !save.isPending) save.mutate()
          }}
        >
          <FormSelect
            label="When"
            value={when}
            onChange={(v) => {
              setWhen(v as ApprovalRule["when"])
              setMatch(v === "risk" ? ["high"] : [])
            }}
            options={WHEN}
            error={when === "always" ? undefined : fieldErrors.when}
          />
          <Match
            when={when}
            value={match}
            onChange={setMatch}
            types={options.data?.types ?? []}
            error={fieldErrors.match}
          />
          {kind("technical", "Technical approval")}
          {kind("business", "Business approval")}
          <div className="mt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={onClose}
              disabled={save.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={!complete || save.isPending}>
              {save.isPending ? "Saving…" : rule ? "Save" : "Add"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** This tenant's groups first, those who can approve on top; then the groups
 * without a right here, for one that is about to get it. */
function groupOptions(groups: ApprovalRuleOptions["groups"], k: ApprovalKind) {
  const verb = k === "technical" ? "approve" : "decide"
  return [...groups]
    .sort(
      (a, b) =>
        Number(b.here) - Number(a.here) || Number(b[k] > 0) - Number(a[k] > 0)
    )
    .map((g) => ({
      value: String(g.id),
      label: g.name,
      group: g.here ? "Groups of this tenant" : "No permissions in this tenant",
      hint: g.made_for
        ? `Created for ${g.made_for}`
        : g[k]
          ? `${g[k]} can ${verb}`
          : `Nobody can ${verb} yet`,
    }))
}

function WhyNobody({
  kind,
  group,
  people: n,
}: {
  kind: ApprovalKind
  group: number | null
  people: number
}) {
  const q = useQuery({
    queryKey: [...KEY, "why", kind, group, n],
    queryFn: () =>
      api<{ stuck: ApprovalStuck | null }>(
        `${URL}why/?kind=${kind}&people=${n}&group=${group ?? ""}`
      ),
  })
  return q.data?.stuck ? <Stuck stuck={q.data.stuck} /> : null
}

const LISTS = {
  sites: { label: "Sites", url: "/api/sites/?picker=1" },
  roles: { label: "Device roles", url: "/api/device-roles/?picker=1" },
  tags: { label: "Tags", url: "/api/tags/" },
} as const

/** What the condition is about. */
function Match({
  when,
  value,
  onChange,
  types,
  error,
}: {
  when: ApprovalRule["when"]
  value: string[]
  onChange: (v: string[]) => void
  types: ApprovalRuleOptions["types"]
  error?: string
}) {
  const list = when in LISTS ? LISTS[when as keyof typeof LISTS] : null
  const rows = useQuery({
    queryKey: ["approval-rule-match", when],
    queryFn: () =>
      apiAll<{ id: string | number; name: string; color?: string }>(
        list?.url ?? ""
      ),
    enabled: !!list,
  })
  if (when === "risk")
    return (
      <FormSelect
        label="Risk"
        value={value.at(0) ?? null}
        onChange={(v) => onChange(v ? [v] : [])}
        options={RISKS}
        info="A change set without a risk counts as high."
        error={error}
      />
    )
  if (!list && when !== "types") return null
  const options: IdOption[] =
    when === "types"
      ? types.map((t) => ({ id: t.value, name: t.label }))
      : (rows.data?.results ?? []).map((r) => ({
          id: String(r.id),
          name: r.name,
          ...(when === "sites" ? {} : { color: r.color ?? null }),
        }))
  return (
    <Field
      label={list?.label ?? "Types"}
      info={
        when === "sites"
          ? "Also for objects without a site, such as a VRF, because they affect every site."
          : undefined
      }
      error={error}
      required
    >
      <IdMultiSelect
        options={options}
        value={value}
        // Without what is deleted meanwhile.
        onChange={(ids) =>
          onChange(ids.filter((id) => options.some((o) => o.id === id)))
        }
        emptyText={rows.isLoading ? "Loading…" : "Nothing to pick."}
      />
    </Field>
  )
}
