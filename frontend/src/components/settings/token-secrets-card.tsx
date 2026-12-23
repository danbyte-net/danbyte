import { useEffect, useState } from "react"

import { FormCheckbox } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"

/** Whether an API token can be allowed to read a stored password or key. */
export function TokenSecretsCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [on, setOn] = useState(true)
  useEffect(() => {
    if (data) setOn(data.tokens_may_read_secrets)
  }, [data])
  if (!data) return null
  return (
    <SettingsCard
      title="API tokens and secrets"
      onSave={() =>
        save.mutate({
          key: "token_secrets",
          patch: { tokens_may_read_secrets: on },
        })
      }
      dirty={on !== data.tokens_may_read_secrets}
      saving={savingKey === "token_secrets"}
      saveLabel="Save"
    >
      <FormCheckbox
        label="A token can be allowed to read stored secrets"
        checked={on}
        onChange={setOn}
        hint="For push tools. Only somebody who may reveal secrets can allow it, per token. Off: no token reads one."
      />
    </SettingsCard>
  )
}
