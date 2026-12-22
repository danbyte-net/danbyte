import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"
import { ExternalLink } from "lucide-react"

import type {
  ServiceNowChange,
  ServiceNowChangeKind,
  ServiceNowLink,
  ServiceNowPreviewRow,
  ServiceNowUnmatchedModel,
} from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { Badge } from "@/components/ui/badge"
import { dash } from "@/components/cells/dash"
import { DeviceCell } from "@/components/cells/device-cell"
import { TimeCell } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"

// The ServiceNow import's tables: the review list, linked records, models
// without a device type, and the setup's preview.

const KIND: Record<
  ServiceNowChangeKind | "skipped",
  {
    label: string
    variant: "success" | "info" | "warning" | "destructive" | "secondary"
  }
> = {
  site: { label: "New site", variant: "success" },
  new: { label: "New device", variant: "success" },
  link: { label: "Matched", variant: "info" },
  update: { label: "Changed", variant: "info" },
  ambiguous: { label: "Unclear match", variant: "warning" },
  missing: { label: "Missing", variant: "destructive" },
  skipped: { label: "Skipped", variant: "secondary" },
}

/** The kind's badge; a hardware asset's row names what it does instead. */
export function ServiceNowKindBadge({
  kind,
  label,
}: {
  kind: ServiceNowChangeKind | "skipped"
  label?: string
}) {
  return (
    <Badge
      variant={KIND[kind].variant}
      className="text-[10px] whitespace-nowrap"
    >
      {label || KIND[kind].label}
    </Badge>
  )
}

/** A record's name, linking to it in ServiceNow. */
export function ServiceNowRecordLink({
  url,
  children,
}: {
  url: string
  children: React.ReactNode
}) {
  // Built by the server from the connection's host; nothing else is followed.
  if (!url.startsWith("https://")) return <span>{children}</span>
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="link inline-flex items-center gap-1"
      onClick={(e) => e.stopPropagation()}
    >
      {children}
      <ExternalLink className="size-3 shrink-0" />
    </a>
  )
}

const muted = (text: string) => (
  <span className="text-xs text-muted-foreground">{text}</span>
)

/** Maker and model; ServiceNow's model names often start with the maker. */
function makerAndModel(maker: string, model: string): string {
  return model.toLowerCase().startsWith(maker.toLowerCase())
    ? model
    : [maker, model].filter(Boolean).join(" ")
}

/** One line saying what a change would do. */
export function changeSummary(c: ServiceNowChange): string {
  if (c.asset && c.kind !== "ambiguous" && c.kind !== "missing")
    return c.asset.summary
  switch (c.kind) {
    case "site":
      return c.info.location ?? ""
    case "new":
      return makerAndModel(c.info.manufacturer ?? "", c.info.model ?? "")
    case "link":
    case "update":
      return c.entries.map((e) => e.label).join(", ") || "No differences"
    case "ambiguous":
      return c.reason
    case "missing":
      return "No longer in ServiceNow"
  }
}

