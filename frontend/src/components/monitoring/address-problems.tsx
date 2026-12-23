import { Link } from "@tanstack/react-router"

import type { AddressProblems } from "@/lib/api"
import { timeAgo } from "@/components/cells/time-ago"
import { Loading } from "@/components/loading"
import { Section } from "@/components/ui/section"
import { AddressStateBadge } from "./address-state"

/** What is wrong in a prefix: the worst first, and of those the newest. With
 * nothing wrong, since when. */
export function ProblemSection({
  board,
  counts,
  onAll,
}: {
  board?: AddressProblems
  /** The counts per state, which have room here while nothing is wrong. */
  counts?: React.ReactNode
  /** Show them all in the table. */
  onAll: (state: "problem") => void
}) {
  const more = board ? board.problem_count - board.problems.length : 0
  return (
    <Section
      title="Problems"
      count={board?.problem_count || undefined}
      actions={
        more > 0 && (
          <button
            type="button"
            onClick={() => onAll("problem")}
            className="link cursor-pointer text-xs"
          >
            {more.toLocaleString()} more
          </button>
        )
      }
    >
      {!board ? (
        <Loading />
      ) : board.problems.length ? (
        <ProblemList problems={board.problems} />
      ) : (
        <div className="space-y-3">
          <p className="text-sm">{fineText(board)}</p>
          {counts}
        </div>
      )}
    </Section>
  )
}

/** What there is to say when nothing is wrong, and of how many addresses. */
export function fineText({
  checked,
  up,
  total,
  fine_since,
}: Pick<AddressProblems, "checked" | "up" | "total" | "fine_since">): string {
  if (checked === 0) return "No address is monitored."
  const since = fine_since ? `, for ${lasted(fine_since)}` : ""
  const some = checked < total
  const monitored = some
    ? `${checked.toLocaleString()} of ${total.toLocaleString()} addresses ${checked === 1 ? "is" : "are"} monitored. `
    : ""
  // Skipped ones are neither up nor a problem.
  if (up < checked) return `${monitored}No problems.`
  if (some)
    return `${monitored}${checked === 1 ? "It is" : "All are"} up${since}.`
  return total === 1
    ? `The address is up${since}.`
    : `All ${total.toLocaleString()} addresses are up${since}.`
}

export function ProblemList({
  problems,
}: {
  problems: AddressProblems["problems"]
}) {
  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card">
      <ul className="grid grid-cols-[auto_auto_minmax(0,1fr)_auto] divide-y divide-border">
        {problems.map((p) => (
          <li key={p.id} className="col-span-full grid grid-cols-subgrid">
            <Link
              to="/ips/$id"
              params={{ id: p.id }}
              search={{ tab: "monitoring" }}
              className="col-span-full grid h-[34px] grid-cols-subgrid items-center gap-x-3 px-3 text-sm hover:bg-muted/50"
            >
              <span>
                <AddressStateBadge state={p.status} />
              </span>
              <span className="font-mono text-[13px]">{p.ip_address}</span>
              <span className="truncate text-muted-foreground">{p.name}</span>
              {p.since && (
                <span className="num shrink-0 text-xs text-muted-foreground">
                  for {lasted(p.since)}
                </span>
              )}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** "3 h" from "3h ago", "46 min" from "46m ago". */
const lasted = (iso: string) =>
  timeAgo(iso)
    .replace(/ ago$/, "")
    .replace(/^(\d+)([a-z]+)/, "$1 $2")
    .replace(/ m$/, " min")
