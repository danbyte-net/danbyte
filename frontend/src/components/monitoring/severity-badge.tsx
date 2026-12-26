import type { AlertSeverity } from "@/lib/api"
import { Badge } from "@/components/ui/badge"

const VARIANT: Record<AlertSeverity, "destructive" | "warning" | "secondary"> =
  { critical: "destructive", warning: "warning", info: "secondary" }

/** How bad an alert is. */
export function SeverityBadge({ severity }: { severity: AlertSeverity }) {
  return (
    <Badge variant={VARIANT[severity]} className="capitalize">
      {severity}
    </Badge>
  )
}
