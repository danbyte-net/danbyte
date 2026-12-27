import { useQuery } from "@tanstack/react-query"

import type { RBACGroup } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { IdMultiSelect, withKnown } from "@/components/cells/id-multi-select"
import { Field, FormSelect } from "@/components/forms"

/** Who sees that a problem is reported: the choice of the tenant, or of one
 * rule. The team always does. */
export function VisibleField<T extends "" | "all" | "some">({
  value,
  onChange,
  options,
  groups,
  onGroups,
  known,
  errors,
}: {
  value: T
  onChange: (v: T) => void
  options: { value: T; label: string }[]
  groups: number[]
  onGroups: (ids: number[]) => void
  /** Groups saved already: the reader may not have the right to list them. */
  known?: { id: number; name: string }[]
  errors: Record<string, string>
}) {
  const { canDo } = useMe()
  const q = useQuery({
    queryKey: ["groups"],
    queryFn: () => apiAll<RBACGroup>("/api/groups/"),
    enabled: value === "some" && canDo("group", "view"),
  })
  const option = (g: { id: number; name: string }) => ({
    id: String(g.id),
    name: g.name,
  })
  return (
    <>
      <FormSelect
        label="Who sees that a problem is reported"
        value={value || "tenant"}
        onChange={(v) => onChange((v === "tenant" ? "" : v) as T)}
        options={options.map((o) => ({ ...o, value: o.value || "tenant" }))}
        error={errors.visible}
      />
      {value === "some" && (
        <Field label="Groups" error={errors.visible_group_ids}>
          <IdMultiSelect
            options={withKnown(
              (q.data?.results ?? []).map(option),
              known?.map(option)
            )}
            value={groups.map(String)}
            onChange={(ids) => onGroups(ids.map(Number))}
            placeholder="Add group…"
            searchPlaceholder="Search groups…"
            emptyText="No groups."
          />
        </Field>
      )}
    </>
  )
}
