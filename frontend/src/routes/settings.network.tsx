import { createFileRoute } from "@tanstack/react-router"

import { AddressCard } from "@/components/settings/address-card"
import {
  DeliveryCard,
  OutboundCard,
} from "@/components/settings/security-cards"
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
        <DeliveryCard />
        <OutboundCard />
      </SettingsGrid>
    </SettingsPage>
  ),
})
