import { useEffect, useState } from "react"

import type { DeploymentSettings } from "@/lib/api"
import { FormCheckbox, FormSelect, FormText } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"

const MODES = [
  { value: "on", label: "Passwords and SSH keys" },
  { value: "keys", label: "SSH keys only" },
  { value: "off", label: "Nothing" },
]

/** What people may keep of their own for the SSH terminal. */
export function PersonalLoginsRules() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [mode, setMode] = useState<DeploymentSettings["personal_logins"]>("on")
  const [days, setDays] = useState("")
  const [show, setShow] = useState(false)
  useEffect(() => {
    if (!data) return
    setMode(data.personal_logins)
    setDays(
      data.personal_login_max_age_days
        ? String(data.personal_login_max_age_days)
        : ""
    )
    setShow(data.personal_login_show_own)
  }, [data])
  if (!data) return null
  const max = days.trim() === "" ? null : Number(days)
  return (
    <SettingsCard
      title="Personal logins"
      description="Logins that users save for the SSH terminal. Nobody else can see or use them."
      onSave={() =>
        save.mutate({
          key: "personal_logins",
          patch: {
            personal_logins: mode,
            personal_login_max_age_days: max,
            personal_login_show_own: show,
          },
        })
      }
      dirty={
        mode !== data.personal_logins ||
        max !== data.personal_login_max_age_days ||
        show !== data.personal_login_show_own
      }
      saving={savingKey === "personal_logins"}
    >
      <FormSelect
        label="Users can save"
        value={mode}
        onChange={(v) => setMode(v as typeof mode)}
        options={MODES}
      />
      <FormText
        label="Enter the login again after (days)"
        type="number"
        min={1}
        value={days}
        onChange={setDays}
        placeholder="No limit"
        info="Empty never asks. An older login must be entered again before it can be used."
      />
      <FormCheckbox
        label="Users can see their own saved passwords"
        checked={show}
        onChange={setShow}
        hint="Danbyte first asks them to confirm who they are. Off: they can only replace a saved password."
      />
    </SettingsCard>
  )
}
