import { createFileRoute } from "@tanstack/react-router"

import { useMe } from "@/lib/use-me"
import { Loading } from "@/components/loading"
import { MonitoringSettingsForm } from "@/components/monitoring/settings-form"
import { MonitoringDeploymentCards } from "@/components/settings/monitoring-deployment"
import { SettingsHeader } from "@/components/settings/settings-card"

export const Route = createFileRoute("/settings/monitoring")({
  component: MonitoringSettingsPage,
})

/** How this tenant checks its network, and the two schedules for all of them. */
function MonitoringSettingsPage() {
  const { canManage, canManageDeployment, isLoading } = useMe()
  if (isLoading) return <Loading />
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  return (
    <div className="space-y-4">
      <SettingsHeader title="Monitoring" />
      {canManageDeployment && <MonitoringDeploymentCards />}
      <MonitoringSettingsForm />
    </div>
  )
}
