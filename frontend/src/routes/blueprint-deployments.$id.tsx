import { createFileRoute, Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { BlueprintDeployment, BlueprintDeploymentObject } from "@/lib/api"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { useUrlTab } from "@/lib/use-url-tab"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmptyState } from "@/components/empty-state"
import { KvCard, dash } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { OverviewTable } from "@/components/overview-table"
import { QueryError } from "@/components/query-error"
import { TimeCell } from "@/components/cells/time-ago"
import { CodeEditor } from "@/components/code-editor"
import { Badge } from "@/components/ui/badge"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { KIND_ONE } from "@/components/blueprints/kinds"

export const Route = createFileRoute("/blueprint-deployments/$id")({
  component: DeploymentPage,
})

function DeploymentPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["blueprint-deployment", id],
    queryFn: () =>
      api<BlueprintDeployment>(`/api/blueprint-deployments/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body d={q.data} />
}

/** One made object: a link to it, or why there is none. */
function ObjectName({ o }: { o: BlueprintDeploymentObject }) {
  if (o.hidden)
    return <span className="text-muted-foreground">Not visible to you</span>
  const route = OBJECT_DETAIL_ROUTES[o.object_type]
  if (!o.exists)
    return (
      <span className="flex items-center gap-2">
        <span className="text-muted-foreground line-through">{o.name}</span>
        <Badge variant="secondary">Deleted</Badge>
      </span>
    )
  if (!route || !o.id) return <span>{o.name}</span>
  return (
    <Link to={route} params={{ id: o.id }} className="link whitespace-nowrap">
      {o.name}
    </Link>
  )
}

const OBJECT_COLUMNS: SimpleColumn<BlueprintDeploymentObject>[] = [
  {
    id: "kind",
    header: "Kind",
    cell: (o) => (
      <span className="whitespace-nowrap text-muted-foreground">
        {KIND_ONE[o.kind] ?? o.kind}
      </span>
    ),
  },
  { id: "name", header: "Object", cell: (o) => <ObjectName o={o} /> },
  {
    id: "ref",
    header: "Ref",
    cell: (o) =>
      o.ref ? <span className="font-mono text-[12px]">{o.ref}</span> : dash,
  },
]

function Body({ d }: { d: BlueprintDeployment }) {
  const [tab, setTab] = useUrlTab<"overview" | "yaml" | "journal" | "history">(
    "overview"
  )
  const objects = d.objects ?? []
  const values = Object.entries(d.values)
  return (
    <DetailShell
      backTo="/blueprint-deployments"
      backLabel="Blueprint deployments"
      title={`${d.blueprint_name} at ${d.site.name}`}
      hero={
        <DetailHero
          title={`${d.blueprint_name} at ${d.site.name}`}
          subtitle={d.summary_text}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "yaml", label: "YAML" },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="grid gap-4">
          <KvCard
            title="Deployment"
            rows={[
              {
                label: "Blueprint",
                value: d.blueprint ? (
                  <Link
                    to="/blueprints/$id"
                    params={{ id: d.blueprint.id }}
                    className="link"
                  >
                    {d.blueprint_name} v{d.blueprint_version}
                  </Link>
                ) : (
                  `${d.blueprint_name} v${d.blueprint_version}`
                ),
              },
              {
                label: "Version",
                value:
                  d.version && d.blueprint ? (
                    <Link
                      to="/blueprints/$id"
                      params={{ id: d.blueprint.id }}
                      search={{ tab: "versions" }}
                      className="link"
                    >
                      v{d.version.version}
                    </Link>
                  ) : (
                    <span className="text-muted-foreground">
                      Not a saved version
                    </span>
                  ),
              },
              {
                label: "Site",
                value: (
                  <Link
                    to="/sites/$id"
                    params={{ id: d.site.id }}
                    className="link"
                  >
                    {d.site.name}
                  </Link>
                ),
              },
              { label: "Location", value: d.location?.name ?? dash },
              { label: "By", value: d.created_by?.name ?? dash },
              { label: "Deployed", value: <TimeCell iso={d.created_at} /> },
              { label: "Change log", value: d.cause || dash },
            ]}
          />
          {values.length > 0 && (
            <KvCard
              title="Settings"
              rows={values.map(([k, v]) => ({
                label: k,
                value: (
                  <span className="font-mono text-[12px]">
                    {typeof v === "object" ? JSON.stringify(v) : String(v)}
                  </span>
                ),
              }))}
            />
          )}
          {objects.length === 0 ? (
            <EmptyState title="Made nothing." />
          ) : (
            <OverviewTable
              title="Made"
              count={objects.length}
              columns={OBJECT_COLUMNS}
              data={objects}
              getRowKey={(o, i) => `${o.object_type}${o.id ?? i}`}
            />
          )}
        </div>
      </DetailTab>
      <DetailTab value="yaml">
        <CodeEditor
          value={d.body}
          language="yaml"
          readOnly
          height="32rem"
          aria-label="Blueprint YAML as deployed"
        />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel
          objectType="blueprints.blueprintdeployment"
          objectId={d.id}
        />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel
          objectType="blueprints.blueprintdeployment"
          objectId={d.id}
        />
      </DetailTab>
    </DetailShell>
  )
}
