import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useMemo } from "react"

import type { BlueprintDeployment } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { useUrlSearch } from "@/lib/url-filters"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { useUrlTableFilters } from "@/components/table-filters"
import { buildBlueprintDeploymentColumns } from "@/components/columns/blueprint-columns"
import { DeployBlueprintButton } from "@/components/blueprints/deploy-button"

// Every time a blueprint was deployed: where, by whom, and what it made.

export const Route = createFileRoute("/blueprint-deployments/")({
  component: BlueprintDeploymentsPage,
})

export function BlueprintDeploymentsPage() {
  const [q, setQ] = useUrlSearch()
  const { humanIds } = useMe()
  const query = useQuery({
    queryKey: ["blueprint-deployments", q],
    queryFn: () =>
      apiAll<BlueprintDeployment>(
        `/api/blueprint-deployments/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })
  const rows = query.data?.results ?? []
  const columns = useMemo(
    () => buildBlueprintDeploymentColumns({ humanIds }),
    [humanIds]
  )
  const {
    rail,
    filteredRows,
    snapshot,
    restore,
    activeCount,
    columns: wiredColumns,
  } = useUrlTableFilters(columns, rows)

  return (
    <ListPageShell
      title="Blueprint deployments"
      backTo="/blueprints"
      backLabel="Blueprints"
      count={query.data ? filteredRows.length : undefined}
      rail={rail}
      savedViews={{
        objectType: "blueprintdeployment",
        filters: { snapshot, restore, activeCount },
      }}
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by blueprint, site…",
      }}
      actions={
        <Button variant="outline" size="sm" asChild>
          <Link to="/blueprints">Blueprints</Link>
        </Button>
      }
      add={<DeployBlueprintButton />}
      query={query}
    >
      <DataTable
        data={filteredRows}
        columns={wiredColumns}
        flexColumn="contents"
        tableId="blueprint-deployments"
      />
    </ListPageShell>
  )
}
