import { createFileRoute } from "@tanstack/react-router"

import { MonitoringSettingsForm } from "@/components/monitoring/settings-form"
import { MacVendorsCard } from "@/components/settings/general-cards"
import { ConfigDriftCard } from "@/components/settings/monitoring-deployment"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"

export const Route = createFileRoute("/settings/monitoring")({
  component: () => (
    <SettingsPage page="monitoring">
      <MonitoringSettingsForm />
      <SettingsGrid>
        <Shown card="monitoring.drift">
          <ConfigDriftCard />
        </Shown>
        <Shown card="monitoring.mac-vendors">
          <MacVendorsCard />
        </Shown>
      </SettingsGrid>
    </SettingsPage>
  ),
})
