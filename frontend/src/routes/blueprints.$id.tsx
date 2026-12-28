import { Link, createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useMemo, useState } from "react"
import { Download } from "lucide-react"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  Blueprint,
  BlueprintDeployment,
  BlueprintParameter,
  BlueprintUsedBy,
} from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { QueryError } from "@/components/query-error"
import { Loading } from "@/components/loading"
import { EmptyState } from "@/components/empty-state"
import { DataTable } from "@/components/data-table"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { KvCard } from "@/components/kv-card"
import { OverviewTable } from "@/components/overview-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { dash } from "@/components/cells/dash"
import { CodeEditor } from "@/components/code-editor"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import {
  LocalityBadge,
  PromoteToGlobalButton,
} from "@/components/locality-badge"
import { buildBlueprintDeploymentColumns } from "@/components/columns/blueprint-columns"
import { UpgradeDeploymentWizard } from "@/components/blueprints/upgrade-wizard"
import { BlueprintDeleteDialog } from "@/components/blueprints/blueprint-delete-dialog"
import { DeployBlueprintButton } from "@/components/blueprints/deploy-button"
import {
  BlueprintVersionsPanel,
  blueprintVersionsQuery,
} from "@/components/blueprints/versions-panel"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"

export const Route = createFileRoute("/blueprints/$id")({
  component: BlueprintDetail,
})

function BlueprintDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["blueprint", id],
    queryFn: () => api<Blueprint>(`/api/blueprints/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body blueprint={q.data} />
}

const TYPE_LABEL: Record<BlueprintParameter["type"], string> = {
  text: "Text",
  integer: "Number",
  boolean: "Yes / no",
  choice: "Choice",
  prefix: "Prefix",
  ip: "IP address",
  object: "Object",
}

const PARAM_COLUMNS: SimpleColumn<BlueprintParameter>[] = [
  {
    id: "label",
    header: "Setting",
    cell: (p) => <span className="font-medium">{p.label}</span>,
  },
  {
    id: "name",
    header: "Name",
    cell: (p) => <span className="font-mono text-[12px]">{p.name}</span>,
  },
  {
    id: "type",
    header: "Type",
    cell: (p) =>
      p.type === "choice" && p.choices?.length
        ? `Choice: ${p.choices.join(", ")}`
        : TYPE_LABEL[p.type],
  },
  {
    id: "default",
    header: "Default",
    cell: (p) =>
      p.default == null || p.default === "" ? (
        p.required ? (
          <span className="text-muted-foreground">Required</span>
        ) : (
          dash
        )
      ) : (
        <span className="font-mono text-[12px]">{String(p.default)}</span>
      ),
  },
  {
    id: "help",
    header: "Help",
    cell: (p) => p.help || dash,
  },
]

function Body({ blueprint: b }: { blueprint: Blueprint }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "yaml" | "versions" | "deployments" | "journal" | "history"
  >("overview")
  const nav = useNavigate()
  const { canDo, editableSites, humanIds } = useMe()
  const [deleting, setDeleting] = useState<Blueprint | null>(null)
  const goBack = useCallback(() => nav({ to: "/blueprints" }), [nav])
  const canPromote =
    !!b.owning_site && editableSites === "all" && canDo("blueprint", "change")
  const versions = useQuery(blueprintVersionsQuery(b))
  const usedBy = useQuery({
    queryKey: ["blueprint", b.id, "used-by"],
    queryFn: () =>
      api<{ results: BlueprintUsedBy[]; truncated: boolean }>(
        `/api/blueprints/${b.id}/used-by/`
      ),
  })

  return (
    <DetailShell
      backTo="/blueprints"
      backLabel="Blueprints"
      title={b.name}
      presence={{ type: "blueprint", id: b.id }}
      edit={
        canDo("blueprint", "change") && (
          <EditButton to="/blueprints/$id/edit" params={{ id: b.id }} />
        )
      }
      add={<DeployBlueprintButton blueprintId={b.id} />}
      exports={
        <DropdownMenuItem asChild>
          <a href={`/api/blueprints/${b.id}/export/`} download>
            <Download className="h-3.5 w-3.5" /> YAML file
          </a>
        </DropdownMenuItem>
      }
      remove={
        canDo("blueprint", "delete") && (
          <DeleteButton onClick={() => setDeleting(b)} />
        )
      }
      hero={
        <DetailHero
          title={b.name}
          badges={
            <>
              <LocalityBadge owningSite={b.owning_site} />
              {canPromote && (
                <PromoteToGlobalButton
                  url={`/api/blueprints/${b.id}/promote/`}
                  name={b.name}
                  invalidate={[["blueprints"], ["blueprint", b.id]]}
                />
              )}
            </>
          }
          subtitle={<span className="font-mono">{b.slug}</span>}
          description={b.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "yaml", label: "YAML" },
        { value: "versions", label: "Versions", count: versions.data?.length },
        {
          value: "deployments",
          label: "Deployments",
          count: b.deployment_count,
        },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="grid gap-4">
          <KvCard
            title="Blueprint"
            rows={[
              { label: "Version", value: `v${b.version}` },
              { label: "Makes", value: b.summary_text || dash },
              {
                label: "Scope",
                value: b.owning_site
                  ? `Local to ${b.owning_site.name}`
                  : "Global",
              },
              { label: "Deployments", value: b.deployment_count },
              {
                label: "Used by",
                value: usedBy.data?.results.length ? (
                  <>
                    {usedBy.data.results.map((p, i) => (
                      <span key={p.id}>
                        {i > 0 && ", "}
                        <Link
                          to="/blueprints/$id"
                          params={{ id: p.id }}
                          className="link whitespace-nowrap"
                        >
                          {p.name}
                        </Link>
                      </span>
                    ))}
                    {usedBy.data.truncated && " and more"}
                  </>
                ) : (
                  dash
                ),
              },
            ]}
          />
          {b.parameters.length > 0 && (
            <OverviewTable
              title="Settings"
              count={b.parameters.length}
              columns={PARAM_COLUMNS}
              data={b.parameters}
              getRowKey={(p) => p.name}
            />
          )}
        </div>
      </DetailTab>
      <DetailTab value="yaml">
        <CodeEditor
          value={b.body}
          language="yaml"
          readOnly
          height="32rem"
          aria-label="Blueprint YAML"
        />
      </DetailTab>
      <DetailTab value="versions">
        <BlueprintVersionsPanel blueprint={b} />
      </DetailTab>
      <DetailTab value="deployments">
        <Deployments
          blueprintId={b.id}
          humanIds={humanIds}
          canUpgrade={b.can_deploy}
        />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="blueprints.blueprint" objectId={b.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="blueprints.blueprint" objectId={b.id} />
      </DetailTab>
      <BlueprintDeleteDialog
        blueprint={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

function Deployments({
  blueprintId,
  humanIds,
  canUpgrade,
}: {
  blueprintId: string
  humanIds: boolean
  /** Deploy rights on blueprints: upgrading needs them (the site and each
   * object are checked by the review). */
  canUpgrade: boolean
}) {
  const [upgrading, setUpgrading] = useState<BlueprintDeployment | null>(null)
  const q = useQuery({
    queryKey: ["blueprint-deployments", "blueprint", blueprintId],
    queryFn: () =>
      apiAll<BlueprintDeployment>(
        `/api/blueprint-deployments/?blueprint=${blueprintId}`
      ),
  })
  const columns = useMemo(
    () =>
      buildBlueprintDeploymentColumns({
        humanIds,
        omit: ["blueprint"],
        onUpgrade: canUpgrade ? setUpgrading : undefined,
      }),
    [humanIds, canUpgrade]
  )
  const rows = q.data?.results ?? []
  const applied = rows.some((r) => r.state === "applied")
  // Computed when this tab opens, never on a list load.
  const drift = useQuery({
    queryKey: ["blueprint-drift", blueprintId],
    queryFn: () =>
      api<{ checked: number; differ: number; ids: string[] }>(
        `/api/blueprints/${blueprintId}/drift/`
      ),
    enabled: applied,
    staleTime: 30_000,
  })
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (rows.length === 0) return <EmptyState title="Not deployed yet." />
  const d = drift.data
  return (
    <div className="grid gap-3">
      {d && d.checked > 0 && (
        <p className="text-sm text-muted-foreground">
          {d.differ === 0
            ? "Every applied deployment matches the blueprint."
            : `${d.differ} of ${d.checked} applied ${d.checked === 1 ? "deployment differs" : "deployments differ"} from the blueprint. Open one and see Compare.`}
        </p>
      )}
      <DataTable
        data={rows}
        columns={columns}
        tableId="blueprint-deployments-of-blueprint"
        embedded
      />
      {upgrading && (
        <UpgradeDeploymentWizard
          deploymentId={upgrading.id}
          label={`${upgrading.blueprint_name} at ${upgrading.site.name}`}
          open
          onOpenChange={(o) => !o && setUpgrading(null)}
        />
      )}
    </div>
  )
}
