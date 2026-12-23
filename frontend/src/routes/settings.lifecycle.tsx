import { createFileRoute } from "@tanstack/react-router"

import { EolSettingsCard } from "@/components/settings/eol-settings-card"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import { SupportCoverageCard } from "@/components/settings/support-coverage-card"
import { VulnerabilitySettingsCard } from "@/components/settings/vulnerability-settings-card"
import {
  VulnerabilityNotificationsCard,
  VulnerabilityPriorityCard,
} from "@/components/vulnerabilities/policy-card"

export const Route = createFileRoute("/settings/lifecycle")({
  component: () => (
    <SettingsPage page="lifecycle">
      <SettingsGrid>
        <Shown card="lifecycle.vulnerabilities">
          <VulnerabilitySettingsCard />
        </Shown>
        <Shown card="lifecycle.priority">
          <VulnerabilityPriorityCard />
        </Shown>
        <Shown card="lifecycle.notifications">
          <VulnerabilityNotificationsCard />
        </Shown>
        <Shown card="lifecycle.eol">
          <EolSettingsCard />
        </Shown>
        <SupportCoverageCard />
      </SettingsGrid>
    </SettingsPage>
  ),
})
