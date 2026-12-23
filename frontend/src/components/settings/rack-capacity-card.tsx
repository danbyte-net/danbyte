import { FormText } from "@/components/forms"
import { LevelCard, useTenantOnly } from "@/components/settings/levels"

interface Capacity extends Record<string, unknown> {
  capacity_warn_pct: number
  capacity_critical_pct: number
}

/** Where the use of a rack turns amber and red (`lib/rack-capacity.ts`). */
export function RackCapacityCard() {
  const stores = useTenantOnly<Capacity>([
    "capacity_warn_pct",
    "capacity_critical_pct",
  ])
  return (
    <LevelCard<Capacity>
      title="Rack capacity"
      description="Colors for the use of space, power and ports."
      stores={stores}
    >
      {(f) => (
        <div className="grid gap-4 sm:grid-cols-2">
          <FormText
            label="Amber above"
            hint="%"
            info="On racks, floor plans and the Capacity tab of a site."
            type="number"
            min={1}
            max={99}
            value={String(f.value.capacity_warn_pct || "")}
            onChange={(v) => f.set("capacity_warn_pct", Number(v))}
            error={f.errors.capacity_warn_pct}
          />
          <FormText
            label="Red above"
            hint="%"
            info="Must be higher than amber."
            type="number"
            min={2}
            max={100}
            value={String(f.value.capacity_critical_pct || "")}
            onChange={(v) => f.set("capacity_critical_pct", Number(v))}
            error={f.errors.capacity_critical_pct}
          />
        </div>
      )}
    </LevelCard>
  )
}
