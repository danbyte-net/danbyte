import type { WriteMode } from "@/lib/api"
import { FormSelect } from "@/components/forms"
import { LevelCard, useTenantOnly } from "@/components/settings/levels"
import { WRITE_MODES } from "@/components/write-mode"

const MOST = [
  [
    "max_token_mode",
    "API tokens",
    "Propose only: changes wait in a change set until a user approves and merges them.",
  ],
  [
    "max_script_mode",
    "Scripts",
    "Scripts marked as trusted run only with Write live. They write to the database directly.",
  ],
  [
    "max_agent_mode",
    "Assistants",
    "For the assistant in Danbyte and for outside assistants. Writing must also be on under Integrations.",
  ],
] as const

type Modes = Record<(typeof MOST)[number][0], WriteMode> &
  Record<string, unknown>

/** The most a token, a script and an assistant may write in this tenant. */
export function WriteModeCard() {
  const stores = useTenantOnly<Modes>(MOST.map(([key]) => key))
  return (
    <LevelCard<Modes>
      title="Changes by tokens, scripts and assistants"
      description="The most they can do in this tenant. A single token, script or assistant can have less, not more."
      stores={stores}
    >
      {(f) => (
        <div className="grid gap-3 sm:grid-cols-3">
          {MOST.map(([key, label, info]) => (
            <FormSelect
              key={key}
              label={label}
              info={info}
              value={f.value[key]}
              onChange={(v) => f.set(key, (v ?? "full") as WriteMode)}
              options={WRITE_MODES.map((m) => ({
                value: m.value,
                label: m.label,
              }))}
            />
          ))}
        </div>
      )}
    </LevelCard>
  )
}
