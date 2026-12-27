import { Link } from "@tanstack/react-router"

import { useMe } from "@/lib/use-me"
import { useUrlPatch, useUrlText } from "@/lib/use-url-state"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { Loading } from "@/components/loading"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import { MyReports } from "./my-reports"
import { ProblemList } from "./problem-list"
import { RuleList } from "./rule-list"
import { ProblemSettingsForm } from "./settings-form"
import { UncoveredList } from "./uncovered-list"
import {
  useProblemAccess,
  useProblemCounts,
  useProblemRules,
} from "./use-problems"

type Tab = "problems" | "mine" | "rules" | "uncovered" | "settings"

/** Monitoring → Problems. Everybody has My reports; the other tabs are there
 * for who may open them. */
export function ProblemsPage() {
  const access = useProblemAccess()
  const { canDo } = useMe()
  const [asked] = useUrlText("tab")
  const patch = useUrlPatch()
  const counts: Partial<Record<Tab, number>> = useProblemCounts({
    problems: !!access.data?.problems,
    rules: !!access.data?.rules,
  })
  if (access.isLoading) return <Loading />

  // When the server doesn't say, the own reports are there all the same.
  const may = access.data ?? {
    problems: false,
    rules: canDo("problemrule", "view"),
    settings: false,
    teams: [],
  }
  const items: { value: Tab; label: string }[] = [
    ...(may.problems
      ? [{ value: "problems" as const, label: "Problems" }]
      : []),
    { value: "mine", label: "My reports" },
    ...(may.rules
      ? [
          { value: "rules" as const, label: "Rules" },
          { value: "uncovered" as const, label: "Not covered" },
        ]
      : []),
    ...(may.settings
      ? [{ value: "settings" as const, label: "Settings" }]
      : []),
  ]
  const tab = items.find((i) => i.value === asked)?.value ?? items[0].value
  const tabs = items.length > 1 && (
    <SegmentedTabs
      label="Problems"
      value={tab}
      onValueChange={(v) =>
        // Each tab has its own filters and pages.
        patch({
          tab: v === items[0].value ? undefined : v,
          page: undefined,
          kind: undefined,
          team: undefined,
          state: undefined,
          q: undefined,
          report: undefined,
        })
      }
      items={items.map((i) => ({ ...i, count: counts[i.value] }))}
    />
  )
  const add = canDo("problemrule", "add") && <AddRule />

  if (tab === "problems") return <ProblemList tabs={tabs} access={may} />
  if (tab === "mine") return <MyReports tabs={tabs} />
  if (tab === "rules") return <Rules tabs={tabs} add={add} />
  if (tab === "uncovered") return <UncoveredList tabs={tabs} add={add} />
  return (
    <ListPageShell title="Problems" tabs={tabs}>
      <ProblemSettingsForm />
    </ListPageShell>
  )
}

export function AddRule({ team }: { team?: string }) {
  return (
    <Button size="sm" asChild>
      <Link
        to="/monitoring/problems/rules/new"
        search={(team ? { team } : {}) as never}
      >
        Add rule
      </Link>
    </Button>
  )
}

function Rules({ tabs, add }: { tabs: React.ReactNode; add: React.ReactNode }) {
  const q = useProblemRules()
  const rows = q.data?.results ?? []
  return (
    <ListPageShell title="Problems" tabs={tabs} add={add} query={q}>
      {rows.length === 0 ? (
        <EmptyState title="No rules yet.">
          A rule says which on-call team gets the problems of which objects.
          {add && <div className="mt-3">{add}</div>}
        </EmptyState>
      ) : (
        <RuleList rules={rows} />
      )}
    </ListPageShell>
  )
}

/** The tab Responsible for on the page of an on-call team. */
export function TeamRules({ teamId }: { teamId: string }) {
  const q = useProblemRules(teamId)
  const { canDo } = useMe()
  const add = canDo("problemrule", "add") && <AddRule team={teamId} />
  if (q.isLoading) return <Loading />
  const rows = q.data?.results ?? []
  return rows.length === 0 ? (
    <EmptyState title="No rules yet.">
      A rule says which objects this team gets the problems of.
      {add && <div className="mt-3">{add}</div>}
    </EmptyState>
  ) : (
    <div className="space-y-2">
      {add && <div className="flex justify-end">{add}</div>}
      <RuleList rules={rows} team={teamId} />
    </div>
  )
}
