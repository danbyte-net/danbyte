import { createFileRoute } from "@tanstack/react-router"

import { DeliveriesCard } from "@/components/settings/deliveries-card"
import { LastSeenCard } from "@/components/settings/last-seen-card"
import {
  DelegationCard,
  SiteSeparationCard,
} from "@/components/settings/separation-cards"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"

export const Route = createFileRoute("/settings/people")({
  component: () => (
    <SettingsPage page="people">
      <SettingsGrid>
        <SiteSeparationCard />
        <DelegationCard />
        <DeliveriesCard />
        <Shown card="people.last-seen">
          <LastSeenCard />
        </Shown>
      </SettingsGrid>
    </SettingsPage>
  ),
})
