import { useEffect, useState } from "react"
import type { ReactNode } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import {
  Activity,
  ArrowUpCircle,
  BellOff,
  Check,
  Hourglass,
  Network,
} from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { MonitoringAlert } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import type { OnCallWorkAlert } from "@/lib/oncall"
import { SortHeader } from "@/components/data-table"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import { Moment } from "@/components/columns/problem-columns"
import { AlertProgress } from "@/components/oncall/alert-mails"
import { SeverityBadge } from "@/components/monitoring/severity-badge"
import { ProblemObjectLink } from "@/components/problems/badges"
import { CheckStatusBadge } from "@/components/monitoring/status-badge"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// The one source of truth for "a table of alerts": the Alerts page and a
// root cause's explained alerts build here.

export type AlertColumnId =
  "severity" | "ip" | "check" | "state" | "oncall" | "opened" | "duration"

export function humanDuration(ms: number): string {
  const s = Math.max(Math.floor(ms / 1000), 0)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ${m % 60}m`
  const d = Math.floor(h / 24)
  return `${d}d ${h % 24}h`
}

/** Whether the acknowledgement was written back to Zabbix (#162): "ok",
 * "failed", or null when the alert was never Zabbix's to begin with. */
function zabbixAck(a: MonitoringAlert): "ok" | "failed" | null {
  const stamp = a.detail.zabbix_ack as
    { acknowledged?: boolean; error?: string } | undefined
  if (!stamp || !a.acknowledged) return null
  return stamp.error ? "failed" : stamp.acknowledged ? "ok" : null
}

function Chip({ tip, children }: { tip: ReactNode; children: ReactNode }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent variant="panel">{tip}</TooltipContent>
    </Tooltip>
  )
}

/** "m:ss" until a held alert is decided, ticking. */
function useCountdown(until: string | null): string {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!until) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [until])
  if (!until) return ""
  const left = Math.max(Math.ceil((new Date(until).getTime() - now) / 1000), 0)
  return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`
}

/** "Held · 0:42" - waiting for its upstreams' checks (#450). */
export function HeldChip({ until }: { until: string | null }) {
  const left = useCountdown(until)
  return (
    <Chip tip="Waiting for its upstreams' checks before it is sent">
      <Badge variant="info" className="gap-1 text-[10px]">
        <Hourglass className="h-3 w-3" /> Held{left ? ` · ${left}` : ""}
      </Badge>
    </Chip>
  )
}

/** "Explained by core-1" - a down upstream accounts for it (#450). */
export function ExplainedChip({
  rootCause,
}: {
  rootCause: NonNullable<MonitoringAlert["root_cause"]>
}) {
  return (
    <Badge variant="secondary" className="gap-1 text-[10px]" asChild>
      <Link to="/root-causes/$id" params={{ id: rootCause.id }}>
        <Network className="h-3 w-3" /> Explained by {rootCause.device.name}
      </Link>
    </Badge>
  )
}

/** The alert's chips: escalated, flapping, silenced, held, explained, ack.
 * Without `ack` where a column says who acknowledged. */
export function AlertStateCell({
  a,
  ack = true,
}: {
  a: MonitoringAlert
  ack?: boolean
}) {
  return (
    <div className="flex items-center gap-1.5">
      <CheckStatusBadge status={a.check_status} />
      {a.escalated && (
        <Chip tip="Escalated to critical after firing unacknowledged">
          <Badge variant="destructive" className="gap-1 text-[10px]">
            <ArrowUpCircle className="h-3 w-3" /> escalated
          </Badge>
        </Chip>
      )}
      {a.flapping && (
        <Chip tip="Opening and clearing repeatedly - reminders paused">
          <Badge variant="warning" className="gap-1 text-[10px]">
            <Activity className="h-3 w-3" /> flapping
          </Badge>
        </Chip>
      )}
      {a.silenced && (
        <Chip tip="Muted by an active silence or maintenance window">
          <Badge variant="secondary" className="gap-1 text-[10px]">
            <BellOff className="h-3 w-3" /> silenced
          </Badge>
        </Chip>
      )}
      {a.status === "firing" && a.notify_state === "held" && (
        <HeldChip until={a.notify_after} />
      )}
      {a.root_cause && <ExplainedChip rootCause={a.root_cause} />}
      {ack && a.acknowledged && (
        <Chip
          tip={
            (a.acknowledged_by_name ? `by ${a.acknowledged_by_name}` : "Ack") +
            (a.ack_note ? ` - ${a.ack_note}` : "")
          }
        >
          <Badge variant="outline" className="gap-1 text-[10px]">
            <Check className="h-3 w-3" /> ack
            {zabbixAck(a) === "ok" && (
              <span className="text-muted-foreground">· Zabbix</span>
            )}
            {zabbixAck(a) === "failed" && (
              <span className="text-destructive">· not in Zabbix</span>
            )}
          </Badge>
        </Chip>
      )}
    </div>
  )
}

