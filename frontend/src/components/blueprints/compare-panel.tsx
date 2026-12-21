import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { BlueprintCompare, BlueprintCompareObject } from "@/lib/api"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { OverviewTable } from "@/components/overview-table"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { KIND_ONE } from "@/components/blueprints/kinds"

// Compare a deployment with its blueprint (docs/features/blueprints.md#compare):
// every object it made against what the stored body renders now. Read only.

const STATE: Record<
  BlueprintCompareObject["state"],
  {
    label: string
    variant: "success" | "warning" | "destructive" | "secondary"
  }
> = {
  unchanged: { label: "Unchanged", variant: "success" },
  changed: { label: "Changed", variant: "warning" },
  missing: { label: "Missing", variant: "destructive" },
  hidden: { label: "Not visible", variant: "secondary" },
}

function Name({ o }: { o: BlueprintCompareObject }) {
  const route = OBJECT_DETAIL_ROUTES[o.object_type]
  if (!route || !o.id)
    return <span className="whitespace-nowrap">{o.name}</span>
  return (
    <Link to={route} params={{ id: o.id }} className="link whitespace-nowrap">
      {o.name}
    </Link>
  )
}

const COLUMNS: SimpleColumn<BlueprintCompareObject>[] = [
  {
    id: "kind",
    header: "Kind",
    cell: (o) => (
      <span className="whitespace-nowrap text-muted-foreground">
        {KIND_ONE[o.kind] ?? o.kind}
      </span>
    ),
  },
  { id: "name", header: "Object", cell: (o) => <Name o={o} /> },
  {
    id: "state",
    header: "State",
    cell: (o) => (
      <Badge variant={STATE[o.state].variant} className="whitespace-nowrap">
        {STATE[o.state].label}
      </Badge>
    ),
  },
  {
    id: "changes",
    header: "Differences",
    cell: (o) =>
      o.changes.length === 0 ? null : (
        <ul className="space-y-0.5 text-[13px]">
          {o.changes.map((c) => (
            <li key={c.field}>
              <span className="text-muted-foreground">{c.label}:</span>{" "}
              {c.actual || "-"}{" "}
              <span className="text-muted-foreground">
                (blueprint: {c.expected || "-"})
              </span>
            </li>
          ))}
        </ul>
      ),
  },
]

export function DeploymentComparePanel({ id }: { id: string }) {
  const q = useQuery({
    queryKey: ["blueprint-compare", id],
    queryFn: () =>
      api<BlueprintCompare>(`/api/blueprint-deployments/${id}/compare/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const c = q.data
  if (!c) return null
  if (!c.ok) return <EmptyState title={c.error} />
  const n = c.counts
  const parts = [
    `${n.unchanged ?? 0} unchanged`,
    n.changed ? `${n.changed} changed` : "",
    n.missing ? `${n.missing} missing` : "",
    n.not_made ? `${n.not_made} not there` : "",
    n.hidden ? `${n.hidden} not visible to you` : "",
  ].filter(Boolean)
  return (
    <div className="grid gap-4">
      <p className="text-sm text-muted-foreground">
        {c.differs
          ? parts.join(" · ")
          : "Everything matches the blueprint as deployed."}
        {c.blueprint_version != null &&
          c.blueprint_version !== c.deployed_version &&
          ` Deployed from v${c.deployed_version}; the blueprint is now v${c.blueprint_version}.`}
      </p>
      <OverviewTable
        title="Objects"
        count={c.objects.length}
        columns={COLUMNS}
        data={c.objects}
        getRowKey={(o) => o.key}
      />
      {c.not_made.length > 0 && (
        <OverviewTable
          title="Not there"
          count={c.not_made.length}
          columns={[
            {
              id: "kind",
              header: "Kind",
              cell: (o) => (
                <span className="whitespace-nowrap text-muted-foreground">
                  {KIND_ONE[o.kind] ?? o.kind}
                </span>
              ),
            },
            { id: "name", header: "Would make", cell: (o) => o.name },
          ]}
          data={c.not_made}
          getRowKey={(o, i) => `${o.kind}${i}`}
        />
      )}
    </div>
  )
}
