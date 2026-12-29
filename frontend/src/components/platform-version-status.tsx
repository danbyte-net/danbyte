import type { PlatformVersionStatus } from "@/lib/api"
import { Badge } from "@/components/ui/badge"

export function PlatformVersionStatusBadge({
  status,
}: {
  status: PlatformVersionStatus
}) {
  return status === "approved" ? (
    <Badge variant="success">Approved</Badge>
  ) : (
    <Badge variant="secondary">Not approved</Badge>
  )
}