/** Acknowledge / clear-acknowledgement toggle for one firing alert. `labelled`:
 * Acknowledge is a word, not only an icon. */
export function AlertAckButton({
  a,
  labelled = false,
}: {
  a: MonitoringAlert
  labelled?: boolean
}) {
  const qc = useQueryClient()

  const ack = useMutation({
    mutationFn: (unack: boolean) =>
      api<MonitoringAlert>(
        `/api/monitoring/alerts/${a.id}/ack/${unack ? "?action=unack" : ""}`,
        { method: "POST", body: JSON.stringify({}) }
      ),
    onSuccess: (_d, unack) => {
      toast.success(unack ? "Acknowledgement cleared" : "Alert acknowledged")
      qc.invalidateQueries({ queryKey: ["alerts"] })
      qc.invalidateQueries({ queryKey: ["root-cause"] })
      qc.invalidateQueries({ queryKey: ["oncall"] })
    },
    onError: (err) => apiErrorToast(err),
  })

  if (labelled && !a.acknowledged)
    return (
      <Button
        writes="POST /api/monitoring/alerts/{}/ack/"
        size="xs"
        variant="outline"
        disabled={ack.isPending}
        onClick={() => ack.mutate(false)}
      >
        {ack.isPending ? "Acknowledging…" : "Acknowledge"}
      </Button>
    )
  return (
    <Button
      writes="POST /api/monitoring/alerts/{}/ack/"
      variant="ghost"
      size="icon"
      className="h-7 w-7 text-muted-foreground hover:text-foreground"
      title={a.acknowledged ? "Clear acknowledgement" : "Acknowledge"}
      disabled={ack.isPending}
      onClick={() => ack.mutate(a.acknowledged)}
    >
      {a.acknowledged ? (
        <BellOff className="h-3.5 w-3.5" />
      ) : (
        <Check className="h-3.5 w-3.5" />
      )}
      <span className="sr-only">{a.acknowledged ? "Unack" : "Ack"}</span>
    </Button>
  )
}

