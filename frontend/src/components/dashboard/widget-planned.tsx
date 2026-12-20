import { useMemo } from "react"

import type { PlannedRow } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import {
  PLANNED_KIND_LABEL,
  PlannedTitle,
} from "@/components/columns/planned-columns"
import { usePlanned } from "@/components/planning/planned-list"
import { useCanViewPlanning } from "@/components/planning/object-planning"

// Dashboard widget: what is planned this week at the sites the reader works
// at, and what is late - the Planned list (docs/features/planning.md#planned)
// cut to seven days. The working site, the reader's grants and a named
// board's single site decide which sites.

function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00`)
  d.setDate(d.getDate() + days)
  const p = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** One site named by a board's scope, else none. */
function scopeSite(scope = ""): string | undefined {
  const ids = new URLSearchParams(scope).get("site")
  return ids && !ids.includes(",") ? ids : undefined
}

export function PlannedWidget({ scope }: { scope?: string }) {
  const { today, formatDate } = useDateFormat()
  const { isLoading } = useMe()
  const allowed = useCanViewPlanning()
  const params = useMemo(
    () => ({ end: addDays(today, 7), site: scopeSite(scope) }),
    [today, scope]
  )
  const q = usePlanned(params, 1, 25, allowed)
  if (isLoading || q.isLoading) return <Loading className="min-h-[80px]" />
  if (!allowed)
    return (
      <div className="flex h-full min-h-[80px] items-center justify-center text-sm text-muted-foreground">
        No access
      </div>
    )
  if (q.isError) return <QueryError error={q.error} />

  const columns: SimpleColumn<PlannedRow>[] = [
    {
      id: "date",
      header: "Date",
      cell: (r) => (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
          <span className="num">{r.date ? formatDate(r.date) : "-"}</span>
          {r.late && <Badge variant="destructive">Late</Badge>}
        </span>
      ),
    },
    {
      id: "kind",
      header: "Kind",
      cell: (r) => (
        <Badge variant="outline">{PLANNED_KIND_LABEL[r.kind]}</Badge>
      ),
    },
    {
      id: "title",
      header: "Title",
      flex: true,
      cell: (r) => (
        <span className="block truncate">
          <PlannedTitle row={r} />
        </span>
      ),
    },
    {
      id: "site",
      header: "Site",
      cell: (r) => (
        <span className="whitespace-nowrap text-muted-foreground">
          {r.site?.name ?? "-"}
        </span>
      ),
    },
  ]
  return (
    <SimpleTable
      columns={columns}
      data={q.data?.results ?? []}
      getRowKey={(r) => `${r.kind}:${r.id}`}
      empty="Nothing planned this week."
    />
  )
}
