import { useEffect } from "react"
import { useQueryClient } from "@tanstack/react-query"

import { FormCheckbox } from "@/components/forms"
import { LevelCard, useTenantOnly } from "@/components/settings/levels"

interface OnCall extends Record<string, unknown> {
  oncall_badge: boolean
  oncall_badge_hide_empty: boolean
}

/** Whether the top bar says if somebody is on call. */
export function OnCallCard() {
  const qc = useQueryClient()
  const stores = useTenantOnly<OnCall>([
    "oncall_badge",
    "oncall_badge_hide_empty",
  ])
  // The badge follows a save at once, not at its next minute.
  const saved = JSON.stringify(stores.tenant.data)
  useEffect(() => {
    void qc.invalidateQueries({ queryKey: ["oncall", "current"] })
  }, [qc, saved])
  return (
    <LevelCard<OnCall> title="On-call" stores={stores}>
      {(f) => (
        <>
          <FormCheckbox
            label="Show On-call in the top bar"
            checked={f.value.oncall_badge}
            onChange={(v) => f.set("oncall_badge", v)}
          />
          {f.value.oncall_badge && (
            <FormCheckbox
              label="Hide it when nobody is on call"
              checked={f.value.oncall_badge_hide_empty}
              onChange={(v) => f.set("oncall_badge_hide_empty", v)}
            />
          )}
        </>
      )}
    </LevelCard>
  )
}
