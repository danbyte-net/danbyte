import { createFileRoute } from "@tanstack/react-router"

import { AddressCard } from "@/components/settings/address-card"
import {
  DeliveryCard,
  OutboundCard,
} from "@/components/settings/security-cards"
import { ServerProtectionCard } from "@/components/settings/server-protection-card"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import { SiteCertificateCard } from "@/components/settings/site-certificate-card"

export const Route = createFileRoute("/settings/network")({
  component: () => (
    <SettingsPage page="network">
      <SettingsGrid>
        <AddressCard />
        <Shown card="network.certificate">
          <SiteCertificateCard />
        </Shown>
        <Shown card="network.protection">
          <ServerProtectionCard />
        </Shown>
        <DeliveryCard />
        <OutboundCard />
      </SettingsGrid>
    </SettingsPage>
  ),
})
