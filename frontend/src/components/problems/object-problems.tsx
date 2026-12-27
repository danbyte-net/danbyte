import { createContext, useContext, useMemo, useState } from "react"
import type { ReactNode } from "react"
import { useRouterState } from "@tanstack/react-router"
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
// no page does: the badge beside the name, the button in the header and the
// line under it. Without a rule and without an open problem all are nothing.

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
  const others = problems.filter((p) => !p.mine && !p.joined)
  const open = (join: KnownProblem | null, other: boolean) =>
    kind && data && setTarget({ kind, id, name, about: data, join, other })

  return {
    reported: problems.length > 0,
    button:
      others.length > 0 ? (
        <ReportButton onClick={() => open(others[0], false)}>
          I have this too
        </ReportButton>
      ) : problems.length === 0 && data?.can_report ? (
        <ReportButton onClick={() => open(null, false)}>
          Report a problem
        </ReportButton>
      ) : null,
    line:
      data && problems.length > 0 ? (
        <ProblemLines
          problems={problems}
          onOther={data.can_report ? () => open(null, true) : undefined}
        />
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

function ReportButton({
  onClick,
  children,
}: {
  onClick: () => void
  children: ReactNode
}) {
  return (
    <Button
      size="sm"
      variant="outline"
      writes="POST /api/problems/reports/"
      onClick={onClick}
    >
      <Megaphone className="h-3.5 w-3.5" /> {children}
    </Button>
  )
}

/** Lines shown; an object rarely has more than one open problem. */
const SHOWN = 3

function ProblemLines({
  problems,
  onOther,
}: {
  problems: KnownProblem[]
  onOther?: () => void
}) {
  return (
    <section
      aria-label="Open problems"
      className="flex shrink-0 items-start gap-4 border-b border-border px-6 py-2 text-[13px]"
    >
      <ul className="min-w-0 flex-1 space-y-1">
        {problems.slice(0, SHOWN).map((p) => (
          <li key={p.id}>
            <ProblemLine problem={p} />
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
          className="link shrink-0 text-muted-foreground"
          onClick={onOther}
        >
          Report something else
        </button>
      )}
    </section>
  )
}
