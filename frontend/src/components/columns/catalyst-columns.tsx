import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type {
  CatalystChange,
  CatalystChangeKind,
  CatalystCheck,
  CatalystConnection,
  CatalystLink,
  CatalystPlace,
  CatalystPreviewRow,
  CatalystRun,
  CatalystRunState,
  CatalystUnmatchedModel,
} from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { Badge } from "@/components/ui/badge"
import { Checkbox } from "@/components/ui/checkbox"
import { Combobox } from "@/components/ui/combobox"
import type { ComboboxOption } from "@/components/ui/combobox"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { DeviceCell } from "@/components/cells/device-cell"
import { TimeCell } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"
import { NamedIcon } from "@/components/dynamic-icon"
import { SyncStatusBadge } from "@/components/integrations/sync-status-badge"

// The Catalyst Center tables: connections (/catalyst), and what is on one
// (/catalyst/$id): access, review, linked devices, runs, models, and the
// import setup's sites and preview.

type Variant = "success" | "info" | "warning" | "destructive" | "secondary"

export const CATALYST_MODE = {
  review: "Review",
  auto: "Automatic",
  manual: "Manual",
} as const

const muted = (text: string) => (
  <span className="text-xs text-muted-foreground">{text}</span>
)

const count = (n: number | undefined) =>
  n ? <span className="num">{n.toLocaleString()}</span> : dash

/** A badge, with its reason in the tooltip when there is one. */
function ReasonBadge({
  variant,
  label,
  reason,
}: {
  variant: Variant
  label: string
  reason?: string
}) {
  const badge = (
    <Badge variant={variant} className="text-[10px] whitespace-nowrap">
      {label}
    </Badge>
  )
  if (!reason) return badge
  return (
    <Tooltip>
      <TooltipTrigger asChild>{badge}</TooltipTrigger>
      <TooltipContent variant="panel" className="max-w-96">
        <span className="whitespace-pre-wrap">{reason}</span>
      </TooltipContent>
    </Tooltip>
  )
}

// ─── Connections ─────────────────────────────────────────────────────────────

export function CatalystTestBadge({
  conn,
}: {
  conn: Pick<
    CatalystConnection,
    "last_test_status" | "last_test_error" | "last_test_checks"
  >
}) {
  switch (conn.last_test_status) {
    case "ok":
      return <ReasonBadge variant="success" label="OK" />
    case "partial": {
      const closed = conn.last_test_checks
        .filter((c) => c.status !== "readable" && c.key !== "version")
        .map((c) => c.label.toLowerCase())
      return (
        <ReasonBadge
          variant="warning"
          label="Partial access"
          reason={`Not readable: ${closed.join(", ")}.`}
        />
      )
    }
    case "failed":
      return (
        <ReasonBadge
          variant="destructive"
          label="Failed"
          reason={conn.last_test_error}
        />
      )
    default:
      return <ReasonBadge variant="secondary" label="Not tested" />
  }
}

export function buildCatalystConnectionColumns<
  T extends CatalystConnection = CatalystConnection,
