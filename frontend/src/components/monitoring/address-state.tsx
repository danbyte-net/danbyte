import type { AddressState } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"
import { ExcludedPill } from "./excluded-pill"
import { FlappingPill } from "./flapping-pill"
import { CheckStatusBadge } from "./status-badge"

/** What an address is in: one of its checks' states, or outside monitoring. */
export function AddressStateBadge({ state }: { state: AddressState }) {
  if (state === "excluded") return <ExcludedPill />
  if (state === "not_monitored")
    return <Badge variant="outline">Not monitored</Badge>
  if (state === "flapping") return <FlappingPill />
  return <CheckStatusBadge status={state} />
}

/** Worst first, as the table under it. */
const ORDER: AddressState[] = [
  "down",
  "stale",
  "degraded",
  "unknown",
  "flapping",
  "up",
  "skipped",
  "excluded",
  "not_monitored",
]
const TROUBLE = ["down", "stale", "degraded", "unknown"]

/** Whether something in these states passes the filter: one state, `problem`
 * for all that aren't fine, or none. */
export function passesState(filter: string | undefined, states: string[]) {
  if (!filter) return true
  return states.some((s) =>
    filter === "problem" ? TROUBLE.includes(s) : s === filter
  )
}

/** One line that says whether something is wrong: how many addresses are in
 * each state. Each is a filter of the table under it. */
export function AddressStates({
  counts,
  state,
  onState,
}: {
  counts: Partial<Record<AddressState, number>>
  state?: string
  onState: (state: string | undefined) => void
}) {
  return (
    <div role="group" aria-label="Status" className="flex flex-wrap gap-2">
      {ORDER.filter((s) => (counts[s] ?? 0) > 0 || state === s).map((s) => {
        const on = state === s || (state === "problem" && TROUBLE.includes(s))
        return (
          <button
            key={s}
            type="button"
            aria-pressed={on}
            onClick={() => onState(state === s ? undefined : s)}
            className={cn(
              "inline-flex h-8 cursor-pointer items-center gap-2 rounded-md border px-2 text-sm hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
              on ? "border-foreground/40 bg-muted" : "border-border"
            )}
          >
            <AddressStateBadge state={s} />
            <span className="num font-medium">
              {(counts[s] ?? 0).toLocaleString()}
            </span>
          </button>
        )
      })}
    </div>
  )
}
