import { Badge } from "@/components/ui/badge"
import type { BlueprintRowRole } from "@/lib/api"

// What a deployment does with an object (docs/features/blueprints.md): makes
// it, adopts one already there, only uses an existing one, or changes one.

const ROLE: Record<
  BlueprintRowRole,
  {
    label: string
    variant: "outline" | "secondary" | "info" | "warning"
  }
> = {
  created: { label: "New", variant: "outline" },
  adopted: { label: "Adopted", variant: "info" },
  existing: { label: "Existing", variant: "secondary" },
  changed: { label: "Changed", variant: "warning" },
}

export function DeployRoleBadge({ role }: { role: BlueprintRowRole }) {
  const r = ROLE[role]
  return <Badge variant={r.variant}>{r.label}</Badge>
}

/** "Adopts 1 · changes 2 · uses 1", or "" when it only makes new objects. */
export function countsText(
  counts: Partial<Record<"adopted" | "changed" | "existing", number>>
): string {
  const parts: string[] = []
  if (counts.adopted) parts.push(`adopts ${counts.adopted}`)
  if (counts.changed) parts.push(`changes ${counts.changed}`)
  if (counts.existing) parts.push(`uses ${counts.existing}`)
  const text = parts.join(" · ")
  return text ? text[0].toUpperCase() + text.slice(1) : ""
}
