import { createContext, useContext, useMemo, useState } from "react"
import type { ReactNode } from "react"
import { Link, useRouterState } from "@tanstack/react-router"
import { Megaphone } from "lucide-react"

import { objectForPath } from "@/lib/object-routes"
import { problemKind } from "@/lib/problems"
import type { KnownProblem } from "@/lib/problems"
import { Button } from "@/components/ui/button"
import { ProblemBadge } from "./badges"
import { ProblemLine } from "./problem-line"
import { ReportDialog } from "./report-dialog"
import type { ReportTarget } from "./report-dialog"
import { useProblemsFor } from "./use-problems"

// Report a problem on the page of an object. DetailShell wires it by route, so
// no page does. Nothing is reported: a button in the header. Something is: the
// badge beside the name, and a line under the header with all that belongs to
// it. Without a rule and without an open problem nothing shows.

/** Whether the page's object has an open problem, for the badge. */
const Reported = createContext(false)

export function ProblemHeroBadge() {
  return useContext(Reported) ? <ProblemBadge /> : null
}

export function useObjectProblems(name: string) {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const page = objectForPath(pathname)
  const kind = problemKind(page?.objectType)
  const id = kind ? page!.id : ""
  const { data } = useProblemsFor(kind, id)
  const [target, setTarget] = useState<ReportTarget | null>(null)

  // Nothing here may disturb the page, whatever the server says.
  const problems = useMemo(() => data?.problems ?? [], [data])
  const open = (join: KnownProblem | null, other: boolean) =>
    kind && data && setTarget({ kind, id, name, about: data, join, other })

  return {
    reported: problems.length > 0,
    button:
      problems.length === 0 && data?.can_report ? (
        <Button
          size="sm"
          variant="outline"
          writes="POST /api/problems/reports/"
          onClick={() => open(null, false)}
        >
          <Megaphone className="h-3.5 w-3.5" /> Report a problem
        </Button>
      ) : null,
    line:
      data && problems.length > 0 ? (
        <section
          aria-label="Open problems"
          className="shrink-0 border-b border-border px-6 py-2"
        >
          <KnownProblems
            problems={problems}
            onJoin={(p) => open(p, false)}
            onOther={data.can_report ? () => open(null, true) : undefined}
          />
        </section>
      ) : null,
    dialog: <ReportDialog target={target} onClose={() => setTarget(null)} />,
  }
}

export function ReportedProvider({
  reported,
  children,
}: {
  reported: boolean
  children: ReactNode
}) {
  return <Reported.Provider value={reported}>{children}</Reported.Provider>
}

/** Lines shown; an object rarely has more than one open problem. */
const SHOWN = 3

/** The open problems of an object, each with its button. */
export function KnownProblems({
  problems,
  onJoin,
  onOther,
}: {
  problems: KnownProblem[]
  onJoin: (problem: KnownProblem) => void
  onOther?: () => void
}) {
  return (
    <div className="flex items-start gap-4 text-[13px]">
      <ul className="min-w-0 flex-1 space-y-1">
        {problems.slice(0, SHOWN).map((p) => (
          <li
            key={p.id}
            className="flex min-h-6 flex-wrap items-center gap-x-3 gap-y-1"
          >
            <ProblemLine problem={p} />
            {p.waiting && (
              <Button size="xs" variant="outline" asChild>
                <Link
                  to="/monitoring/problems"
                  search={{ tab: "mine", report: p.report_id } as never}
                >
                  Answer
                </Link>
              </Button>
            )}
            {!p.mine && !p.joined && (
              <Button
                size="xs"
                variant="outline"
                writes="POST /api/problems/reports/"
                onClick={() => onJoin(p)}
              >
                I have this too
              </Button>
            )}
          </li>
        ))}
        {problems.length > SHOWN && (
          <li className="text-muted-foreground">
            {problems.length - SHOWN} more open problems
          </li>
        )}
      </ul>
      {onOther && (
        <button
          type="button"
          className="link shrink-0 leading-6 text-muted-foreground"
          onClick={onOther}
        >
          Report something else
        </button>
      )}
    </div>
  )
}
