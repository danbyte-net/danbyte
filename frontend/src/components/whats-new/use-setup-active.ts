import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Me } from "@/lib/api"

/**
 * Is the setup wizard open or due for this user? What's new never opens on
 * top of it. The one place that knows how the wizard decides: today that is
 * `components/onboarding-wizard.tsx` (a fresh tenant the user may add a site
 * to), with the same query so nothing is fetched twice. A wizard opened by
 * hand is a modal, which the dialog already waits for.
 *
 * `true` while the answer is still loading, so the dialog waits rather than
 * racing the wizard.
 */
export function useSetupWizardActive(me: Me): boolean {
  const fresh = me.is_authenticated && me.onboarding_dismissed === false
  // A tenant without the grant has no `site` key at all.
  const canCreate =
    !!me.is_superuser ||
    ("site" in me.permissions && me.permissions.site.includes("add"))
  const state = useQuery({
    queryKey: ["onboarding"],
    queryFn: () =>
      api<{ dismissed: boolean; has_sites: boolean }>("/api/onboarding/"),
    enabled: fresh && canCreate,
    staleTime: Infinity,
  })
  if (!fresh || !canCreate) return false
  if (state.isPending) return !state.isError
  if (!state.data) return false
  return !state.data.dismissed && !state.data.has_sites
}
