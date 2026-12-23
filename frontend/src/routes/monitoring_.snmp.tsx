import { createFileRoute } from "@tanstack/react-router"

import { useUrlTab } from "@/lib/use-url-tab"
import { MonitoringTabs } from "@/components/monitoring/monitoring-tabs"
import { SnmpProfiles } from "@/components/snmp/profiles-list"
import { SnmpSensors } from "@/components/snmp/sensors-list"

// Monitoring › Setup › SNMP: how devices are read, and what of them.
export const Route = createFileRoute("/monitoring_/snmp")({
  component: SnmpPage,
})

const TABS = [
  { value: "profiles", label: "Profiles" },
  { value: "sensors", label: "Sensors" },
] as const
type Tab = (typeof TABS)[number]["value"]

function SnmpPage() {
  const [tab, setTab] = useUrlTab<Tab>("profiles")
  return (
    <MonitoringTabs<Tab>
      label="SNMP"
      items={TABS}
      value={tab}
      onValueChange={setTab}
      banner={false}
      crumb={false}
    >
      {tab === "sensors" ? <SnmpSensors /> : <SnmpProfiles />}
    </MonitoringTabs>
  )
}
