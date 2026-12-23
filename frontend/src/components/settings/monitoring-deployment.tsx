import { Link } from "@tanstack/react-router"
import { useEffect, useState } from "react"

import { Input } from "@/components/ui/input"
import { Field, FormCheckbox } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { useDateFormat } from "@/lib/datetime"

export function ConfigDriftCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const { formatDateTime } = useDateFormat()
  const [enabled, setEnabled] = useState(false)
  const [interval, setInterval] = useState<string | null>(null)

  useEffect(() => {
    if (data) {
      setEnabled(data.config_drift_enabled)
      setInterval(String(data.config_drift_interval_minutes))
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Config drift"
      description={
        <>
          Compares the config of devices with the expected config. Set up a
          target first, under{" "}
          <Link to="/automation-targets" className="underline">
            Integrations
          </Link>
          .
        </>
      }
      onSave={() =>
        save.mutate({
          key: "drift",
          patch: {
            config_drift_enabled: enabled,
            config_drift_interval_minutes: Math.min(
              10080,
              Math.max(1, Number(interval) || 60)
            ),
          },
        })
      }
      dirty={
        enabled !== data.config_drift_enabled ||
        interval !== String(data.config_drift_interval_minutes)
      }
      saving={savingKey === "drift"}
      footer={
        data.config_drift_last_run ? (
          <span className="text-[11px] text-muted-foreground">
            Last run:{" "}
            <span className="num font-mono">
              {formatDateTime(data.config_drift_last_run)}
            </span>
          </span>
        ) : undefined
      }
    >
      <FormCheckbox
        label="Check on a schedule"
        checked={enabled}
        onChange={setEnabled}
      />
      {enabled && (
        <Field label="Every (minutes)" hint="1 to 10080 (one week)">
          <Input
            type="number"
            min={1}
            max={10080}
            value={interval ?? ""}
            onChange={(e) => setInterval(e.target.value)}
            className="w-40"
          />
        </Field>
      )}
    </SettingsCard>
  )
}