>(opts: { actions?: ActionsColumnOpts<T> } = {}): ColumnDef<T, unknown>[] {
  const cols: ColumnDef<T, unknown>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="flex items-center gap-2 font-medium">
          <Link
            to="/catalyst/$id"
            params={{ id: row.original.id }}
            className="link"
          >
            {row.original.name}
          </Link>
          {!row.original.enabled && (
            <Badge variant="secondary" className="text-[10px]">
              Disabled
            </Badge>
          )}
        </span>
      ),
    },
    {
      id: "address",
      accessorKey: "address",
      header: ({ column }) => <SortHeader column={column} label="Address" />,
      cell: ({ row }) => (
        <span className="font-mono text-[11px] text-muted-foreground">
          {row.original.address}
        </span>
      ),
    },
    {
      id: "version",
      accessorKey: "version",
      header: ({ column }) => <SortHeader column={column} label="Version" />,
      cell: ({ row }) =>
        row.original.version ? (
          <span className="font-mono text-[11px]">{row.original.version}</span>
        ) : (
          dash
        ),
    },
    {
      id: "last_test",
      accessorKey: "last_test_status",
      header: "Last test",
      cell: ({ row }) => (
        <span className="flex items-center gap-2">
          <CatalystTestBadge conn={row.original} />
          {row.original.last_test_at && (
            <TimeCell iso={row.original.last_test_at} />
          )}
        </span>
      ),
    },
    {
      id: "setup",
      accessorFn: (c) =>
        c.setup_at ? CATALYST_MODE[c.sync_mode] : "Not set up",
      header: "Import",
      cell: ({ row }) => (
        <Badge
          variant={row.original.setup_at ? "outline" : "secondary"}
          className="text-[10px]"
        >
          {row.original.setup_at
            ? CATALYST_MODE[row.original.sync_mode]
            : "Not set up"}
        </Badge>
      ),
    },
    {
      id: "last_sync",
      accessorFn: (c) => c.last_sync_at ?? "",
      header: ({ column }) => <SortHeader column={column} label="Last sync" />,
      cell: ({ row }) =>
        row.original.setup_at ? <CatalystLastSync conn={row.original} /> : dash,
    },
    {
      id: "open_review",
      accessorFn: (c) => c.open_review ?? 0,
      header: ({ column }) => <SortHeader column={column} label="Review" />,
      cell: ({ row }) => {
        const n = row.original.open_review
        if (!n) return dash
        return (
          <Link
            to="/catalyst/$id"
            params={{ id: row.original.id }}
            search={{ tab: "review" }}
          >
            <Badge variant="warning" className="num text-[10px]">
              {n.toLocaleString()}
            </Badge>
          </Link>
        )
      },
    },
  ]
  if (opts.actions) cols.push(actionsColumn<T>(opts.actions))
  return cols
}

/** How the last run ended, or that one is waiting to go on. */
export function CatalystLastSync({ conn }: { conn: CatalystConnection }) {
  return (
    <span className="flex items-center gap-2 whitespace-nowrap">
      {conn.unfinished && !conn.queued_at ? (
        <>
          <ReasonBadge
            variant="warning"
            label="Paused"
            reason={conn.last_sync_error}
          />
          {conn.retry_at && muted("goes on by itself")}
        </>
      ) : (
        <SyncStatusBadge
          status={conn.last_sync_status}
          error={conn.last_sync_error}
          skipped={conn.last_sync_skipped}
        />
      )}
      {conn.last_sync_at && <TimeCell iso={conn.last_sync_at} />}
    </span>
  )
}

const CHECK: Record<
  CatalystCheck["status"],
  { label: string; variant: Variant }
> = {
  readable: { label: "Readable", variant: "success" },
  not_allowed: { label: "Not allowed", variant: "destructive" },
  not_found: { label: "Not found", variant: "secondary" },
  failed: { label: "Failed", variant: "destructive" },
}

export function buildCatalystCheckColumns(): ColumnDef<
  CatalystCheck,
  unknown
>[] {
  return [
    {
      id: "label",
      accessorKey: "label",
      header: "Data",
      cell: ({ row }) => (
        <span className="font-medium whitespace-nowrap">
          {row.original.label}
        </span>
      ),
    },
    {
      id: "status",
      accessorKey: "status",
      header: "Access",
      cell: ({ row }) => <ReasonBadge {...CHECK[row.original.status]} />,
    },
    {
      id: "rows",
      accessorKey: "rows",
      header: "Count",
      cell: ({ row }) => count(row.original.rows ?? undefined),
    },
    {
      id: "detail",
      accessorKey: "detail",
      header: "Answer",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.detail ? (
          <span
            className={
              row.original.status === "readable"
                ? "text-xs text-muted-foreground"
                : "text-xs whitespace-normal"
            }
          >
            {row.original.detail}
          </span>
        ) : (
          dash
        ),
    },
  ]
}

// ─── Review ──────────────────────────────────────────────────────────────────

const KIND: Record<
  CatalystChangeKind | "skipped",
  { label: string; variant: Variant }
> = {
  site: { label: "New site", variant: "success" },
  new: { label: "New device", variant: "success" },
  link: { label: "Matched", variant: "info" },
  update: { label: "Changed", variant: "info" },
  ambiguous: { label: "Unclear match", variant: "warning" },
  missing: { label: "Missing", variant: "destructive" },
  skipped: { label: "Skipped", variant: "secondary" },
}

