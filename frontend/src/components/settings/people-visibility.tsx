import type { PeopleVisibility } from "@/lib/api"
import { FormCheckbox, FormSelect } from "@/components/forms"

const OPTIONS: { value: PeopleVisibility; label: string }[] = [
  { value: "tenant", label: "Everyone in the tenant" },
  { value: "site", label: "Users of the same site" },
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
      label="Users can see the names of"
      value={value}
      onChange={(v) => onChange((v ?? "tenant") as PeopleVisibility)}
      options={OPTIONS}
      info={
        'For users with access to only some sites. Other names are shown as "Another user". Users with access to the whole tenant see all names.'
      }
    />
  )
}

/** Whether names lead to people's pages, at both scopes. */
export function PeoplePagesField({
  value,
  onChange,
}: {
  value: boolean
  onChange: (v: boolean) => void
}) {
  return (
    <FormCheckbox
      label="User pages"
      checked={value}
      onChange={onChange}
      info="On: users can open the page of another user, with contact details and open tasks. Off: only administrators can."
    />
  )
}
