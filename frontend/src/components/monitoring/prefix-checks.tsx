import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  InheritedCheck,
  PrefixCheckAssignment,
  PrefixChecksResponse,
  ScheduleMode,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { OutsideGate } from "@/components/change-sets/outside-set"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { dash } from "@/components/cells/dash"
import { EmptyState } from "@/components/empty-state"
import { RowActions } from "@/components/row-actions"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { AddCheckDialog } from "./add-check-dialog"
import { EditPrefixCheckDialog } from "./edit-prefix-check-dialog"
import { FastBadge } from "./fast-badge"

export const SCHEDULE_LABELS: Record<ScheduleMode, string> = {
  follow_global: "As the tenant",
  custom_on: "Always on",
  custom_off: "Off",
}

/** "30 s", "5 min", "1 h 30 min"; without one it doesn't run. */
export function everyText(seconds: number | null): string {
  if (seconds === null) return "Doesn't run"
  if (seconds < 60 || seconds % 60) return `${seconds} s`
  const m = seconds / 60
  if (m < 60) return `${m} min`
  return m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m / 60} h`
}

type Row =
  | { own: PrefixCheckAssignment; from?: undefined }
  | { own?: undefined; from: InheritedCheck }

const nameOf = (r: Row) => (r.own ?? r.from).template.name

/** What is checked in a prefix, how often, and where each check comes from.
 * By name, as the badges in the table of addresses. */
export function PrefixChecks({
  prefix,
  data,
}: {
  prefix: { id: string; cidr: string }
  data: PrefixChecksResponse
}) {
  const qc = useQueryClient()
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<PrefixCheckAssignment | null>(null)
  const [removing, setRemoving] = useState<PrefixCheckAssignment | null>(null)
  const remove = useMutation({
    mutationFn: (a: PrefixCheckAssignment) =>
      api(`/api/monitoring/assignments/${a.id}/`, { method: "DELETE" }),
    onSuccess: (_r, a) => {
      toast.success(`Removed ${a.template.name}`)
      setRemoving(null)
      void qc.invalidateQueries({ queryKey: ["prefix-checks", prefix.id] })
      void qc.invalidateQueries({ queryKey: ["monitored-addresses"] })
    },
    onError: (err) => apiErrorToast(err),
  })
  const rows: Row[] = [
    ...data.assignments.map((own) => ({ own })),
    ...data.inherited.map((from) => ({ from })),
  ].sort((a, b) => nameOf(a).localeCompare(nameOf(b)))
  const columns: SimpleColumn<Row>[] = [
    {
      id: "name",
      header: "Check",
      flex: true,
      cell: ({ own, from }) => (
        <span className="inline-flex items-center gap-1.5 font-medium">
          {(own ?? from).template.name}
          {own && !own.enabled && <Badge variant="outline">Disabled</Badge>}
          {own && own.exclusions.length > 0 && (
            <Badge variant="secondary">
              {own.exclusions.length.toLocaleString()} excluded
            </Badge>
          )}
        </span>
      ),
    },
    {
      id: "kind",
      header: "Type",
      cell: ({ own, from }) => (
        <span className="font-mono text-xs text-muted-foreground uppercase">
          {(own ?? from).template.kind}
        </span>
      ),
    },
    {
      id: "interval",
      header: "Interval",
      cell: ({ own, from }) =>
        from?.varies.includes("interval") ? (
          "Varies"
        ) : from?.interval_ms ? (
          <FastBadge intervalMs={from.interval_ms} />
        ) : (
          <span className="num">{everyText((own ?? from).runs_every)}</span>
        ),
    },
    {
      id: "schedule",
      header: "Schedule",
      cell: ({ own, from }) => {
        if (from?.varies.includes("schedule")) return "Varies"
        const mode = own ? own.schedule_mode : from.schedule_mode
        return mode ? SCHEDULE_LABELS[mode] : dash
      },
    },
    {
      id: "children",
      header: "Child prefixes",
      cell: ({ own }) => (own ? (own.apply_to_children ? "Yes" : "No") : dash),
    },
    {
      id: "from",
      header: "Set on",
      cell: ({ from }) => {
        if (!from) return "This prefix"
        if (from.source === "policy")
          return (
            <Link to="/monitoring/policies" className="link">
              Monitoring policy
            </Link>
          )
        if (from.source === "address")
          return from.address ? (
            <span className="font-mono text-[13px]">{from.address}</span>
          ) : (
            `${from.addresses.toLocaleString()} addresses`
          )
        return from.prefix ? (
          <Link
            to="/prefixes/$id"
            params={{ id: from.prefix.id }}
            search={{ tab: "monitoring" }}
            className="link font-mono"
          >
            {from.prefix.cidr}
          </Link>
        ) : (
          "Another prefix"
        )
      },
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: ({ own }) =>
        own && (
          <RowActions
            onEdit={() => setEditing(own)}
            onDelete={() => setRemoving(own)}
            deleteLabel="Remove"
            edits="PATCH /api/monitoring/assignments/{}/"
            removes="DELETE /api/monitoring/assignments/{}/"
          />
        ),
    },
  ]
  return (
    <Section
      title="Checks"
      count={rows.length}
      actions={
        <OutsideGate type="monitoring.checkassignment">
          <Button
            writes="POST /api/monitoring/templates/"
            variant="outline"
            size="sm"
            onClick={() => setAdding(true)}
          >
            <Plus className="h-3.5 w-3.5" /> Add check
          </Button>
        </OutsideGate>
      }
    >
      {rows.length === 0 ? (
        <EmptyState title="No checks">
          A check added here runs on every address in the prefix.
        </EmptyState>
      ) : (
        <SimpleTable
          columns={columns}
          data={rows}
          getRowKey={(r) => (r.own ?? r.from).id}
        />
      )}
      <AddCheckDialog
        target={{ kind: "prefix", id: prefix.id, label: prefix.cidr }}
        open={adding}
        onOpenChange={setAdding}
      />
      {editing && (
        <EditPrefixCheckDialog
          prefixId={prefix.id}
          tenantInterval={data.tenant_interval}
          check={editing}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Remove ${removing?.template.name ?? ""}?`}
        description="The addresses in this prefix are no longer checked with it. Their history stays."
        confirmLabel="Remove"
        pendingLabel="Removing…"
        pending={remove.isPending}
        writes="DELETE /api/monitoring/assignments/{}/"
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </Section>
  )
}
