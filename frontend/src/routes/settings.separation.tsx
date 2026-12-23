import { createFileRoute } from "@tanstack/react-router"

import { useMe } from "@/lib/use-me"
import { Loading } from "@/components/loading"
import { DeliveriesCard } from "@/components/settings/deliveries-card"
import { LastSeenCard } from "@/components/settings/last-seen-card"
import {
  DelegationCard,
  SiteSeparationCard,
} from "@/components/settings/separation-cards"
import {
  SettingsGrid,
  SettingsHeader,
} from "@/components/settings/settings-card"

export const Route = createFileRoute("/settings/separation")({
  component: SeparationPage,
})

/** Site separation, delegation and what sites may do for themselves. Its own
 * page: it governs a security boundary, and is somewhere to go on purpose. */
function SeparationPage() {
  const { canManage, isLoading } = useMe()
  if (isLoading) return <Loading />
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  return (
    <div className="space-y-4">
      <SettingsHeader title="Separation" />
      <SettingsGrid>
        <SiteSeparationCard />
        <DelegationCard />
        <DeliveriesCard />
        <LastSeenCard />
      </SettingsGrid>
    </div>
  )
}
