import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import { TriangleAlert } from "lucide-react"

import { api } from "@/lib/api"
import type { MonitoringBoard } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { Section } from "@/components/ui/section"
import { fineText, ProblemList } from "./address-problems"
import { AddressStates } from "./address-state"
import { DiscoveryWayOut } from "./discovery-way-out"
import { StatusBoard } from "./status-board"

/** This many problems; the rest is on the tab. */
const PROBLEMS = 3

/**
 * How a prefix's addresses are, on its Overview: the counts, the first
 * problems and the squares of its Monitoring tab, which every part leads to.
 * Nothing at all when no address is monitored. The squares are hidden here
 * too for who hid them there.
 */
export function PrefixMonitoringGlance({ prefixId }: { prefixId: string }) {
  const { me } = useMe()
  const { values } = useUserPrefs()
  const navigate = useNavigate()
  const { data: board } = useQuery({
    queryKey: ["monitored-addresses", "glance", prefixId],
    queryFn: () =>
      api<MonitoringBoard>(
        `/api/monitoring/addresses/board/?prefix=${prefixId}&glance=1`
      ),
    enabled: !!me.monitoring_used,
    refetchInterval: 60_000,
  })
  if (!board?.checked) return null
  const open = (state?: string) =>
    void navigate({
      to: "/prefixes/$id",
      params: { id: prefixId },
      search: { tab: "monitoring", state },
    })
  const more = board.problem_count - PROBLEMS
  const squares = board.kind !== "none" && values.monitoring_board !== false
  return (
    <Section
      title="Monitoring"
      actions={
        <Link
          to="/prefixes/$id"
          params={{ id: prefixId }}
          search={{ tab: "monitoring" }}
          className="link text-xs"
        >
          All addresses
        </Link>
      }
    >
      <div className="flex items-start gap-6">
        <div className="min-w-0 flex-1 space-y-3">
          {board.problem_count === 0 && (
            <p className="text-sm">{fineText(board)}</p>
          )}
          <AddressStates counts={board.counts} onState={open} />
          {board.problem_count > 0 && (
            <ProblemList problems={board.problems.slice(0, PROBLEMS)} />
          )}
          {more > 0 && (
            <button
              type="button"
              onClick={() => open("problem")}
              className="link cursor-pointer text-xs"
            >
              {more.toLocaleString()} more
            </button>
          )}
          {board.discovery && (
            <div className="flex gap-2 text-[13px]">
              <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
              <DiscoveryWayOut
                why={board.discovery.why}
                engine={board.discovery.engine ?? undefined}
                prefixId={prefixId}
              />
            </div>
          )}
        </div>
        {squares && (
          <StatusBoard
            board={board}
            onAddress={(id) =>
              void navigate({
                to: "/ips/$id",
                params: { id },
                search: { tab: "monitoring" },
              })
            }
            onBlock={() => open()}
          />
        )}
      </div>
    </Section>
  )
}
