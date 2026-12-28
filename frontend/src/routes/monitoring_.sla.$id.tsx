import { createFileRoute, useNavigate } from "@tanstack/react-router"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { useMemo, useState } from "react"
import type { ColumnDef } from "@tanstack/react-table"
import {
  FileDown,
  MessageSquarePlus,
  Pencil,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Paginated,
  SlaAgreement,
  SlaCheckGroup,
  SlaExclusion,
  SlaFiguresResponse,
  SlaIncident,
  SlaMember,
  SlaMemberFigure,
  SlaPeriodSummary,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { KvCard, dash } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { EmptyState } from "@/components/empty-state"
import { DataTable } from "@/components/data-table"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Section } from "@/components/ui/section"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { TimeCell } from "@/components/cells/time-ago"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { SlaEmailReport } from "@/components/monitoring/sla-email-report"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import {
  DetailHero,
  DetailShell,
  DetailStat,
  DetailTab,
} from "@/components/detail-shell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import {
  slaIncidentColumns,
  slaMemberColumns,
} from "@/components/columns/sla-columns"
import {
  PERIOD_LABEL,
  SlaFigureBadge,
  SlaStateBadge,
  fmtBudget,
  fmtSla,
} from "@/components/monitoring/sla-figure"
import { SlaAnalysisView } from "@/components/monitoring/sla-analysis"
import {
  SlaReportSchedules,
  slaSchedulesQuery,
} from "@/components/monitoring/sla-report-schedules"
import { SlaStaleChange } from "@/components/monitoring/sla-stale-change"
import { SlaTemplateLine } from "@/components/monitoring/sla-templates"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  SlaDownByCause,
  SlaFollowUpDialog,
} from "@/components/monitoring/sla-follow-up"
import { SlaGroupDialog } from "@/components/monitoring/sla-group-dialog"
import {
  SlaExclusionDialog,
  SlaMemberDialog,
} from "@/components/monitoring/sla-member-dialog"
import {
  exclusionMembers,
  memberRowIds,
  removableRowIds,
  selectorSummary,
} from "@/components/monitoring/sla-members"
import { fmtSpan } from "@/components/monitoring/status-strip"
import { PersonLink } from "@/components/user-avatar"

export const Route = createFileRoute("/monitoring_/sla/$id")({
  component: SlaPage,
})

const OBJECT_TYPE = "monitoring.slaagreement"

function SlaPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["sla-agreement", id],
    queryFn: () => api<SlaAgreement>(`/api/monitoring/sla-agreements/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body a={q.data} />
}

type Tab =
  | "overview"
  | "members"
  | "groups"
  | "incidents"
  | "exclusions"
  | "schedules"
  | "revisions"
  | "history"

function Body({ a }: { a: SlaAgreement }) {
  const [tab, setTab] = useUrlTab<Tab>("overview")
  const [period, setPeriod] = useState("current")
  const { canDo } = useMe()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [deleting, setDeleting] = useState(false)
  const base = `/api/monitoring/sla-agreements/${a.id}`

  const figures = useQuery({
    queryKey: ["sla-figures", a.id, period],
    queryFn: () => api<SlaFiguresResponse>(`${base}/figures/?period=${period}`),
    placeholderData: keepPreviousData,
  })
  const periods = useQuery({
    queryKey: ["sla-periods", a.id],
    queryFn: () => api<SlaPeriodSummary[]>(`${base}/periods/`),
  })
  const groups = useQuery({
    queryKey: ["sla-groups", a.id],
    queryFn: () =>
      api<Paginated<SlaCheckGroup>>(
        `/api/monitoring/sla-check-groups/?agreement=${a.id}&page_size=200`
      ),
  })
  const exclusions = useQuery(exclusionsQuery(a.id))
  const schedules = useQuery(slaSchedulesQuery(a.id))
  const revisions = useQuery(revisionsQuery(a.id))

  const refreshAll = () => {
    qc.invalidateQueries({ queryKey: ["sla-figures", a.id] })
    qc.invalidateQueries({ queryKey: ["sla-periods", a.id] })
    qc.invalidateQueries({ queryKey: ["sla-agreement", a.id] })
    qc.invalidateQueries({ queryKey: ["sla-members", a.id] })
    qc.invalidateQueries({ queryKey: ["sla-revisions", a.id] })
  }
  const recompute = useMutation({
    mutationFn: () => api(`${base}/recompute/`, { method: "POST" }),
    onSuccess: () => {
      toast.success("Figures recomputed")
      refreshAll()
    },
    onError: (e) => apiErrorToast(e),
  })
  const del = useMutation({
    mutationFn: () => api<void>(`${base}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success(`Deleted ${a.name}`)
      qc.invalidateQueries({ queryKey: ["sla-agreements"] })
      nav({ to: "/monitoring/sla" })
    },
    onError: (e) => apiErrorToast(e),
  })
  // Membership and exclusions change the figure: recompute straight away
  // rather than leave the page stale until the next scheduled run.
  const changed = () => {
    if (a.status === "active") recompute.mutate()
    else refreshAll()
  }

  const current = a.current?.figures
  const periodTabs = useMemo(() => {
    const keys = new Set<string>()
    const items = [{ value: "current", label: "This period" }]
    for (const p of periods.data ?? []) {
      if (p.state === "open" || p.state === "rolling" || keys.has(p.period_key))
        continue
      keys.add(p.period_key)
      items.push({ value: p.period_key, label: p.period_key })
    }
    return items.slice(0, 7)
  }, [periods.data])

  return (
    <DetailShell
      backTo="/monitoring/sla"
      backLabel="SLAs"
      title={a.name}
      presence={{ type: "slaagreement", id: a.id }}
      edit={
        canDo("slaagreement", "change") && (
          <EditButton to="/monitoring/sla/$id/edit" params={{ id: a.id }} />
        )
      }
      actions={
        <>
          {canDo("slaagreement", "change") && a.status === "active" && (
            <Button
              writes="POST /api/monitoring/sla-agreements/{}/recompute/"
              size="sm"
              variant="outline"
              disabled={recompute.isPending}
              onClick={() => recompute.mutate()}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              {recompute.isPending ? "Recomputing…" : "Recompute"}
            </Button>
          )}
        </>
      }
      remove={
        canDo("slaagreement", "delete") && (
          <DeleteButton onClick={() => setDeleting(true)} />
        )
      }
      hero={
        <DetailHero
          title={a.name}
          badges={
            a.status !== "active" ? (
              <Badge variant="secondary">
                {a.status === "draft" ? "Draft" : "Archived"}
              </Badge>
            ) : current ? (
              <SlaStateBadge state={current.state} />
            ) : undefined
          }
          subtitle={
            <>
              <span>For {a.for_label}</span>
              <span>
                {fmtSla(Number(a.target_pct))} · {PERIOD_LABEL[a.period]}
              </span>
              {a.template_detail && (
                <SlaTemplateLine agreement={a} onSynced={refreshAll} />
              )}
            </>
          }
          description={a.description}
          statCols={3}
          stats={
            <>
              <DetailStat
                label="This period"
                value={<SlaFigureBadge figures={current} />}
              />
              <DetailStat
                label="Budget left"
                value={
                  current ? (
                    <span className="num">
                      {fmtBudget(current.budget_left_s)}
                    </span>
                  ) : (
                    dash
                  )
                }
              />
              <DetailStat
                label="Members"
                value={<span className="num">{a.member_count}</span>}
              />
            </>
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "members", label: "Members", count: a.member_count },
        { value: "groups", label: "Check groups", count: a.group_count },
        {
          value: "incidents",
          label: "Incidents",
          // Of the period picked under Report, as the tab lists them.
          count: figures.data?.incidents?.length,
        },
        {
          value: "exclusions",
          label: "Exclusions",
          count: exclusions.data?.count,
        },
        {
          value: "schedules",
          label: "Schedules",
          count: schedules.data?.count,
        },
        {
          value: "revisions",
          label: "Revisions",
          count: revisions.data?.length,
        },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <div className="space-y-6">
          {a.stale_change && <SlaStaleChange change={a.stale_change} />}
          {/* Stored periods: the frozen figures reports are made from. */}
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card px-3 py-2">
            <span className="text-[13px] text-muted-foreground">Report</span>
            <SegmentedTabs
              value={period}
              onValueChange={setPeriod}
              items={periodTabs}
            />
            {figures.data?.computed ? (
              <div className="ml-auto flex items-center gap-2">
                <span className="text-xs text-muted-foreground">
                  {figures.data.state === "frozen"
                    ? "Frozen"
                    : figures.data.state === "closed"
                      ? "Closed"
                      : "Open"}
                </span>
                <Button size="sm" variant="outline" asChild>
                  <a href={`${base}/report/?period=${period}`} download>
                    <FileDown className="h-3.5 w-3.5" /> PDF
                  </a>
                </Button>
                <Button size="sm" variant="outline" asChild>
                  <a
                    href={`${base}/report/?period=${period}&file=csv`}
                    download
                  >
                    <FileDown className="h-3.5 w-3.5" /> CSV
                  </a>
                </Button>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button size="sm" variant="outline">
                      <FileDown className="h-3.5 w-3.5" /> Metrics
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-max">
                    {(["csv", "json"] as const).map((f) => (
                      <DropdownMenuItem key={f} asChild>
                        <a href={`${base}/metrics/?file=${f}`} download>
                          Every period, {f.toUpperCase()}
                        </a>
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
                {canDo("slaagreement", "change") && (
                  <SlaEmailReport
                    base={base}
                    period={period}
                    recipients={a.report_recipients}
                  />
                )}
              </div>
            ) : (
              <span className="ml-auto text-xs text-muted-foreground">
                {a.status === "active"
                  ? "Not computed yet - within fifteen minutes, or recompute now."
                  : "Only active agreements are computed."}
              </span>
            )}
          </div>
          <SlaAnalysisView agreement={a} periods={periods.data ?? []} />
        </div>
      </DetailTab>

      <DetailTab value="members">
        <Members
          agreement={a}
          figures={figures.data}
          groups={groups.data?.results ?? []}
          onChanged={changed}
        />
      </DetailTab>

      <DetailTab value="groups">
        <Groups
          agreement={a}
          groups={groups.data?.results ?? []}
          onChanged={() => {
            qc.invalidateQueries({ queryKey: ["sla-groups", a.id] })
            changed()
          }}
        />
      </DetailTab>

      <DetailTab value="incidents">
        <Incidents
          agreement={a}
          figures={figures.data}
          onChanged={() =>
            qc.invalidateQueries({ queryKey: ["sla-figures", a.id] })
          }
        />
      </DetailTab>

      <DetailTab value="exclusions">
        <Exclusions agreement={a} figures={figures.data} onChanged={changed} />
      </DetailTab>

      <DetailTab value="schedules">
        <SlaReportSchedules agreementId={a.id} />
      </DetailTab>

      <DetailTab value="revisions">
        <Revisions agreementId={a.id} />
      </DetailTab>

      <DetailTab value="history">
        <ChangeLogPanel objectType={OBJECT_TYPE} objectId={a.id} />
      </DetailTab>

      <ConfirmDialog
        writes="DELETE /api/monitoring/sla-agreements/{}/"
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${a.name}?`}
        description="Its groups, members and every stored period go with it. Archive it instead to keep the history."
        confirmLabel="Delete"
        pendingLabel="Deleting…"
        destructive
        pending={del.isPending}
        onConfirm={() => del.mutate()}
      />
    </DetailShell>
  )
}

function Members({
  agreement: a,
  figures,
  groups,
  onChanged,
}: {
  agreement: SlaAgreement
  figures: SlaFiguresResponse | undefined
  groups: SlaCheckGroup[]
  onChanged: () => void
}) {
  const { canDo } = useMe()
  const [adding, setAdding] = useState(false)
  const members = useQuery({
    queryKey: ["sla-members", a.id],
    queryFn: () =>
      api<Paginated<SlaMember>>(
        `/api/monitoring/sla-members/?agreement=${a.id}&current=1&page_size=500`
      ),
  })
  // A folded stack's row stands for several member rows: remove the ones
  // still in. Every request runs; the first failure is reported after.
  const remove = useMutation({
    mutationFn: async (ids: string[]) => {
      const done = await Promise.allSettled(
        ids.map((id) =>
          api<void>(`/api/monitoring/sla-members/${id}/`, { method: "DELETE" })
        )
      )
      const failed = done.find(
        (r): r is PromiseRejectedResult => r.status === "rejected"
      )
      if (failed) throw failed.reason
    },
    onSuccess: () => toast.success("Member removed"),
    onError: (e) => apiErrorToast(e),
    onSettled: () => {
      members.refetch()
      onChanged()
    },
  })
  const current = useMemo(
    () => new Set((members.data?.results ?? []).map((m) => m.id)),
    [members.data]
  )
  const canEdit = canDo("slaagreement", "change")
  const columns = useMemo<ColumnDef<SlaMemberFigure>[]>(() => {
    const cols = slaMemberColumns()
    if (!canEdit) return cols
    return [
      ...cols,
      {
        id: "actions",
        enableSorting: false,
        header: "",
        cell: ({ row }) => {
          const ids = removableRowIds(row.original, current)
          return ids.length ? (
            <Button
              writes="DELETE /api/monitoring/sla-members/{}/"
              size="icon-sm"
              variant="ghost"
              aria-label={`Remove ${row.original.name}`}
              onClick={() => remove.mutate(ids)}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          ) : null
        },
      },
    ]
  }, [canEdit, remove, current])
  // Members added since the last computation show up once it runs; list
  // them so an add is never invisible.
  const computed = new Set((figures?.members ?? []).flatMap(memberRowIds))
  const pending = (members.data?.results ?? []).filter(
    (m) => !m.excluded && !computed.has(m.id)
  )
  return (
    <div className="space-y-4">
      {canEdit && (
        <div className="flex justify-end">
          <Button
            writes="POST /api/monitoring/sla-members/bulk-add/"
            size="sm"
            onClick={() => setAdding(true)}
            disabled={groups.length === 0}
          >
            <Plus className="h-3.5 w-3.5" /> Add member
          </Button>
        </div>
      )}
      {groups.length === 0 && (
        <EmptyState title="No check groups yet">
          A member belongs to a check group, which says what is measured. Add
          one under Check groups first.
        </EmptyState>
      )}
      {pending.length > 0 && (
        <p className="text-[13px] text-muted-foreground">
          Not in the figure yet:{" "}
          {pending.map((m) => m.object?.name ?? m.object_id).join(", ")}
        </p>
      )}
      <DataTable
        columns={columns}
        data={figures?.members ?? []}
        tableId="sla-members"
        exportName={`sla-members-${a.name}`}
        exportTitle="SLA members"
        flexColumn="name"
        searchable
        searchPlaceholder="Search members…"
      />
      <SlaMemberDialog
        agreementId={a.id}
        groups={groups}
        open={adding}
        onOpenChange={setAdding}
        onAdded={() => {
          members.refetch()
          onChanged()
        }}
      />
    </div>
  )
}

function Groups({
  agreement: a,
  groups,
  onChanged,
}: {
  agreement: SlaAgreement
  groups: SlaCheckGroup[]
  onChanged: () => void
}) {
  const { canDo } = useMe()
  const [editing, setEditing] = useState<SlaCheckGroup | "new" | null>(null)
  const canEdit = canDo("slaagreement", "change")
  return (
    <div className="space-y-4">
      {canEdit && (
        <div className="flex justify-end">
          <Button
            writes="POST /api/monitoring/sla-check-groups/"
            size="sm"
            onClick={() => setEditing("new")}
          >
            <Plus className="h-3.5 w-3.5" /> New group
          </Button>
        </div>
      )}
      {groups.length === 0 && (
        <EmptyState title="No check groups yet">
          A check group names the checks that count for a class of equipment.
        </EmptyState>
      )}
      {groups.map((g) => (
        <Section
          key={g.id}
          title={g.name}
          count={g.member_count}
          actions={
            canEdit && (
              <Button
                writes="POST /api/monitoring/sla-check-groups/"
                size="sm"
                variant="outline"
                onClick={() => setEditing(g)}
              >
                <Pencil className="h-3.5 w-3.5" /> Edit
              </Button>
            )
          }
        >
          <KvCard
            title="Measured"
            rows={[
              {
                label: "Checks",
                value: g.items.length ? (
                  <span className="flex flex-wrap gap-1">
                    {g.items.map((i) => (
                      <Badge
                        key={i.template}
                        variant={i.counts ? "secondary" : "outline"}
                      >
                        {i.template_name}
                        {!i.counts && " · informational"}
                      </Badge>
                    ))}
                  </span>
                ) : (
                  "Every check on the address"
                ),
              },
              {
                label: "Addresses",
                value: g.target === "all" ? "Every address" : "Primary address",
              },
              {
                label: "Combine",
                value: g.combine === "all" ? "All must pass" : "Weighted",
              },
              {
                label: "Selector",
                value: selectorSummary(g),
              },
            ]}
          />
        </Section>
      ))}
      <SlaGroupDialog
        agreementId={a.id}
        group={editing && editing !== "new" ? editing : undefined}
        open={editing !== null}
        onOpenChange={(o) => !o && setEditing(null)}
        onSaved={onChanged}
      />
    </div>
  )
}

function Incidents({
  agreement: a,
  figures,
  onChanged,
}: {
  agreement: SlaAgreement
  figures: SlaFiguresResponse | undefined
  onChanged: () => void
}) {
  const { canDo } = useMe()
  const [following, setFollowing] = useState<SlaIncident | null>(null)
  const canEdit = canDo("slaagreement", "change")
  const columns = useMemo<ColumnDef<SlaIncident>[]>(() => {
    const cols = slaIncidentColumns()
    if (!canEdit) return cols
    return [
      ...cols,
      {
        id: "actions",
        enableSorting: false,
        header: "",
        cell: ({ row }) => (
          <Button
            size="icon-sm"
            variant="ghost"
            aria-label="Follow up"
            onClick={() => setFollowing(row.original)}
          >
            <MessageSquarePlus className="h-3.5 w-3.5" />
          </Button>
        ),
      },
    ]
  }, [canEdit])
  const causes = figures?.by_cause ?? []
  return (
    <div className="space-y-4">
      {causes.some((c) => c.cause) && (
        <Section title="Down time by cause">
          <SlaDownByCause rows={causes} />
        </Section>
      )}
      <DataTable
        columns={columns}
        data={figures?.incidents ?? []}
        tableId="sla-incidents"
        exportName={`sla-incidents-${a.name}`}
        exportTitle="SLA incidents"
        flexColumn="members"
        searchable
        searchPlaceholder="Search incidents…"
      />
      <SlaFollowUpDialog
        agreementId={a.id}
        incident={following}
        onOpenChange={(o) => !o && setFollowing(null)}
        onSaved={onChanged}
      />
    </div>
  )
}

const exclusionsQuery = (agreementId: string) => ({
  queryKey: ["sla-exclusions", agreementId],
  queryFn: () =>
    api<Paginated<SlaExclusion>>(
      `/api/monitoring/sla-exclusions/?agreement=${agreementId}&page_size=200`
    ),
})

function Exclusions({
  agreement: a,
  figures,
  onChanged,
}: {
  agreement: SlaAgreement
  figures: SlaFiguresResponse | undefined
  onChanged: () => void
}) {
  const { canDo } = useMe()
  const [adding, setAdding] = useState(false)
  const q = useQuery(exclusionsQuery(a.id))
  const del = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/monitoring/sla-exclusions/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Exclusion removed")
      q.refetch()
      onChanged()
    },
    onError: (e) => apiErrorToast(e),
  })
  const canEdit = canDo("slaagreement", "change")
  // Every row of a folded stack names it; the dialog offers the stack once.
  const { table: names, options: memberOptions } = exclusionMembers(
    figures?.members ?? []
  )
  const columns: ColumnDef<SlaExclusion>[] = [
    {
      id: "from",
      accessorFn: (r) => r.starts_at,
      header: "From",
      cell: ({ row }) => <TimeCell iso={row.original.starts_at} />,
    },
    {
      id: "length",
      accessorFn: (r) => Date.parse(r.ends_at) - Date.parse(r.starts_at),
      header: "Length",
      cell: ({ row }) => (
        <span className="num">
          {fmtSpan(
            Date.parse(row.original.ends_at) -
              Date.parse(row.original.starts_at)
          )}
        </span>
      ),
    },
    {
      id: "member",
      accessorFn: (r) => r.member ?? "",
      header: "Member",
      cell: ({ row }) =>
        row.original.member
          ? (names.get(row.original.member) ?? "Member")
          : "Whole agreement",
    },
    {
      id: "reason",
      accessorFn: (r) => r.reason,
      header: "Reason",
      cell: ({ row }) => row.original.reason,
    },
    {
      id: "by",
      accessorFn: (r) => r.created_by_name ?? "",
      header: "By",
      cell: ({ row }) =>
        row.original.created_by_name ? (
          <PersonLink
            name={row.original.created_by_name}
            username={row.original.created_by_name}
          />
        ) : (
          dash
        ),
    },
    ...(canEdit
      ? [
          {
            id: "actions",
            enableSorting: false,
            header: "",
            cell: ({ row }) => (
              <Button
                writes="DELETE /api/monitoring/sla-exclusions/{}/"
                size="icon-sm"
                variant="ghost"
                aria-label="Remove exclusion"
                onClick={() => del.mutate(row.original.id)}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            ),
          } satisfies ColumnDef<SlaExclusion>,
        ]
      : []),
  ]
  return (
    <div className="space-y-4">
      {canEdit && (
        <div className="flex justify-end">
          <Button
            writes="POST /api/monitoring/sla-members/bulk-add/"
            size="sm"
            onClick={() => setAdding(true)}
          >
            <Plus className="h-3.5 w-3.5" /> Exclude time
          </Button>
        </div>
      )}
      <DataTable
        columns={columns}
        data={q.data?.results ?? []}
        tableId="sla-exclusions"
        exportName={`sla-exclusions-${a.name}`}
        exportTitle="SLA exclusions"
        flexColumn="reason"
      />
      <SlaExclusionDialog
        agreementId={a.id}
        members={memberOptions}
        open={adding}
        onOpenChange={setAdding}
        onSaved={() => {
          q.refetch()
          onChanged()
        }}
      />
    </div>
  )
}

const RULE_LABEL: Record<string, string> = {
  target_pct: "Target",
  warning_pct: "At risk below",
  period: "Period",
  timezone: "Time zone",
  service_hours: "Service hours",
  holiday_calendar_id: "Holidays",
  count_degraded_as: "Degraded counts as",
  count_stale_as: "Down for long counts as",
  count_unknown_as: "Unknown counts as",
  exclude_maintenance: "Exclude maintenance",
  min_outage_seconds: "Ignore outages under",
  aggregation: "Members combine as",
  effective_from: "Counts from",
  credit_tiers: "Credit tiers",
  period_fee: "Fee per period",
  currency: "Currency",
}

const revisionsQuery = (agreementId: string) => ({
  queryKey: ["sla-revisions", agreementId],
  queryFn: () =>
    api<
      {
        number: number
        rules: Record<string, unknown>
        created_at: string
        created_by: string | null
      }[]
    >(`/api/monitoring/sla-agreements/${agreementId}/revisions/`),
})

function Revisions({ agreementId }: { agreementId: string }) {
  const q = useQuery(revisionsQuery(agreementId))
  if (q.isLoading) return <Loading />
  const revs = q.data ?? []
  return (
    <div className="space-y-4">
      {revs.map((r, i) => {
        const prev = i + 1 < revs.length ? revs[i + 1].rules : undefined
        const changed = prev
          ? Object.keys(RULE_LABEL).filter(
              (k) => JSON.stringify(r.rules[k]) !== JSON.stringify(prev[k])
            )
          : []
        return (
          <Section
            key={r.number}
            title={`Revision ${r.number}`}
            description={r.created_by ?? undefined}
            actions={<TimeCell iso={r.created_at} />}
          >
            {prev ? (
              <KvCard
                title="Changed"
                rows={changed.map((k) => ({
                  label: RULE_LABEL[k],
                  value: (
                    <span className="font-mono text-[12px]">
                      {JSON.stringify(prev[k])} → {JSON.stringify(r.rules[k])}
                    </span>
                  ),
                }))}
              />
            ) : (
              <p className="text-[13px] text-muted-foreground">
                The first set of rules.
              </p>
            )}
          </Section>
        )
      })}
    </div>
  )
}
