import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { Truck } from "lucide-react"

import { api } from "@/lib/api"
import type {
  Delivery,
  DeliveryBadge,
  DeliveryItemState,
  DeliveryState,
} from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// What the deliveries pages, the device page and the Equipment tab share
// (docs/features/deliveries.md).

type Variant = "secondary" | "warning" | "success" | "destructive" | "outline"

const STATE: Record<DeliveryState, { label: string; variant: Variant }> = {
  preparing: { label: "Preparing", variant: "outline" },
  sent: { label: "Sent", variant: "secondary" },
  partly_delivered: { label: "Partly delivered", variant: "warning" },
  delivered: { label: "Delivered", variant: "success" },
  cancelled: { label: "Cancelled", variant: "outline" },
}

export const DELIVERY_STATES = Object.entries(STATE).map(([value, s]) => ({
  value: value as DeliveryState,
  label: s.label,
}))

/** A delivery's state; the states are fixed, so their badges are too. */
export function DeliveryStateBadge({
  state,
  declined,
}: {
  state: DeliveryState
  declined?: boolean
}) {
  const s = STATE[state]
  return (
    <Badge variant={s.variant}>
      {declined && state === "cancelled" ? "Declined" : s.label}
    </Badge>
  )
}

const ITEM: Record<DeliveryItemState, { label: string; variant: Variant }> = {
  pending: { label: "On the way", variant: "secondary" },
  missing: { label: "Missing", variant: "destructive" },
  damaged: { label: "Damaged", variant: "warning" },
  delivered: { label: "Delivered", variant: "success" },
  returned: { label: "Returned", variant: "outline" },
  removed: { label: "Removed", variant: "outline" },
}

export function DeliveryItemBadge({ state }: { state: DeliveryItemState }) {
  const s = ITEM[state]
  return <Badge variant={s.variant}>{s.label}</Badge>
}

/** "Late" or "Due" beside a delivery on its way. */
export function ArrivalBadge({ arrival }: { arrival: "due" | "late" | null }) {
  if (arrival !== "late") return null
  return <Badge variant="destructive">Late</Badge>
}

/** "On the way from Head office, due 3 Jan", linked to the delivery. */
export function OnTheWay({
  badge,
  compact,
}: {
  badge: DeliveryBadge
  compact?: boolean
}) {
  const { formatDate } = useDateFormat()
  const due = badge.due ? formatDate(badge.due) : null
  return (
    <Link
      to="/deliveries/$id"
      params={{ id: badge.id }}
      className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap"
    >
      <Truck className="h-3.5 w-3.5 text-muted-foreground" />
      <span className="link">
        {compact ? badge.from : `On the way from ${badge.from}`}
        {due && `, due ${due}`}
      </span>
      {badge.late && <Badge variant="destructive">Late</Badge>}
    </Link>
  )
}

/** "3 devices and 2 parts". */
export function contentsText(devices: number, parts: number): string {
  const bits = []
  if (devices) bits.push(`${devices} device${devices === 1 ? "" : "s"}`)
  if (parts) bits.push(`${parts} part${parts === 1 ? "" : "s"}`)
  return bits.join(" and ") || "Nothing"
}

/** The open delivery a device or part is in, as a badge; null when none
 * or when the reader may not view deliveries. */
export function useOnTheWay(
  kind: "device" | "part",
  id: string,
  enabled = true
): DeliveryBadge | null {
  const q = useQuery({
    queryKey: ["deliveries", "of", kind, id],
    queryFn: () =>
      api<{ results: Delivery[] }>(
        `/api/deliveries/?${kind}=${encodeURIComponent(id)}&open=true`
      ),
    enabled,
    staleTime: 30_000,
    retry: false,
  })
  const d = q.data?.results.find((x) => x.state !== "preparing")
  if (!d) return null
  return {
    id: d.id,
    numid: d.numid,
    from: d.from_name,
    to: d.to_name,
    due: d.expected_on,
    late: d.arrival === "late",
    state: null,
  }
}

/** The device page's line: shown while a delivery carries it. */
export function DeviceOnTheWay({ deviceId }: { deviceId: string }) {
  const badge = useOnTheWay("device", deviceId)
  return badge ? <OnTheWay badge={badge} /> : null
}

/** Every device on its way the reader may see, one request per page. */
export function useOnTheWayMap(): Record<string, DeliveryBadge> {
  const q = useQuery({
    queryKey: ["deliveries", "on-the-way"],
    queryFn: () =>
      api<Record<string, DeliveryBadge>>("/api/deliveries/on-the-way/"),
    staleTime: 30_000,
    retry: false,
  })
  return q.data ?? {}
}

/** A truck beside a device's name in tables while it is on its way. */
export function OnTheWayMarker({ deviceId }: { deviceId: string }) {
  const badge = useOnTheWayMap()[deviceId]
  const { formatDate } = useDateFormat()
  if (!badge) return null
  const due = badge.due ? `, due ${formatDate(badge.due)}` : ""
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Link
          to="/deliveries/$id"
          params={{ id: badge.id }}
          aria-label={`On the way to ${badge.to}`}
          className={`inline-flex shrink-0 items-center ${badge.late ? "text-destructive" : "text-primary"}`}
        >
          <Truck className="h-3.5 w-3.5" />
        </Link>
      </TooltipTrigger>
      <TooltipContent side="top">
        {`On the way from ${badge.from} to ${badge.to}${due}${badge.late ? " (late)" : ""}`}
      </TooltipContent>
    </Tooltip>
  )
}
