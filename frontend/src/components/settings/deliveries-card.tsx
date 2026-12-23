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
          label="Every site can send to every other site"
          checked={f.value.sites_may_send}
          onChange={(v) => f.set("sites_may_send", v)}
          info="Off: the sender must also be allowed to change devices at the site that receives them."
        />
      )}
    </LevelCard>
  )
}
