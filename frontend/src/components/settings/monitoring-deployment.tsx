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
      description="Starts the automation targets marked for it, for every device of their tenant. Each reads the devices and reports what differs."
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
        label="Start on a schedule"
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
      <Field label="Starts">
        {data.config_drift_targets.length > 0 ? (
          <ul className="space-y-1 text-[13px]">
            {data.config_drift_targets.map((t) => (
              <li key={t.id}>
                <Link
                  to="/automation-targets/$id"
                  params={{ id: t.id }}
                  className="link"
                >
                  {t.name}
                </Link>{" "}
                <span className="text-muted-foreground">{t.tenant}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[13px] text-muted-foreground">
            None chosen, so nothing starts. Turn on Use for scheduled drift
            checks on an{" "}
            <Link to="/automation-targets" className="link">
              automation target
            </Link>
            .
          </p>
        )}
      </Field>
    </SettingsCard>
  )
}
