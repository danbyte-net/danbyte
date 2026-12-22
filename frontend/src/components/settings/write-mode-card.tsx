import type { TenantSettings, WriteMode } from "@/lib/api"
import { FormSelect } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { WRITE_MODES } from "@/components/write-mode"

const MOST = [
  [
    "max_token_mode",
    "API tokens",
    "Propose only: what a token changes goes into a change set for a person to review and merge.",
  ],
  [
    "max_script_mode",
    "Scripts",
    "Below Write live, trusted scripts do not run: they reach the database directly.",
  ],
  [
    "max_agent_mode",
    "Assistants",
    "The assistant in Danbyte and outside agents, once writing is on under Integrations.",
  ],
] as const

type Fields = Pick<TenantSettings, (typeof MOST)[number][0]>

/** The most a token, a script and an assistant may write in this tenant. */
export function WriteModeCard({
  form,
  server,
  onChange,
  onSave,
  saving,
}: {
  form: Fields
  server: Fields | undefined
  onChange: (key: keyof Fields, v: WriteMode) => void
  onSave: (patch: Fields) => void
  saving: boolean
}) {
  return (
    <SettingsCard
      title="Tokens, scripts and assistants"
      description="The most they may do here. It wins over what a single one is set to."
      onSave={() =>
        onSave(Object.fromEntries(MOST.map(([k]) => [k, form[k] ?? "full"])))
      }
      dirty={
        !!server &&
        MOST.some(([k]) => (form[k] ?? "full") !== (server[k] ?? "full"))
      }
      saving={saving}
      saveLabel="Save"
    >
      <div className="grid gap-3 sm:grid-cols-3">
        {MOST.map(([k, label, info]) => (
          <FormSelect
            key={k}
            label={label}
            info={info}
            value={form[k] ?? "full"}
            onChange={(v) => onChange(k, (v ?? "full") as WriteMode)}
            options={WRITE_MODES.map((m) => ({
              value: m.value,
              label: m.label,
            }))}
          />
        ))}
      </div>
    </SettingsCard>
  )
}
