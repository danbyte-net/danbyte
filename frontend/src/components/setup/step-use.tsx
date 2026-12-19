import {
  Cable,
  HardDrive,
  Activity,
  Map as MapIcon,
  Network,
  Workflow,
  Server,
} from "lucide-react"
import type { LucideIcon } from "lucide-react"

import { MultiChoiceCards } from "./choice-card"
import type { Choice } from "./choice-card"
import type { SetupController } from "./use-setup"

/** Icon and one line per interest the server offers (core/setup_checklist). */
const LOOK: Partial<Record<string, { icon: LucideIcon; line: string }>> = {
  ipam: { icon: Network, line: "Prefixes, addresses, VLANs and VRFs." },
  racks: { icon: Cable, line: "Devices, elevations, cables and power." },
  monitoring: { icon: Activity, line: "Checks, alerts and availability." },
  floorplans: { icon: MapIcon, line: "Rooms and racks in 2D and 3D." },
  virtualization: { icon: Server, line: "Clusters and VMs from hypervisors." },
  automation: { icon: Workflow, line: "Scripts, pipelines and the API." },
}

/** Use (tenant): what the getting-started list is tailored to. */
export function UseStep({ c }: { c: SetupController }) {
  const choices: Choice<string>[] = (c.state.data?.interest_choices ?? []).map(
    (i) => ({
      value: i.id,
      label: i.label,
      line: LOOK[i.id]?.line,
      icon: LOOK[i.id]?.icon ?? HardDrive,
    })
  )
  return (
    <div className="space-y-2">
      <MultiChoiceCards
        label="What will you use Danbyte for?"
        choices={choices}
        value={c.draft.interests}
        onChange={(interests) => c.update({ interests })}
      />
      {c.errors.interests && (
        <p className="text-xs text-destructive">{c.errors.interests}</p>
      )}
    </div>
  )
}
