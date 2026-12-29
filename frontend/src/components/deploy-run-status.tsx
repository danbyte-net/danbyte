import { Badge } from "@/components/ui/badge"
import type { DeployRun } from "@/lib/api"

// "launched" means handed to the runner. A script, a runner's report or AWX's
// answer moves it on. "unknown": nobody can say if the job runs.
const VARIANT: Record<
  DeployRun["status"],
  "secondary" | "info" | "success" | "warning" | "destructive"
> = {
  queued: "secondary",
  launched: "info",
  running: "info",
  unknown: "warning",
  succeeded: "success",
  failed: "destructive",
  cancelled: "secondary",
}

export function DeployRunStatus({ status }: { status: DeployRun["status"] }) {
  return (
    <Badge variant={VARIANT[status]} className="text-[10px]">
      {status}
    </Badge>
  )
}
