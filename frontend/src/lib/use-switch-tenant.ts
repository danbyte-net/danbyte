import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { TenantPicker } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { reloadsWithTerminals } from "@/lib/terminal-sessions"

/** A path of this app, or "/": never another site. */
export function pagePath(url: string | undefined): string {
  return url && /^\/(?![/\\])/.test(url) ? url : "/"
}

/**
 * Work in another tenant, and go on at `to` (the dashboard without it).
 *
 * Hard boundary: a full document load is the only way to guarantee NO
 * previous-tenant data survives. qc.clear() empties the cache but does not
 * refetch already-mounted observers - they keep rendering the other tenant's
 * rows until something re-triggers them.
 */
export function useSwitchTenant() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id }: { id: string; to?: string }) =>
      api<TenantPicker>(`/api/tenants/${id}/switch/`, { method: "POST" }),
    onSuccess: (t, { to }) => {
      toast.success(`Switched to ${t.name}`)
      qc.clear()
      reloadsWithTerminals()
      window.location.assign(pagePath(to))
    },
    onError: (err) => apiErrorToast(err),
  })
}