export function CatalystKindBadge({
  kind,
}: {
  kind: CatalystChangeKind | "skipped"
}) {
  return <ReasonBadge {...KIND[kind]} />
}

/** One line saying what a change would do. */
export function catalystSummary(c: CatalystChange): string {
  switch (c.kind) {
    case "site":
      return c.info.location ?? ""
    case "new":
      return [
        c.info.model,
        c.stack && `member ${c.stack.member} of ${c.stack.size}`,
        c.interface_count && `${c.interface_count} interfaces`,
      ]
        .filter(Boolean)
        .join(" · ")
    case "link":
    case "update":
      return (
        c.entries
          .map((e) =>
            e.field === "interfaces" || e.field === "modules"
              ? `${e.label}: ${e.catalyst.label}`
              : e.label
          )
          .join(", ") || "No differences"
      )
    case "ambiguous":
      return c.reason
    case "missing":
      return "No longer in Catalyst Center"
  }
}

export function buildCatalystChangeColumns({
  selectable,
  accepting,
}: {
  selectable: boolean
  /** Rows a running accept has yet to come to. */
  accepting?: ReadonlySet<string>
}): ColumnDef<CatalystChange, unknown>[] {
  const state = (c: CatalystChange) =>
    c.error
      ? "Failed"
      : c.needs_choice || c.kind === "missing"
        ? "Needs a choice"
        : "Ready"
  return [
    ...(selectable ? [selectionColumn<CatalystChange>()] : []),
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="font-medium whitespace-nowrap">
          {row.original.name}
        </span>
      ),
      enableHiding: false,
    },
    {
      id: "kind",
      accessorFn: (c) => KIND[c.kind].label,
      header: ({ column }) => <SortHeader column={column} label="Change" />,
      meta: {
        facet: {
          kind: "enum",
          label: "Change",
          get: (c: CatalystChange) => KIND[c.kind].label,
        },
      },
      cell: ({ row }) => (
        <span className="flex items-center gap-1">
          <CatalystKindBadge kind={row.original.kind} />
          {accepting?.has(row.original.id) && (
            <Badge variant="outline" className="text-[10px]">
              Accepting…
            </Badge>
          )}
          {row.original.needs_choice && row.original.kind !== "ambiguous" && (
            <Badge variant="warning" className="text-[10px]">
              {row.original.kind === "new" ? "No site" : "Choose"}
            </Badge>
          )}
          {row.original.error && (
            <Badge variant="destructive" className="text-[10px]">
              Failed
            </Badge>
          )}
        </span>
      ),
    },
    {
      id: "site",
      accessorFn: (c) => c.site?.name ?? c.waits_for,
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      meta: {
        facet: {
          kind: "enum",
          label: "Site",
          get: (c: CatalystChange) => c.site?.name || c.waits_for || "No site",
        },
      },
      cell: ({ row }) =>
        row.original.site?.name || row.original.waits_for || dash,
    },
    {
      id: "group",
      accessorFn: (c) => c.info.kind ?? "",
      header: ({ column }) => <SortHeader column={column} label="Kind" />,
      meta: {
        facet: {
          kind: "enum",
          label: "Kind",
          get: (c: CatalystChange) => c.info.kind || "-",
        },
      },
      cell: ({ row }) => row.original.info.kind || dash,
    },
    {
      id: "device",
      accessorFn: (c) => c.device?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Device" />,
      cell: ({ row }) =>
        row.original.device ? (
          <DeviceCell device={row.original.device} />
        ) : (
          dash
        ),
    },
    {
      id: "what",
      accessorFn: (c) => c.error || catalystSummary(c),
      header: "What",
      meta: { facet: { kind: "enum", label: "State", get: state } },
      enableSorting: false,
      cell: ({ row }) =>
        row.original.error ? (
          <span className="text-xs text-destructive">{row.original.error}</span>
        ) : (
          muted(catalystSummary(row.original))
        ),
    },
  ]
}

// ─── Linked devices, models, runs ────────────────────────────────────────────

const REACHABLE = {
  yes: { label: "Reachable", variant: "success" },
  no: { label: "Unreachable", variant: "destructive" },
  "": { label: "Not reported", variant: "secondary" },
} as const