export function buildAlertColumns(
  opts: {
    omit?: AlertColumnId[]
    /** Adds the On call column: how far its mails are. Opens the list. */
    onMails?: (a: MonitoringAlert) => void
  } = {}
): ColumnDef<MonitoringAlert, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  const { onMails } = opts
  if (!onMails) omit.add("oncall")
  const cols: [AlertColumnId | null, ColumnDef<MonitoringAlert, unknown>][] = [
    [
      "severity",
      {
        id: "severity",
        accessorFn: (a) => a.severity,
        header: ({ column }) => <SortHeader column={column} label="Severity" />,
        cell: ({ row }) => <SeverityBadge severity={row.original.severity} />,
      },
    ],
    [
      "ip",
      {
        id: "ip",
        accessorFn: (a) => a.where,
        header: ({ column }) => <SortHeader column={column} label="Where" />,
        cell: ({ row: { original: a } }) =>
          a.target_ip ? (
            <Link
              to="/ips/$id"
              params={{ id: a.target_ip.id }}
              className="link font-mono font-medium"
            >
              {a.where}
            </Link>
          ) : (
            <Link
              to="/watched-endpoints"
              search={{ q: a.where.split(":")[0] } as never}
              className="link font-mono font-medium"
            >
              {a.where}
            </Link>
          ),
      },
    ],
    [
      "check",
      {
        id: "check",
        accessorFn: (a) => a.template?.name ?? a.kind,
        header: "Check",
        cell: ({ row }) => (
          <>
            {row.original.template?.name ?? row.original.kind}{" "}
            <span className="font-mono text-[11px] text-muted-foreground uppercase">
              {row.original.kind}
            </span>
          </>
        ),
      },
    ],
    [
      "state",
      {
        id: "state",
        enableSorting: false,
        header: "State",
        cell: ({ row }) => <AlertStateCell a={row.original} />,
      },
    ],
    [
      "oncall",
      {
        id: "oncall",
        enableSorting: false,
        header: "On call",
        cell: ({ row: { original: a } }) => (
          <AlertProgress alert={a} onOpen={() => onMails?.(a)} />
        ),
      },
    ],
    [
      "opened",
      timeAgoColumn<MonitoringAlert>({
        id: "opened",
        header: "Opened",
        get: (a) => a.opened_at,
        align: "right",
      }),
    ],
    [
      "duration",
      {
        id: "duration",
        enableSorting: false,
        header: () => <div className="text-right">Duration</div>,
        cell: ({ row }) => {
          const a = row.original
          const end = a.resolved_at ? new Date(a.resolved_at) : new Date()
          const ms = end.getTime() - new Date(a.opened_at).getTime()
          return (
            <div className="num text-right text-muted-foreground">
              {humanDuration(ms)}
            </div>
          )
        },
      },
    ],
    // Ack / unack is the only row action alerts have - it rides the shared
    // actions column's `extra` slot instead of a bespoke cell.
    [
      null,
      actionsColumn<MonitoringAlert>({
        extra: (a) => (a.status === "firing" ? <AlertAckButton a={a} /> : null),
      }),
    ],
  ]
  return cols.filter(([id]) => id === null || !omit.has(id)).map(([, c]) => c)
}

/** The open alerts of on-call teams: the columns above, with what the address
 * belongs to, the teams, and who acknowledged. */
export function buildWorkAlertColumns(): ColumnDef<OnCallWorkAlert, unknown>[] {
  const shared = buildAlertColumns({ omit: ["duration"] })
  const of = (id: string) =>
    shared.find((c) => c.id === id) as ColumnDef<OnCallWorkAlert, unknown>
  return [
    // The server pages and orders them.
    { ...of("severity"), header: "Severity" },
    {
      id: "object",
      accessorFn: (a) => a.object?.name ?? "",
      header: "Object",
      enableSorting: false,
      cell: ({ row: { original: a } }) =>
        a.object ? <ProblemObjectLink object={a.object} /> : dash,
    },
    { ...of("ip"), header: "Where" },
    of("check"),
    {
      ...of("state"),
      cell: ({ row }) => <AlertStateCell a={row.original} ack={false} />,
    },
    {
      id: "team",
      accessorFn: (a) => a.teams.map((t) => t.name).join(", "),
      header: "Team",
      enableSorting: false,
      cell: ({ row: { original: a } }) => (
        <span className="flex items-center gap-1">
          {a.teams.map((t) => (
            <ColorBadge key={t.id} name={t.name} color={t.color} />
          ))}
        </span>
      ),
    },
    {
      id: "acknowledged_by",
      accessorFn: (a) => a.acknowledged_by_name ?? "",
      header: "Acknowledged by",
      enableSorting: false,
      cell: ({ row: { original: a } }) =>
        a.acknowledged ? a.acknowledged_by_name || "Yes" : dash,
    },
    {
      id: "opened",
      accessorKey: "opened_at",
      header: "Since",
      enableSorting: false,
      cell: ({ row: { original: a } }) => <Moment iso={a.opened_at} />,
    },
    actionsColumn<OnCallWorkAlert>({
      extra: (a) => <AlertAckButton a={a} labelled />,
    }),
  ]
}
