import { Cloud, CloudOff } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { Switch } from "@/components/ui/switch"
import { Label } from "@/components/ui/label"

import { ChoiceCards } from "./choice-card"
import type { Choice } from "./choice-card"
import { OUTBOUND } from "./outbound"
import type { SetupController } from "./use-setup"

const MODES: Choice<"online" | "offline">[] = [
  {
    value: "online",
    label: "Online",
    line: "Checks for updates and reads the device library.",
    icon: Cloud,
  },
  {
    value: "offline",
    label: "Offline",
    line: "Airgapped: updates and packs are uploaded by hand.",
    icon: CloudOff,
  },
]

/** Connectivity (deployment): the airgap switch and automatic updates. */
export function ConnectivityStep({ c }: { c: SetupController }) {
  const { draft, update, errors } = c
  return (
    <div className="space-y-5">
      <ChoiceCards
        label="Connectivity"
        choices={MODES}
        value={draft.online ? "online" : "offline"}
        onChange={(v) => update({ online: v === "online" })}
      />
      {errors.online && (
        <p className="text-xs text-destructive">{errors.online}</p>
      )}

      {draft.online && (
        <div className="flex items-center gap-2">
          <Switch
            id="setup-auto-update"
            checked={draft.autoUpdate}
            onCheckedChange={(v) => update({ autoUpdate: v })}
          />
          <Label
            htmlFor="setup-auto-update"
            className="text-sm whitespace-nowrap"
          >
            Automatic updates
          </Label>
          <InfoTip>
            New releases install by themselves, with a backup first. The channel
            and a maintenance window are under Settings → Updates.
          </InfoTip>
        </div>
      )}
      {errors.auto_update_enabled && (
        <p className="text-xs text-destructive">{errors.auto_update_enabled}</p>
      )}

      <div className="space-y-1.5">
        <p className="text-xs font-medium text-muted-foreground">
          What Danbyte contacts
        </p>
        <ul className="divide-y divide-border rounded-lg border border-border">
          {OUTBOUND.map((o) => (
            <li key={o.label} className="flex items-center gap-2 px-3 py-2">
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-1.5 text-sm">
                  <span className="truncate">{o.label}</span>
                  <InfoTip>{o.info}</InfoTip>
                </span>
                <span className="block truncate font-mono text-[11px] text-muted-foreground">
                  {o.host}
                </span>
              </span>
              <Badge
                variant={o.offline ? "secondary" : "outline"}
                className="whitespace-nowrap"
              >
                {o.offline ? "Off when offline" : "Own setting"}
              </Badge>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
