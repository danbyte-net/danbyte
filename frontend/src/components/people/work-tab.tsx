import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { apiAll } from "@/lib/api-all"
import type {
  BlueprintDeployment,
  PersonPage,
  PlannedKind,
  PlannedPage,
} from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DataTable } from "@/components/data-table"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { PlannedTable } from "@/components/planning/planned-list"
import { buildBlueprintDeploymentColumns } from "@/components/columns/blueprint-columns"

type Kind = "all" | Exclude<PlannedKind, "maintenance">

const KINDS: { value: Kind; label: string }[] = [
  { value: "all", label: "All" },
  { value: "task", label: "Tasks" },
  { value: "change", label: "Planned changes" },
  { value: "delivery", label: "Deliveries" },
]

/** Both lists of the tab: what is open, and the blueprints deployed. Nothing
 * until the second is known. */
export function workCount(
  work: PersonPage["work"],
  deployments: number | undefined
): number | undefined {
  if (deployments === undefined) return undefined
  return Object.values(work).reduce((n, w) => n + w.count, deployments)
}

/** What is open for them, late first, and the blueprints they deployed. */
export function PersonWorkTab({ person }: { person: PersonPage }) {
  const { canDo } = useMe()
  const [kind, setKind] = useUrlTab<Kind>(
    "all",
    "kind",
    KINDS.map((k) => k.value)
  )
  const [data, setData] = useState<PlannedPage | undefined>()
  const params = useMemo(
    () => ({
      person: String(person.id),
      undated: "1",
      kind: kind === "all" ? undefined : kind,
    }),
    [person.id, kind]
  )
  const kinds = KINDS.filter((k) => k.value === "all" || k.value in person.work)
  return (
    <div className="space-y-6">
      {kinds.length > 1 && (
        <PlannedTable
          params={params}
          omit={OMIT}
          emptyTitle="Nothing open."
          tableId="person-work"
          onPage={setData}
          toolbar={
            <SegmentedTabs<Kind>
              label="Kind"
              value={kind}
              onValueChange={setKind}
              items={kinds.map((k) => ({
                ...k,
                count: k.value === "all" ? undefined : data?.kinds[k.value],
              }))}
            />
          }
        />
      )}
      {canDo("blueprintdeployment", "view") && (
        <Deployments personId={person.id} />
      )}
    </div>
  )
}

// Every row is theirs; applying a change is done where it is planned.
const OMIT: ("person" | "actions")[] = ["person", "actions"]

function Deployments({ personId }: { personId: number }) {
  const { humanIds } = useMe()
  const q = useQuery({
    queryKey: ["blueprint-deployments", "person", personId],
    queryFn: () =>
      apiAll<BlueprintDeployment>(
        `/api/blueprint-deployments/?person=${personId}`
      ),
  })
  const columns = useMemo(
    () => buildBlueprintDeploymentColumns({ humanIds, omit: ["by"] }),
    [humanIds]
  )
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data?.results.length) return null
  return (
    <section>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wide uppercase">
        Blueprints deployed
      </h2>
      <DataTable
        data={q.data.results}
        columns={columns}
        embedded
        flexColumn="contents"
        tableId="person-deployments"
      />
    </section>
  )
}
