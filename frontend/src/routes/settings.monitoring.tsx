import { createFileRoute } from "@tanstack/react-router"

import { useMe } from "@/lib/use-me"
import { useUrlEnum } from "@/lib/use-url-state"
import { openingScope } from "@/lib/settings-catalog"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { MonitoringSettingsForm } from "@/components/monitoring/settings-form"
import { MonitoringDeploymentCards } from "@/components/settings/monitoring-deployment"
import { SettingsHeader } from "@/components/settings/settings-card"

export const Route = createFileRoute("/settings/monitoring")({
  component: MonitoringSettingsPage,
})

const SCOPES = ["deployment", "tenant"] as const
type Scope = (typeof SCOPES)[number]

/** Monitoring, at both scopes (#51).
 *
 * "Monitoring" and "Monitoring defaults" were two pages whose names differed
 * by one word, and picking between them was a coin flip. The deployment half
 * is the schedules set once for the install; the tenant half is how this
 * tenant checks its own estate. */
function MonitoringSettingsPage() {
  const { canManage, canManageDeployment, isLoading } = useMe()
  const allowed = SCOPES.filter((s) =>
    s === "deployment" ? canManageDeployment : canManage
  )
  const [scope, setScope] = useUrlEnum<Scope>(
    "scope",
    openingScope("monitoring", allowed) ?? "tenant",
    SCOPES
  )

  if (isLoading)
    return <p className="text-sm text-muted-foreground">Loading…</p>
  if (allowed.length === 0)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )

  const active = allowed.includes(scope) ? scope : allowed[0]

  return (
    <div className="space-y-4">
      <SettingsHeader title="Monitoring" />

      {allowed.length > 1 && (
        <SegmentedTabs
          items={[
            { value: "deployment", label: "All tenants" },
            { value: "tenant", label: "This tenant" },
          ]}
          value={active}
          onValueChange={setScope}
          className="mb-4"
        />
      )}

      {active === "deployment" ? (
        <MonitoringDeploymentCards />
      ) : (
        <MonitoringSettingsForm />
      )}
    </div>
  )
}
