import { createFileRoute } from "@tanstack/react-router"

import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { ConnectProtocols } from "@/components/device-access/connect-protocols"
import { SharedLogins } from "@/components/device-access/shared-logins"
import { MonitoringTabs } from "@/components/monitoring/monitoring-tabs"

// DCIM › Devices › Device access: what Danbyte signs in to hosts with, and the
// links that open a device in another program.
export const Route = createFileRoute("/device-access")({
  component: DeviceAccessPage,
})

type Tab = "logins" | "protocols"
const TABS: { value: Tab; label: string; type: string }[] = [
  { value: "logins", label: "Shared logins", type: "sharedcredential" },
  { value: "protocols", label: "Connect protocols", type: "connectprotocol" },
]

function DeviceAccessPage() {
  const { canDo } = useMe()
  const tabs = TABS.filter((t) => canDo(t.type, "view"))
  const [asked, setTab] = useUrlTab<Tab>("logins")
  const tab = tabs.some((t) => t.value === asked)
    ? asked
    : (tabs.at(0)?.value ?? asked)
  return (
    <MonitoringTabs<Tab>
      label="Device access"
      items={tabs}
      value={tab}
      onValueChange={setTab}
      banner={false}
      crumb={false}
    >
      {tab === "protocols" ? <ConnectProtocols /> : <SharedLogins />}
    </MonitoringTabs>
  )
}