/** A column of an object of the device, with its filter. */
function linkObject(
  key: "site" | "device_type" | "stack",
  label: string,
  none: string
): ColumnDef<CatalystLink, unknown> {
  return {
    id: key,
    accessorFn: (l) => l[key]?.name ?? "",
    header: ({ column }) => <SortHeader column={column} label={label} />,
    meta: {
      facet: {
        kind: "enum",
        label,
        get: (l: CatalystLink) => l[key]?.id ?? "__none__",
        formatValue: (_v: string, sample: CatalystLink) => ({
          label: sample[key]?.name ?? none,
        }),
      },
    },
    cell: ({ row }) => row.original[key]?.name || dash,
  }
}

export function buildCatalystLinkColumns(opts: {
  actions?: ActionsColumnOpts<CatalystLink>
}): ColumnDef<CatalystLink, unknown>[] {
  const state = (l: CatalystLink) => (l.missing_since ? "Missing" : "Present")
  const cols: ColumnDef<CatalystLink, unknown>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => (
        <SortHeader column={column} label="In Catalyst Center" />
      ),
      meta: { facet: { kind: "enum", label: "State", get: state } },
      cell: ({ row }) => (
        <span className="flex items-center gap-2 font-medium whitespace-nowrap">
          {row.original.name || dash}
          {row.original.missing_since && <CatalystKindBadge kind="missing" />}
        </span>
      ),
    },
    {
      id: "device",
      accessorFn: (l) => l.device?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Device" />,
      cell: ({ row }) =>
        row.original.device ? (
          <DeviceCell device={row.original.device} />
        ) : (
          dash
        ),
    },
    linkObject("site", "Site", "No site"),
    linkObject("device_type", "Type", "No type"),
    {
      id: "role",
      accessorFn: (l) => l.role?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Role" />,
      meta: {
        facet: {
          kind: "enum",
          label: "Role",
          get: (l: CatalystLink) => l.role?.id ?? "__none__",
          formatValue: (_v: string, sample: CatalystLink) => ({
            label: sample.role?.name ?? "No role",
            color: sample.role?.color,
          }),
        },
      },
      cell: ({ row }) =>
        row.original.role ? (
          <ColorBadge
            name={row.original.role.name}
            color={row.original.role.color || undefined}
            icon={<NamedIcon name={row.original.role.icon} />}
          />
        ) : (
          dash
        ),
    },
    {
      id: "reachable",
      accessorFn: (l) => REACHABLE[l.reachable].label,
      header: ({ column }) => (
        <SortHeader column={column} label="Reachability" />
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "Reachability",
          get: (l: CatalystLink) => REACHABLE[l.reachable].label,
        },
      },
      cell: ({ row }) =>
        row.original.reachable ? (
          <ReasonBadge {...REACHABLE[row.original.reachable]} />
        ) : (
          dash
        ),
    },
    linkObject("stack", "Stack", "Not in a stack"),
    {
      id: "matched_by",
      accessorKey: "matched_by_display",
      header: ({ column }) => <SortHeader column={column} label="Matched by" />,
      meta: {
        facet: {
          kind: "enum",
          label: "Matched by",
          get: (l: CatalystLink) => l.matched_by_display || "Not known",
        },
      },
      cell: ({ row }) =>
        row.original.matched_by_display ? (
          <Badge variant="outline" className="text-[10px]">
            {row.original.matched_by_display}
          </Badge>
        ) : (
          dash
        ),
    },
    {
      id: "last_seen_at",
      accessorKey: "last_seen_at",
      header: ({ column }) => <SortHeader column={column} label="Last seen" />,
      cell: ({ row }) =>
        row.original.last_seen_at ? (
          <TimeCell iso={row.original.last_seen_at} />
        ) : (
          dash
        ),
    },
  ]
  if (opts.actions) cols.push(actionsColumn<CatalystLink>(opts.actions))
  return cols
}

export function buildCatalystModelColumns(): ColumnDef<
  CatalystUnmatchedModel,
  unknown
