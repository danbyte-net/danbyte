import { useEffect, useState } from "react"

import type { DeploymentSettings } from "@/lib/api"
import { FormCheckbox, FormSelect, FormText } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"

const MODES = [
  { value: "on", label: "Passwords and SSH keys" },
  { value: "keys", label: "SSH keys only" },
  { value: "off", label: "Off" },
]

/** What people may keep of their own for the SSH terminal. */
export function PersonalLoginsRules() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [mode, setMode] = useState<DeploymentSettings["personal_logins"]>("on")
  const [days, setDays] = useState("")
  const [show, setShow] = useState(false)
  const [ask, setAsk] = useState(true)
  useEffect(() => {
    if (!data) return
    setMode(data.personal_logins)
    setDays(
      data.personal_login_max_age_days
        ? String(data.personal_login_max_age_days)
        : ""
    )
    setShow(data.personal_login_show_own)
    setAsk(data.personal_login_ask)
  }, [data])
  if (!data) return null
  const max = days.trim() === "" ? null : Number(days)
  return (
    <SettingsCard
      title="Personal logins"
      description="Logins people keep for themselves for the SSH terminal. Nobody else can use or read them."
      onSave={() =>
        save.mutate({
          key: "personal_logins",
          patch: {
            personal_logins: mode,
            personal_login_max_age_days: max,
            personal_login_show_own: show,
            personal_login_ask: ask,
          },
        })
      }
      dirty={
        mode !== data.personal_logins ||
        max !== data.personal_login_max_age_days ||
        show !== data.personal_login_show_own ||
        ask !== data.personal_login_ask
      }
      saving={savingKey === "personal_logins"}
    >
      <FormSelect
        label="People may keep"
        value={mode}
        onChange={(v) => setMode(v as typeof mode)}
        options={MODES}
      />
      <FormText
        label="Longest age in days"
        type="number"
        min={1}
        value={days}
        onChange={setDays}
        placeholder="No limit"
        info="An older one has to be typed again before it can be used."
      />
      <FormCheckbox
        label="Ask who it is before one is used"
        checked={ask}
        onChange={setAsk}
        hint="Once every 12 hours in a browser."
      />
      <FormCheckbox
        label="People may show their own"
        checked={show}
        onChange={setShow}
        hint="After proving it's them. Off: a saved password can only be replaced."
      />
    </SettingsCard>
  )
}
