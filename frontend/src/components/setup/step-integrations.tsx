import { VENDORS } from "@/lib/vendors"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { ToggleCard, ToggleCardGrid } from "@/components/settings/toggle-card"
import { VendorLogo } from "@/components/settings/vendor-logo"
import { INTEGRATION_CARDS } from "@/components/settings/integration-catalog"

import type { SetupController } from "./use-setup"

/** Integrations (tenant): the Settings → Integrations cards, switched in the
 * draft and saved on Continue through the same endpoint. Plus "Coming from
 * NetBox?", which puts the import on the getting-started list. */
export function IntegrationsStep({ c }: { c: SetupController }) {
  const { draft, update, integrations } = c
  if (integrations.isError) return <QueryError error={integrations.error} />
  if (integrations.isLoading || !integrations.data) return <Loading />
  const current = integrations.data
  const on = (key: keyof typeof current) =>
    draft.integrations[key] ?? current[key]
  return (
    <ToggleCardGrid className="xl:grid-cols-2">
      <ToggleCard
        title="Coming from NetBox?"
        description="Adds the NetBox import to your getting-started list."
        checked={draft.netboxImport}
        onCheckedChange={(netboxImport) => update({ netboxImport })}
      />
      {INTEGRATION_CARDS.map((card) => (
        <ToggleCard
          key={card.key}
          title={card.label}
          info={card.info}
          description={card.description}
          logo={<VendorLogo vendor={card.vendor} />}
          subtitle={
            card.names &&
            card.names.map((n) => VENDORS[n]?.display ?? n).join(" · ")
          }
          checked={on(card.key)}
          onCheckedChange={(v) =>
            update({ integrations: { ...draft.integrations, [card.key]: v } })
          }
        />
      ))}
    </ToggleCardGrid>
  )
}
