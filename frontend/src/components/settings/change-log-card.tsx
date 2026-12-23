import { useEffect, useState } from "react"

import type { DeploymentSettings } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Field, FormSelect } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { SyncEntries } from "@/components/settings/sync-entries"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { Input } from "@/components/ui/input"

const DETAIL = [
  { value: "changes", label: "Changes" },
  { value: "everything", label: "Everything" },
]

type Days =
  | "changelog_retention_days"
  | "access_log_retention_days"
  | "routine_log_retention_days"

const KEEP: { key: Days; label: string; info?: string }[] = [
  { key: "changelog_retention_days", label: "Keep changes for" },
  {
    key: "access_log_retention_days",
    label: "Keep access changes for",
    info: "Users, groups, permissions and API tokens. Never kept shorter than the other changes.",
  },
  { key: "routine_log_retention_days", label: "Keep syncs for" },
]

/** What the change log records and for how long
 * (docs/features/change-log.md). */
export function ChangeLogCard() {
  const { me } = useMe()
  const { data, save, savingKey } = useDeploymentSettings()
  const [draft, setDraft] = useState<
    (Record<Days, string> & Pick<DeploymentSettings, "changelog_detail">) | null
  >(null)

  useEffect(() => {
    if (data)
      setDraft({
        changelog_detail: data.changelog_detail,
        changelog_retention_days: String(data.changelog_retention_days),
        access_log_retention_days: String(data.access_log_retention_days),
        routine_log_retention_days: String(data.routine_log_retention_days),
      })
  }, [data])

  if (!data || !draft) return null
  return (
    <SettingsCard
      title="Change log"
      description="What is recorded, and for how many days. 0 keeps it forever."
      onSave={() =>
        save.mutate({
          key: "change-log",
          patch: {
            changelog_detail: draft.changelog_detail,
            ...Object.fromEntries(
              KEEP.map(({ key }) => [key, Math.max(0, Number(draft[key]) || 0)])
            ),
          },
        })
      }
      dirty={
        draft.changelog_detail !== data.changelog_detail ||
        KEEP.some(({ key }) => draft[key] !== String(data[key]))
      }
      saving={savingKey === "change-log"}
    >
      <FormSelect
        label="Change log detail"
        info="Changes: what people change, and what a sync changes on an object. Everything: each sync and poll as well, about 0.6 MB a day for one PRTG connection and 4 MB for a Windows DHCP and DNS server. They stay out of the change log until you turn on Show syncs. Only a superuser changes this."
        value={draft.changelog_detail}
        onChange={(v) =>
          setDraft({
            ...draft,
            changelog_detail: v === "everything" ? "everything" : "changes",
          })
        }
        options={DETAIL}
        disabled={!me.is_superuser}
      />
      {KEEP.map(({ key, label, info }) => (
        <Field key={key} label={label} info={info}>
          <div className="flex items-center gap-2">
            <Input
              type="number"
              min={0}
              value={draft[key]}
              onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
              className="w-28"
            />
            <span className="text-[13px] text-muted-foreground">days</span>
          </div>
        </Field>
      ))}
      <SyncEntries />
    </SettingsCard>
  )
}