export function buildServiceNowChangeColumns({
  selectable,
  accepting,
}: {
  selectable: boolean
  /** Rows a running accept has yet to come to. */
  accepting?: ReadonlySet<string>
}): ColumnDef<ServiceNowChange, unknown>[] {
  return [
    ...(selectable ? [selectionColumn<ServiceNowChange>()] : []),
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Record" />,
      cell: ({ row }) => (
        <span className="font-medium whitespace-nowrap">
          {row.original.name}
        </span>
      ),
      enableHiding: false,
    },
    {
      id: "kind",
      accessorFn: (c) => assetLabel(c) || KIND[c.kind].label,
      header: ({ column }) => <SortHeader column={column} label="Change" />,
      meta: {
        facet: {
          kind: "enum",
          label: "Change",
          get: (c: ServiceNowChange) => assetLabel(c) || KIND[c.kind].label,
        },
      },
      cell: ({ row }) => (
        <span className="flex items-center gap-1">
          <ServiceNowKindBadge
            kind={row.original.kind}
            label={assetLabel(row.original)}
          />
          {accepting?.has(row.original.id) && (
            <Badge variant="outline" className="text-[10px]">
              Accepting…
            </Badge>
          )}
          {row.original.needs_choice && row.original.kind !== "ambiguous" && (
            <Badge variant="warning" className="text-[10px]">
              {row.original.kind === "new"
                ? "No site"
                : row.original.asset
                  ? "Confirm"
                  : "Choose"}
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
      id: "site",
      accessorFn: (c) => c.site?.name ?? c.waits_for,
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      meta: {
        facet: {
          kind: "enum",
          label: "Site",
          get: (c: ServiceNowChange) =>
            c.site?.name || c.waits_for || "No site",
        },
      },
      cell: ({ row }) =>
        row.original.site?.name || row.original.waits_for || dash,
    },
    {
      id: "what",
      accessorFn: (c) => c.error || changeSummary(c),
      header: "What",
      meta: {
        facet: {
          kind: "enum",
          label: "State",
          get: (c: ServiceNowChange) =>
            c.error ? "Failed" : c.needs_choice ? "Needs a choice" : "Ready",
        },
      },
      enableSorting: false,
      cell: ({ row }) =>
        row.original.error ? (
          <span className="text-xs text-destructive">{row.original.error}</span>
        ) : (
          muted(changeSummary(row.original))
        ),
    },
  ]
}

export function buildServiceNowLinkColumns(opts: {
  actions?: ActionsColumnOpts<ServiceNowLink>
}): ColumnDef<ServiceNowLink, unknown>[] {
  const cols: ColumnDef<ServiceNowLink, unknown>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Record" />,
      cell: ({ row }) => (
        <span className="flex items-center gap-2 font-medium">
          <ServiceNowRecordLink url={row.original.url}>
            {row.original.name || row.original.sys_id}
          </ServiceNowRecordLink>
          {row.original.missing_since && <ServiceNowKindBadge kind="missing" />}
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
    {
      id: "matched_by",
      accessorKey: "matched_by_display",
      header: ({ column }) => <SortHeader column={column} label="Matched by" />,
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
      header: ({ column }) => <SortHeader column={column} label="Last read" />,
      cell: ({ row }) =>
        row.original.last_seen_at ? (
          <TimeCell iso={row.original.last_seen_at} />
        ) : (
          dash
        ),
    },
  ]
  if (opts.actions) cols.push(actionsColumn<ServiceNowLink>(opts.actions))
  return cols
}

export function buildServiceNowModelColumns(): ColumnDef<
  ServiceNowUnmatchedModel,
  unknown
>[] {
  return [
    {
      id: "manufacturer",
      accessorKey: "manufacturer",
      header: ({ column }) => (
        <SortHeader column={column} label="Manufacturer" />
      ),
      cell: ({ row }) => row.original.manufacturer || dash,
    },
    {
      id: "model",
      accessorKey: "model",
      header: ({ column }) => <SortHeader column={column} label="Model" />,
      cell: ({ row }) => (
        <span className="font-medium">{row.original.model}</span>
      ),
    },
    {
      id: "count",
      accessorKey: "count",
      header: ({ column }) => <SortHeader column={column} label="Records" />,
      cell: ({ row }) => <span className="num">{row.original.count}</span>,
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

export function buildServiceNowPreviewColumns(): ColumnDef<
  ServiceNowPreviewRow,
  unknown
>[] {
  return [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Record" />,
      cell: ({ row }) => (
        <span className="font-medium whitespace-nowrap">
          {row.original.name || dash}
        </span>
      ),
    },
    {
      id: "kind",
      accessorFn: (r) => assetLabel(r) || KIND[r.kind].label,
      header: ({ column }) => <SortHeader column={column} label="Result" />,
      cell: ({ row }) => (
        <ServiceNowKindBadge
          kind={row.original.kind}
          label={assetLabel(row.original)}
        />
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
      accessorFn: previewDetail,
      header: "Detail",
      enableSorting: false,
      cell: ({ row }) => {
        const text = previewDetail(row.original)
        return text ? muted(text) : dash
      },
    },
  ]
}

/** What a hardware asset's row does, where the kind alone would not say. */
function assetLabel(r: {
  kind: ServiceNowChangeKind | "skipped"
  asset: { label: string } | null
}): string {
  return r.asset && r.kind !== "ambiguous" && r.kind !== "missing"
    ? r.asset.label
    : ""
}

function previewDetail(r: ServiceNowPreviewRow): string {
  return [
    r.reason,
    r.asset?.summary ?? "",
    r.device && r.device.name !== r.name ? r.device.name : "",
    r.fields.join(", "),
    ...r.custom.map((c) => `${c.label}: ${c.value}`),
    ...r.notes,
  ]
    .filter(Boolean)
    .join(" · ")
}