>[] {
  return [
    {
      id: "model",
      accessorKey: "model",
      header: ({ column }) => <SortHeader column={column} label="Model" />,
      cell: ({ row }) => (
        <span className="font-medium">{row.original.model}</span>
      ),
    },
    {
      id: "kind",
      accessorFn: (m) => (m.kind === "module" ? "Module" : "Device"),
      header: ({ column }) => <SortHeader column={column} label="Kind" />,
      cell: ({ row }) =>
        muted(row.original.kind === "module" ? "Module" : "Device"),
    },
    {
      id: "count",
      accessorKey: "count",
      header: ({ column }) => <SortHeader column={column} label="Devices" />,
      cell: ({ row }) => count(row.original.count),
    },
    {
      id: "library",
      header: "",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => (
        <Link
          to="/settings/device-library/browse"
          search={{ find: row.original.model }}
          className="link text-xs whitespace-nowrap"
        >
          Find in the library
        </Link>
      ),
    },
  ]
}

const RUN: Record<CatalystRunState, { label: string; variant: Variant }> = {
  running: { label: "Running", variant: "info" },
  ok: { label: "OK", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  stopped: { label: "Stopped", variant: "secondary" },
  paused: { label: "Paused", variant: "warning" },
}

const NOT_READ: Record<string, string> = {
  assigned: "devices per site",
  stacks: "stack members",
  interfaces: "interfaces",
  modules: "modules",
}

export const notReadText = (steps: string[]) =>
  `Not read: ${steps.map((s) => NOT_READ[s] ?? s).join(", ")}`

export function buildCatalystRunColumns(): ColumnDef<CatalystRun, unknown>[] {
  const number = (
    key: "new" | "update" | "link" | "waiting" | "devices" | "interfaces",
    label: string
  ): ColumnDef<CatalystRun, unknown> => ({
    id: key,
    accessorFn: (r) => r.counts[key] ?? 0,
    header: ({ column }) => <SortHeader column={column} label={label} />,
    cell: ({ row }) => count(row.original.counts[key]),
  })
  return [
    {
      id: "started_at",
      accessorKey: "started_at",
      header: ({ column }) => <SortHeader column={column} label="Started" />,
      cell: ({ row }) => <TimeCell iso={row.original.started_at} />,
    },
    {
      id: "state",
      accessorFn: (r) => RUN[r.state].label,
      header: ({ column }) => <SortHeader column={column} label="State" />,
      cell: ({ row }) => (
        <ReasonBadge
          {...RUN[row.original.state]}
          reason={row.original.error || undefined}
        />
      ),
    },
    number("devices", "Devices"),
    number("interfaces", "Interfaces"),
    number("new", "New"),
    number("link", "Matched"),
    number("update", "Changed"),
    number("waiting", "In review"),
    {
      id: "problems",
      accessorFn: (r) => r.problem_count,
      header: ({ column }) => (
        <SortHeader column={column} label="Skipped or unclear" />
      ),
      cell: ({ row }) => {
        const r = row.original
        const closed = Object.keys(r.counts.not_read ?? {})
        const n = (r.counts.skipped ?? 0) + (r.counts.ambiguous ?? 0)
        const quiet = (r.counts.not_chosen ?? 0) + (r.counts.left_out ?? 0)
        const shown = Math.max(n - quiet, r.problem_count)
        if (!shown && closed.length === 0) return dash
        const lines = r.problems
          .slice(0, 15)
          .map((p) => `${p.name}: ${p.reason}`)
        if (shown > lines.length && lines.length)
          lines.push(`… ${shown - lines.length} more`)
        return (
          <span className="flex items-center gap-1.5">
            {shown > 0 && (
              <ReasonBadge
                variant="warning"
                label={shown.toLocaleString()}
                reason={lines.join("\n") || undefined}
              />
            )}
            {closed.length > 0 && (
              <Badge variant="warning" className="text-[10px]">
                {notReadText(closed)}
              </Badge>
            )}
          </span>
        )
      },
    },
  ]
}

// ─── Setup ───────────────────────────────────────────────────────────────────

/** What an area or building becomes: a site that exists, or a new one. */
export interface CatalystSpot {
  name: string
  site: string | null
  create: boolean
}
export type CatalystSpots = Partial<Record<string, CatalystSpot>>

export function buildCatalystPlaceColumns(opts: {
  spots: CatalystSpots
  sites: ComboboxOption[]
  /** The mapped place above one that is not mapped itself. */
  via: (p: CatalystPlace) => string
  /** Whether a place below it is mapped. */
  split: (p: CatalystPlace) => boolean
  counted: boolean
  onSet: (p: CatalystPlace, spot: Omit<CatalystSpot, "name"> | null) => void
}): ColumnDef<CatalystPlace, unknown>[] {
  const { spots, sites, via, split, counted, onSet } = opts
  const cols: ColumnDef<CatalystPlace, unknown>[] = [
    {
      id: "path",
      accessorKey: "path",
      header: ({ column }) => <SortHeader column={column} label="Place" />,
      cell: ({ row }) => (
        <span className="whitespace-nowrap">
          <span className="text-muted-foreground">
            {row.original.path.slice(0, -row.original.name.length)}
          </span>
          <span className="font-medium">{row.original.name}</span>
        </span>
      ),
    },
    {
      id: "type",
      accessorKey: "type",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) =>
        row.original.type ? (
          <span className="text-xs text-muted-foreground capitalize">
            {row.original.type}
          </span>
        ) : (
          dash
        ),
    },
  ]
  if (counted)
    cols.push({
      id: "devices",
      accessorKey: "devices",
      header: ({ column }) => <SortHeader column={column} label="Devices" />,
      cell: ({ row }) => count(row.original.devices),
    })
  cols.push(
    {
      id: "site",
      accessorFn: (p) => spots[p.id]?.site ?? "",
      header: "Site",
      enableSorting: false,
      cell: ({ row }) => {
        const spot = spots[row.original.id]
        const above = spot ? "" : via(row.original)
        return (
          <div className="w-56">
            <Combobox
              aria-label={`Site of ${row.original.name}`}
              value={spot?.site ?? null}
              onChange={(v) =>
                onSet(row.original, v ? { site: v, create: false } : null)
              }
              options={sites}
              noneLabel="Not a site"
              placeholder={
                spot?.create
                  ? "New site"
                  : above
                    ? `In ${above}`
                    : split(row.original)
                      ? "Per building"
                      : "Left out"
              }
            />
          </div>
        )
      },
    },
    {
      id: "create",
      header: "Create site",
      enableSorting: false,
      cell: ({ row }) => (
        <Checkbox
          aria-label={`Create site ${row.original.name}`}
          checked={spots[row.original.id]?.create ?? false}
          onCheckedChange={(v) =>
            onSet(
              row.original,
              v === true ? { site: null, create: true } : null
            )
          }
        />
      ),
    }
  )
  return cols
}

