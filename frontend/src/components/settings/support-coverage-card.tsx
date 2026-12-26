import { FormText } from "@/components/forms"
import { LevelCard, useTenantOnly } from "@/components/settings/levels"

interface Coverage extends Record<string, unknown> {
  coverage_warning_days: number
}

/** How early support or warranty shows as Expiring (#421). */
export function SupportCoverageCard() {
  const stores = useTenantOnly<Coverage>(["coverage_warning_days"])
  return (
    <LevelCard<Coverage>
      title="Support coverage"
      description="When support or warranty shows as Expiring."
      stores={stores}
    >
      {(f) => (
        <FormText
          className="max-w-xs"
          label="Warn before the end"
          hint="days"
          info="Notification channels get a message then too."
          type="number"
          min={1}
          max={730}
          value={String(f.value.coverage_warning_days || "")}
          onChange={(v) => f.set("coverage_warning_days", Number(v))}
          error={f.errors.coverage_warning_days}
        />
      )}
    </LevelCard>
  )
}
