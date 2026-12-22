import type { ChangeSet, ChangeSetField, ChangeSetRisk } from "@/lib/api"
import { TellField } from "@/components/tell-field"
import type { TellPick } from "@/components/tell-field"
import { Input } from "@/components/ui/input"
import {
  Field,
  FormRow,
  FormSelect,
  FormText,
  FormTextarea,
} from "@/components/forms"

// What the people who approve go by besides the changes: how risky it is, when
// it goes live, what people notice and how it is taken back.

export interface PlanValue {
  risk: ChangeSetRisk
  /** As `<input type="datetime-local">` has them. */
  from: string
  to: string
  impact: string
  rollback: string
  change_number: string
  change_url: string
  /** Told when it is approved, besides the people at its sites. */
  tell: TellPick[]
}

export const RISKS: { value: Exclude<ChangeSetRisk, "">; label: string }[] = [
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
]

export const FIELD_LABELS: Record<ChangeSetField, string> = {
  description: "Description",
  risk: "Risk",
  planned: "Planned time",
  impact: "Expected impact",
  rollback: "Rollback plan",
  change_number: "Change number",
}

/** True as long as nobody has another plan: a merge can be undone. */
const ROLLBACK = "Undo the change set, within 30 days."
const AGAIN = "Merge the change set again, within 30 days."

function toLocal(iso: string | null | undefined): string {
  if (!iso) return ""
  const d = new Date(iso)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16)
}

export function planOf(set?: ChangeSet): PlanValue {
  return {
    risk: set?.risk ?? "",
    from: toLocal(set?.planned_from),
    to: toLocal(set?.planned_to),
    impact: set?.impact ?? "",
    rollback: set?.rollback || (set?.origin && !set.redo ? AGAIN : ROLLBACK),
    change_number: set?.change_number ?? "",
    change_url: set?.change_url ?? "",
    tell: (set?.tell ?? []).map((t) => ({
      kind: t.kind,
      id: t.id,
      value: `${t.kind}:${t.id}`,
      label: t.name,
      avatar: t.avatar,
    })),
  }
}

export function planBody(v: PlanValue) {
  return {
    risk: v.risk,
    planned_from: v.from ? new Date(v.from).toISOString() : null,
    planned_to: v.to ? new Date(v.to).toISOString() : null,
    impact: v.impact.trim(),
    rollback: v.rollback.trim(),
    change_number: v.change_number.trim(),
    change_url: v.change_url.trim(),
    tell_user_ids: v.tell.filter((t) => t.kind === "u").map((t) => t.id),
    tell_group_ids: v.tell.filter((t) => t.kind === "g").map((t) => t.id),
  }
}

export function PlanFields({
  value,
  onChange,
  needed,
  errors,
}: {
  value: PlanValue
  onChange: (v: PlanValue) => void
  needed: ChangeSetField[]
  errors: Record<string, string>
}) {
  const put = (patch: Partial<PlanValue>) => onChange({ ...value, ...patch })
  const must = (f: ChangeSetField) => needed.includes(f)
  return (
    <>
      <FormRow cols={3}>
        <FormSelect
          label="Risk"
          value={value.risk || null}
          onChange={(v) => put({ risk: (v ?? "") as ChangeSetRisk })}
          options={RISKS}
          placeholder="Choose"
          required={must("risk")}
          error={errors.risk}
        />
        <When
          label="Planned from"
          value={value.from}
          onChange={(from) => put({ from })}
          required={must("planned")}
          error={errors.planned_from}
        />
        <When
          label="Planned to"
          value={value.to}
          onChange={(to) => put({ to })}
          required={must("planned")}
          error={errors.planned_to}
        />
      </FormRow>
      <FormTextarea
        label="Expected impact"
        value={value.impact}
        onChange={(impact) => put({ impact })}
        placeholder="No interruption"
        rows={2}
        required={must("impact")}
        error={errors.impact}
      />
      <FormTextarea
        label="Rollback plan"
        value={value.rollback}
        onChange={(rollback) => put({ rollback })}
        rows={2}
        required={must("rollback")}
        error={errors.rollback}
      />
      <FormRow>
        <FormText
          label="Change number"
          value={value.change_number}
          onChange={(change_number) => put({ change_number })}
          required={must("change_number")}
          error={errors.change_number}
        />
        <FormText
          label="Link"
          type="url"
          value={value.change_url}
          onChange={(change_url) => put({ change_url })}
          placeholder="https://"
          error={errors.change_url}
        />
      </FormRow>
      <TellField
        url="/api/change-sets/people/"
        emptyText="Nobody else in this tenant."
        info="Told when it is approved, gets another time, is live or is called off. The people who look after its sites are told anyway."
        value={value.tell}
        onChange={(tell) => put({ tell })}
        error={errors.tell_user_ids || errors.tell_group_ids}
      />
    </>
  )
}

function When({
  value,
  onChange,
  ...field
}: {
  label: string
  value: string
  onChange: (v: string) => void
  required: boolean
  error?: string
}) {
  return (
    <Field {...field}>
      <Input
        type="datetime-local"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        required={field.required}
      />
    </Field>
  )
}
