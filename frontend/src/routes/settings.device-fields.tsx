import { createFileRoute } from "@tanstack/react-router"

import { useMe } from "@/lib/use-me"
import { Loading } from "@/components/loading"
import { DeviceFieldsCard } from "@/components/settings/device-fields-card"
import {
  SettingsGrid,
  SettingsHeader,
} from "@/components/settings/settings-card"

export const Route = createFileRoute("/settings/device-fields")({
  component: DeviceFieldsPage,
})

function DeviceFieldsPage() {
  const { canManage, isLoading } = useMe()
  if (isLoading) return <Loading />
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  return (
    <div className="space-y-6">
      <SettingsHeader title="Device fields" />
      <SettingsGrid>
        <DeviceFieldsCard />
      </SettingsGrid>
    </div>
  )
}
