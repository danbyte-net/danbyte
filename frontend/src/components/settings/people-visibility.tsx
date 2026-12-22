import type { PeopleVisibility } from "@/lib/api"
import { FormSelect } from "@/components/forms"

const OPTIONS: { value: PeopleVisibility; label: string }[] = [
  { value: "tenant", label: "Everyone in the tenant" },
  { value: "site", label: "Only people who share a site" },
]

export const peopleVisibilityLabel = (v: PeopleVisibility) =>
  OPTIONS.find((o) => o.value === v)?.label.toLowerCase() ?? v

/** Whose names people kept to some sites see, at both scopes. */
export function PeopleVisibilityField({
  value,
  onChange,
}: {
  value: PeopleVisibility
  onChange: (v: PeopleVisibility) => void
}) {
  return (
    <FormSelect
      label="Names people see"
      value={value}
      onChange={(v) => onChange((v ?? "tenant") as PeopleVisibility)}
      options={OPTIONS}
      info="Everyone else is shown as Another user. People with access to the whole tenant, and people who may view users, always see every name."
    />
  )
}
