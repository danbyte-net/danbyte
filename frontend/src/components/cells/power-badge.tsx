import { Pause, Power, PowerOff, TriangleAlert } from "lucide-react"

import type { StatusMini } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/** Azure's "deallocated" is off without a host kept for it. */
const OFF = ["stopped", "expired", "deallocated"]

/** Where the reported power goes against the status somebody gave the VM:
 * Active and not running, or Offline and running. Any other status says
 * nothing about power. */
export function powerDiffers(
  state?: string | null,
  status?: StatusMini | null
): string {
  if (!state || !status) return ""
  if (status.slug === "active" && OFF.includes(state))
    return `The status is ${status.name}, but the server is off.`
  if (status.slug === "offline" && state === "running")
    return `The status is ${status.name}, but the server is running.`
  return ""
}

/** The hypervisor's reported power state for a VM.
 *
 * Deliberately *not* a `StatusBadge`. Status is the operator's lifecycle field
 * (staged / active / decommissioning); power is runtime fact from the
 * hypervisor. It is still coloured by meaning (#514): powered on reads green,
 * suspended or paused amber, and powered off or anything unrecognised stays a
 * neutral outline. Given the `status`, a power that goes against it turns
 * amber and says why.
 *
 * Renders nothing for a VM no sync tracks - an em dash there would imply the
 * answer is "unknown" when the real answer is "not applicable". */
export function PowerBadge({
  state,
  status,
  missingSince,
  source,
  className,
}: {
  state?: string | null
  status?: StatusMini | null
  /** Since when `source` no longer lists the VM. Its last power says nothing
   * any more, so that is what the badge says instead. */
  missingSince?: string | null
  source?: string | null
  className?: string
}) {
  if (missingSince)
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge
            variant="warning"
            className={`gap-1 text-[10px] ${className ?? ""}`}
          >
            <TriangleAlert className="h-3 w-3" />
            Not present
          </Badge>
        </TooltipTrigger>
        <TooltipContent>
          No longer in {source || "the source it was synced from"}.
        </TooltipContent>
      </Tooltip>
    )
  if (!state) return null
  const held = state === "suspended" || state === "paused"
  const differs = powerDiffers(state, status)
  const Icon = state === "running" ? Power : held ? Pause : PowerOff
  const label =
    state === "running"
      ? "Powered on"
      : state === "stopped"
        ? "Powered off"
        : state.charAt(0).toUpperCase() + state.slice(1)
  const badge = (
    <Badge
      variant={
        differs || held
          ? "warning"
          : state === "running"
            ? "success"
            : "outline"
      }
      className={`gap-1 text-[10px] ${
        state === "running" || held || differs ? "" : "text-muted-foreground"
      } ${className ?? ""}`}
    >
      <Icon className="h-3 w-3" />
      {label}
    </Badge>
  )
  if (!differs) return badge
  return (
    <Tooltip>
      <TooltipTrigger asChild>{badge}</TooltipTrigger>
      <TooltipContent>{differs}</TooltipContent>
    </Tooltip>
  )
}
