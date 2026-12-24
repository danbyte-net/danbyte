import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Paginated,
  SlaAgreement,
  SlaTemplate,
  SlaTemplateChange,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { SimpleTable } from "@/components/ui/simple-table"
import { PERIOD_LABEL, fmtSla } from "./sla-figure"

export const TEMPLATES_URL = "/api/monitoring/sla-templates/"

/** The fields a template sets, as the agreement form labels them. */
export const TEMPLATE_FIELD_LABEL: Record<string, string> = {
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
  objectives: "Latency objectives",
  objectives_in_state: "Objectives count in the state",
  credit_tiers: "Credit tiers",
  period_fee: "Fee per period",
  currency: "Currency",
}

export function useSlaTemplates(enabled = true) {
  const { canDo } = useMe()
  return useQuery({
    queryKey: ["sla-templates"],
    queryFn: () =>
      api<Paginated<SlaTemplate>>(`${TEMPLATES_URL}?page_size=200`),
    enabled: enabled && canDo("slatemplate", "view"),
    staleTime: 60_000,
  })
}

const fieldLabel = (c: SlaTemplateChange) =>
  TEMPLATE_FIELD_LABEL[c.field] ?? c.field

/** "Differs" with both values of each field on hover, or "In sync". */
export function TemplateSyncBadge({
  changes,
  template,
}: {
  changes: SlaTemplateChange[]
  /** The template's name. */
  template: string
}) {
  if (!changes.length) return <Badge variant="success">In sync</Badge>
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant="warning">Differs · {changes.length}</Badge>
      </TooltipTrigger>
      <TooltipContent variant="panel" className="block max-w-sm">
        <ul className="space-y-0.5">
          {changes.map((c) => (
            <li key={c.field}>
              {fieldLabel(c)}: {c.here} here, {c.template} in {template}
            </li>
          ))}
        </ul>
      </TooltipContent>
    </Tooltip>
  )
}

/** What a sync will change, before it does. One agreement or several. */
export function SyncDialog({
  template,
  agreements,
  pending,
  onConfirm,
  onClose,
}: {
  template: string
  agreements: { id: string; name: string; changes: SlaTemplateChange[] }[]
  pending: boolean
  onConfirm: () => void
  onClose: () => void
}) {
  const one = agreements.length === 1
  const rows = agreements.flatMap((a) =>
    a.changes.map((c) => ({ ...c, key: `${a.id}-${c.field}`, name: a.name }))
  )
  return (
    <Dialog open onOpenChange={(o) => !o && !pending && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>
            Sync {one ? agreements[0].name : `${agreements.length} agreements`}{" "}
            with {template}
          </DialogTitle>
          <DialogDescription>
            The running period follows the new rules at once. Closed periods
            keep theirs.
          </DialogDescription>
        </DialogHeader>
        <div className="max-h-80 overflow-y-auto">
          <SimpleTable
            columns={[
              ...(one
                ? []
                : [
                    {
                      id: "agreement",
                      header: "Agreement",
                      cell: (r: Row) => r.name,
                    },
                  ]),
              { id: "rule", header: "Rule", cell: (r: Row) => fieldLabel(r) },
              {
                id: "now",
                header: "Now",
                cell: (r: Row) => (
                  <span className="text-muted-foreground">{r.here}</span>
                ),
              },
              { id: "after", header: "After", cell: (r: Row) => r.template },
            ]}
            data={rows}
            getRowKey={(r) => r.key}
          />
        </div>
        <div className="flex justify-end gap-2">
          <Button
            size="sm"
            variant="outline"
            disabled={pending}
            onClick={onClose}
          >
            Cancel
          </Button>
          <Button size="sm" disabled={pending} onClick={onConfirm}>
            {pending ? "Syncing…" : "Sync"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
type Row = SlaTemplateChange & { key: string; name: string }

/** The agreement's template on its page, with Sync while it differs. */
export function SlaTemplateLine({
  agreement: a,
  onSynced,
}: {
  agreement: SlaAgreement
  onSynced: () => void
}) {
  const { canDo } = useMe()
  const t = a.template_detail
  const [asking, setAsking] = useState(false)
  const sync = useMutation({
    mutationFn: () =>
      api(`/api/monitoring/sla-agreements/${a.id}/sync-template/`, {
        method: "POST",
      }),
    onSuccess: () => {
      toast.success(`Synced with ${t?.name}`)
      setAsking(false)
      onSynced()
    },
    onError: (e) => apiErrorToast(e),
  })
  if (!t) return null
  return (
    <span className="inline-flex items-center gap-1.5">
      Template{" "}
      {canDo("slatemplate", "view") ? (
        <Link
          to="/monitoring/sla/templates/$id"
          params={{ id: t.id }}
          className="link"
        >
          {t.name}
        </Link>
      ) : (
        t.name
      )}
      <TemplateSyncBadge changes={t.changes} template={t.name} />
      {t.differs.length > 0 &&
        canDo("slaagreement", "change") &&
        canDo("slatemplate", "view") && (
          <Button
            writes="POST /api/monitoring/sla-agreements/{}/sync-template/"
            size="sm"
            variant="link"
            className="h-auto p-0"
            onClick={() => setAsking(true)}
          >
            Sync…
          </Button>
        )}
      {asking && (
        <SyncDialog
          template={t.name}
          agreements={[{ id: a.id, name: a.name, changes: t.changes }]}
          pending={sync.isPending}
          onConfirm={() => sync.mutate()}
          onClose={() => setAsking(false)}
        />
      )}
    </span>
  )
}

/** Templates (tiers), opened from the SLAs list's Setup menu. */
export function SlaTemplatesDialog({
  open,
  onOpenChange: setOpen,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { canDo } = useMe()
  if (!canDo("slatemplate", "view")) return null
  return (
    <>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>SLA templates</DialogTitle>
            <DialogDescription>
              Rules an agreement is made from and kept in sync with.
            </DialogDescription>
          </DialogHeader>
          {open && <Templates onLeave={() => setOpen(false)} />}
        </DialogContent>
      </Dialog>
    </>
  )
}

function Templates({ onLeave }: { onLeave: () => void }) {
  const { canDo } = useMe()
  const q = useSlaTemplates()
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const rows = q.data?.results ?? []
  return (
    <div className="grid gap-3">
      {rows.length === 0 ? (
        <EmptyState title="No templates yet." />
      ) : (
        <ul className="divide-y divide-border rounded-md border border-border">
          {rows.map((t) => (
            <li key={t.id} className="flex items-center gap-3 px-3 py-2">
              <div className="min-w-0 flex-1">
                <Link
                  to="/monitoring/sla/templates/$id"
                  params={{ id: t.id }}
                  className="link text-[13px] font-medium"
                  onClick={onLeave}
                >
                  {t.name}
                </Link>
                <div className="num text-xs text-muted-foreground">
                  {fmtSla(Number(t.target_pct))} · {PERIOD_LABEL[t.period]}
                </div>
              </div>
              <span className="num text-xs whitespace-nowrap text-muted-foreground">
                {t.agreement_count} agreement
                {t.agreement_count === 1 ? "" : "s"}
              </span>
            </li>
          ))}
        </ul>
      )}
      {canDo("slatemplate", "add") && (
        <div>
          <Button size="sm" asChild>
            <Link to="/monitoring/sla/templates/new" onClick={onLeave}>
              <Plus className="h-3.5 w-3.5" /> New template
            </Link>
          </Button>
        </div>
      )}
    </div>
  )
}
