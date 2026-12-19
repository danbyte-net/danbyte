import { useQuery } from "@tanstack/react-query"

import type { Me } from "@/lib/api"
import { shouldAskSetup } from "@/components/setup/setup-wizard"
import { SETUP_KEY, fetchSetup } from "@/components/setup/use-setup"

/**
 * Is the setup wizard open or due for this user? What's new never opens on
 * top of it. The wizard's own rule and its query (`components/setup`), so
 * nothing is fetched twice. A wizard opened by hand is a modal, which the
 * dialog already waits for.
 *
 * `true` while the answer is still loading, so the dialog waits rather than
 * racing the wizard.
 */
export function useSetupWizardActive(me: Me): boolean {
  const ask = shouldAskSetup(me)
  const state = useQuery({
    queryKey: SETUP_KEY,
    queryFn: fetchSetup,
    enabled: ask,
    staleTime: Infinity,
  })
  if (!ask) return false
  if (state.isPending) return !state.isError
  return !!state.data?.auto_open
}
