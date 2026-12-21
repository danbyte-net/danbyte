import { useEffect, useMemo, useRef } from "react"
import { useQuery } from "@tanstack/react-query"

import type { PrefixRoleMini, PrefixRolePickerRow } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { FormStatusSelect } from "@/components/forms"

/** Query keys a prefix-role change refreshes. */
export const PREFIX_ROLE_KEYS = [
  ["prefix-roles"],
  ["prefix-roles-picker"],
  ["prefixes"],
  ["site-plan"],
  ["sites", "overview"],
] as const

/** The roles a prefix at `siteId` may carry: global ones and the site's own
 * local ones (no site: global only). */
export function usePrefixRoleOptions(
  siteId: string | null | undefined,
  enabled = true
) {
  return useQuery({
    enabled,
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

/** The options with the prefix's present role among them, so it shows while
 * they load, when the reader may not list roles, and when the cached list
 * predates it. */
export function withCurrentRole(
  rows: PrefixRolePickerRow[] | undefined,
  current: PrefixRoleMini | null | undefined
): PrefixRoleMini[] {
  const list = rows ?? []
  if (!current || list.some((r) => r.id === current.id)) return list
  return [current, ...list]
}

/** The prefix form's role field: each option is the role's own pill. Changing
 * the site clears a role the new site can't carry; nothing else does. */
export function PrefixRoleSelect({
  siteId,
  value,
  current,
  onChange,
  error,
  label = "Role",
}: {
  siteId: string | null | undefined
  value: string | null
  /** The role the prefix has now. */
  current?: PrefixRoleMini | null
  onChange: (id: string | null) => void
  error?: string
  label?: string
}) {
  const roles = usePrefixRoleOptions(siteId)
  const rows = roles.data
  // The site the value was set at. A cached list that lacks the role says
  // nothing about it there.
  const setAt = useRef({ value, siteId })
  useEffect(() => {
    if (setAt.current.value !== value) {
      setAt.current = { value, siteId }
      return
    }
    if (setAt.current.siteId === siteId || !rows) return
    if (value && !rows.some((r) => r.id === value)) onChange(null)
    else setAt.current = { value, siteId }
  }, [value, siteId, rows, onChange])
  const options = useMemo(
    () => withCurrentRole(rows, value === current?.id ? current : null),
    [rows, value, current]
  )
  return (
    <FormStatusSelect
      label={label}
      value={value}
      onChange={onChange}
      options={options}
      noneLabel="No role"
      placeholder="No role"
      searchPlaceholder="Search roles…"
      emptyText="No prefix roles."
      error={error}
    />
  )
}
