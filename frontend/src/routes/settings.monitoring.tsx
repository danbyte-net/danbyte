import { createFileRoute } from "@tanstack/react-router"

import {
  AddressDiscoveryCard,
  AlertingCard,
  CertificateAlertsCard,
  FlappingCard,
  MacTrackingCard,
  ReverseDnsCard,
  ScheduleCard,
  SkipStatusesCard,
  SnmpDiscoveryCard,
  SwitchPortCard,
} from "@/components/monitoring/settings-cards"
import { MacVendorsCard } from "@/components/settings/general-cards"
import { ConfigDriftCard } from "@/components/settings/monitoring-deployment"
import { OnCallCard } from "@/components/settings/on-call-card"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import { HostDiscoveryCard } from "@/components/discovery/host-discovery-settings"

export const Route = createFileRoute("/settings/monitoring")({
  component: () => (
    <SettingsPage
      page="monitoring"
      tabs={[
        {
          value: "checks",
          label: "Checks",
          cards: (
            <SettingsGrid>
              <Shown card="monitoring.schedule">
                <ScheduleCard />
              </Shown>
              <Shown card="monitoring.skip">
                <SkipStatusesCard />
              </Shown>
              <Shown card="monitoring.reverse-dns">
                <ReverseDnsCard />
              </Shown>
              <Shown card="monitoring.drift">
                <ConfigDriftCard />
              </Shown>
            </SettingsGrid>
          ),
        },
        {
          value: "alerts",
          label: "Alerts",
          cards: (
            <SettingsGrid>
              <Shown card="monitoring.alerting">
                <AlertingCard />
              </Shown>
              <Shown card="monitoring.flapping">
                <FlappingCard />
              </Shown>
              <Shown card="monitoring.oncall">
                <OnCallCard />
              </Shown>
              <Shown card="monitoring.certificates">
                <CertificateAlertsCard />
              </Shown>
            </SettingsGrid>
          ),
        },
        {
          value: "discovery",
          label: "Discovery",
          cards: (
            <SettingsGrid>
              <Shown card="monitoring.address-discovery">
                <AddressDiscoveryCard />
              </Shown>
              <Shown card="monitoring.host-discovery">
                <HostDiscoveryCard />
              </Shown>
            </SettingsGrid>
          ),
        },
        {
          value: "snmp",
          label: "SNMP",
          cards: (
            <SettingsGrid>
              <Shown card="monitoring.snmp-discovery">
                <SnmpDiscoveryCard />
              </Shown>
              <Shown card="monitoring.mac-tracking">
                <MacTrackingCard />
              </Shown>
              <Shown card="monitoring.arp-sources">
                <SwitchPortCard />
              </Shown>
              <Shown card="monitoring.mac-vendors">
                <MacVendorsCard />
              </Shown>
            </SettingsGrid>
          ),
        },
      ]}
    />
  ),
})
