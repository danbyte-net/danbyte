import { useEffect } from "react"
import { useQuery } from "@tanstack/react-query"

import type { PrefixRolePickerRow } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { FormStatusSelect } from "@/components/forms"

/** Query keys a prefix-role change refreshes. */
export const PREFIX_ROLE_KEYS = [
  ["prefix-roles"],
  ["prefix-roles-picker"],
  ["prefixes"],
  ["site-plan"],
  ["sites-overview"],
] as const

/** The roles a prefix at `siteId` may carry: global ones and the site's own
 * local ones (no site: global only). */
export function usePrefixRoleOptions(siteId: string | null | undefined) {
  return useQuery({
    queryKey: ["prefix-roles-picker", siteId ?? ""],
    queryFn: async () => {
      const qs = new URLSearchParams({ picker: "1" })
      if (siteId) qs.set("usable_at", siteId)
      const rows = (
        await apiAll<PrefixRolePickerRow>(`/api/prefix-roles/?${qs}`)
      ).results
      return siteId ? rows : rows.filter((r) => !r.owning_site_id)
    },
    staleTime: 5 * 60_000,
  })
}

/** The prefix form's role field: each option is the role's own pill. A role
 * the new site can't carry is cleared. */
export function PrefixRoleSelect({
  siteId,
  value,
  onChange,
  error,
  label = "Role",
}: {
  siteId: string | null | undefined
  value: string | null
  onChange: (id: string | null) => void
  error?: string
  label?: string
}) {
  const roles = usePrefixRoleOptions(siteId)
  const rows = roles.data
  useEffect(() => {
    if (value && rows && !rows.some((r) => r.id === value)) onChange(null)
  }, [value, rows, onChange])
  return (
    <FormStatusSelect
      label={label}
      value={value}
      onChange={onChange}
      options={rows ?? []}
      noneLabel="No role"
      placeholder="No role"
      searchPlaceholder="Search roles…"
      emptyText="No prefix roles."
      error={error}
    />
  )
}
