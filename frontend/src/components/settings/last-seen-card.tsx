import { useEffect, useState } from "react"

import { FormCheckbox } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { useMe } from "@/lib/use-me"

/** Superusers only: the server refuses it from anybody else. */
export function LastSeenCard() {
  const { me } = useMe()
  const { data, save, savingKey } = useDeploymentSettings()
  const [shown, setShown] = useState(true)

  useEffect(() => {
    if (data) setShown(data.show_last_seen)
  }, [data])

  if (!data || !me.is_superuser) return null
  return (
    <SettingsCard
      title="Last seen"
      description="Only the last time, for all tenants."
      onSave={() =>
        save.mutate({ key: "last-seen", patch: { show_last_seen: shown } })
      }
      dirty={shown !== data.show_last_seen}
      saving={savingKey === "last-seen"}
    >
      <FormCheckbox
        label="Show when users were last active"
        checked={shown}
        onChange={setShown}
        info="Off deletes the saved times. Only a superuser can change this."
      />
    </SettingsCard>
  )
}