export function buildCatalystPreviewColumns(): ColumnDef<
  CatalystPreviewRow,
  unknown
>[] {
  const detail = (r: CatalystPreviewRow) =>
    [
      r.reason,
      r.stack,
      r.device && r.device.name !== r.name ? r.device.name : "",
      r.fields.join(", "),
      ...r.notes.filter((n) => !n.startsWith("No device type")),
    ]
      .filter(Boolean)
      .join(" · ")
  return [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="font-medium whitespace-nowrap">
          {row.original.name || dash}
        </span>
      ),
    },
    {
      id: "kind",
      accessorFn: (r) => KIND[r.kind].label,
      header: ({ column }) => <SortHeader column={column} label="Result" />,
      cell: ({ row }) => <CatalystKindBadge kind={row.original.kind} />,
    },
    {
      id: "serial",
      accessorKey: "serial",
      header: ({ column }) => <SortHeader column={column} label="Serial" />,
      cell: ({ row }) =>
        row.original.serial ? (
          <span className="font-mono text-[11px]">{row.original.serial}</span>
        ) : (
          dash
        ),
    },
    {
      id: "site",
      accessorKey: "site",
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      cell: ({ row }) => row.original.site || dash,
    },
    {
      id: "type",
      accessorFn: (r) => r.device_type || r.model,
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) =>
        row.original.device_type ||
        (row.original.model ? (
          <span className="flex items-center gap-2">
            {muted(row.original.model)}
            <Badge variant="warning" className="text-[10px]">
              No type
            </Badge>
          </span>
        ) : (
          dash
        )),
    },
    {
      id: "detail",
      accessorFn: detail,
      header: "Detail",
      enableSorting: false,
      cell: ({ row }) => {
        const text = detail(row.original)
        return text ? muted(text) : dash
      },
    },
  ]
}
