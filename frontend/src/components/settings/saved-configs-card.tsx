import { FormText } from "@/components/forms"
import { LevelCard, useTenantOnly } from "@/components/settings/levels"

interface Retention extends Record<string, unknown> {
  config_retention_days: number | null
  config_retention_versions: number | null
}

/** How long Danbyte keeps the configs it saved from devices. */
export function SavedConfigsCard() {
  const stores = useTenantOnly<Retention>([
    "config_retention_days",
    "config_retention_versions",
  ])
  return (
    <LevelCard<Retention> title="Saved device configs" stores={stores}>
      {(f) => (
        <div className="grid gap-4 sm:grid-cols-2">
          <FormText
            label="Delete after"
            hint="days"
            info="Empty keeps all. The newest version of a device is never deleted."
            type="number"
            min={1}
            max={36500}
            placeholder="Forever"
            value={String(f.value.config_retention_days ?? "")}
            onChange={(v) => f.set("config_retention_days", Number(v) || null)}
            error={f.errors.config_retention_days}
          />
          <FormText
            label="Versions per device"
            hint="versions"
            info="Older versions are deleted. Empty keeps all."
            type="number"
            min={1}
            max={10000}
            placeholder="All"
            value={String(f.value.config_retention_versions ?? "")}
            onChange={(v) =>
              f.set("config_retention_versions", Number(v) || null)
            }
            error={f.errors.config_retention_versions}
          />
        </div>
      )}
    </LevelCard>
  )
}
