import { useQuery } from "@tanstack/react-query"

import { type Tag, type TagOption } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { TagMultiSelect } from "@/components/cells/tag-multi-select"
import { Field, type FieldProps } from "./field"

type Base = Omit<FieldProps, "children">

export interface FormTagsProps extends Base {
  value: number[]
  onChange: (v: number[]) => void
  /** Offer only the tenant's own tags, not deployment-global ones. */
  tenantOnly?: boolean
  /** The object's tags as loaded: the ones a rule set stay. */
  current?: Tag[]
  /** Offer to make a tag of a new name. */
  creatable?: boolean
}

// Self-contained tag picker - fetches the tag list once (cached
// 10 min, shared across every dialog that uses this) and renders the
// TagMultiSelect. Forms don't need to wire the query themselves.
export function FormTags({
  value,
  onChange,
  tenantOnly,
  current,
  creatable,
  ...field
}: FormTagsProps) {
  const tags = useQuery({
    queryKey: ["tags-picker"],
    queryFn: () => apiAll<TagOption>("/api/tags/"),
    staleTime: 10 * 60_000,
  })
  const options = tags.data?.results ?? []
  return (
    <Field {...field}>
      <TagMultiSelect
        options={tenantOnly ? options.filter((t) => !t.is_global) : options}
        value={value}
        onChange={onChange}
        current={current}
        creatable={creatable}
      />
    </Field>
  )
}
