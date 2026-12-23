import { FormCheckbox } from "@/components/forms"
import { LevelCard, useTenantOnly } from "@/components/settings/levels"

interface Deliveries extends Record<string, unknown> {
  sites_may_send: boolean
}

/** Whether a site may send equipment to any other site. */
export function DeliveriesCard() {
  const stores = useTenantOnly<Deliveries>(["sites_may_send"])
  return (
    <LevelCard<Deliveries> title="Deliveries" stores={stores}>
      {(f) => (
        <FormCheckbox
          label="Sites can send equipment to any site"
          checked={f.value.sites_may_send}
          onChange={(v) => f.set("sites_may_send", v)}
          hint="Off: the sender also needs permission to change devices at the destination."
        />
      )}
    </LevelCard>
  )
}
