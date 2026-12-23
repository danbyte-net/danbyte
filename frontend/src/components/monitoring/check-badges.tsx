import { Link } from "@tanstack/react-router"

import type { MonitoredAddress } from "@/lib/api"
import { cn } from "@/lib/utils"
import { TimeCell } from "@/components/cells/time-ago"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { detailSummary } from "./check-history"
import { CheckStatusBadge } from "./status-badge"
import {
  statusColor,
  statusLabel,
  statusTextColor,
  useStatusLabels,
} from "./status-palette"

type Check = MonitoredAddress["checks"][number]

const FITS = 3
const fine = (c: Check) => c.status === "up" || c.status === "skipped"

/** Which to show and which to count: all that fit, else the failing ones, in
 * the order they came. */
export function shownChecks<T extends Check>(checks: T[]): [T[], T[]] {
  if (checks.length <= FITS) return [checks, []]
  const failing = checks.filter((c) => !fine(c))
  const shown = (failing.length ? failing : checks).slice(0, FITS)
  return [shown, checks.filter((c) => !shown.includes(c))]
}

/** The checks of an address, a badge for each with its name in it: an outline
 * when it is fine, else in the colour of its state. One line, always in the
 * same order. */
export function CheckBadges({
  checks,
  excluded,
}: {
  checks: Check[]
  /** Kept out of monitoring: the states are old, so none is coloured. */
  excluded?: boolean
}) {
  const [shown, rest] = shownChecks(checks)
  return (
    <span className="flex items-center gap-1">
      {shown.map((c) => (
        <CheckBadge key={c.id} check={c} quiet={excluded} />
      ))}
      {rest.length > 0 && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge variant="outline" tabIndex={0}>
              +{rest.length}
              <span className="sr-only"> more checks</span>
            </Badge>
          </TooltipTrigger>
          <TooltipContent variant="panel">
            <ul className="space-y-1">
              {rest.map((c) => (
                <li key={c.id} className="flex items-center gap-2">
                  <CheckStatusBadge status={c.status} /> {c.template.name}
                </li>
              ))}
            </ul>
          </TooltipContent>
        </Tooltip>
      )}
    </span>
  )
}

function CheckBadge({ check: c, quiet }: { check: Check; quiet?: boolean }) {
  const labels = useStatusLabels()
  const plain = quiet || fine(c)
  const answer =
    c.last_latency_ms != null
      ? `${c.last_latency_ms.toFixed(1)} ms`
      : detailSummary(c.last_detail)
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge
          asChild
          variant="outline"
          className={cn(plain && "text-muted-foreground")}
          style={
            plain
              ? undefined
              : {
                  backgroundColor: statusColor(c.status, labels),
                  color: statusTextColor(c.status, labels),
                }
          }
        >
          <Link to="/monitoring/checks/$id" params={{ id: c.id }}>
            <span className="max-w-(--fit-check,12rem) truncate">
              {c.template.name}
            </span>
            <span className="sr-only">, {statusLabel(c.status, labels)}</span>
          </Link>
        </Badge>
      </TooltipTrigger>
      <TooltipContent variant="panel">
        <div className="space-y-1">
          <div className="font-medium">{c.template.name}</div>
          <div className="flex items-center gap-2">
            <CheckStatusBadge status={c.status} />
            {c.since && (
              <span className="text-muted-foreground">
                since <TimeCell iso={c.since} />
              </span>
            )}
          </div>
          <div>
            <span className="text-muted-foreground">Last answer</span>{" "}
            {answer === "-" ? "None" : answer}
          </div>
        </div>
      </TooltipContent>
    </Tooltip>
  )
}
