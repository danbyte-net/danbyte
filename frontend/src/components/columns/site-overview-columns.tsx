import { useState } from "react"
import type { ReactNode } from "react"
import { Link } from "@tanstack/react-router"
import { ListTree } from "lucide-react"
import type { ColumnDef } from "@tanstack/react-table"

import type { RiskLevel, SiteOverview, SiteOverviewRow } from "@/lib/api"
import {
  RISK_LABELS,
  RISK_LEVELS,
  arrivingLink,
  overviewLink,
  reasonLink,
  reasonText,
} from "@/lib/site-overview"
import type { OverviewLink, OverviewMetric } from "@/lib/site-overview"
import { CapacityBar } from "@/components/cells/capacity-bar"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { SortHeader } from "@/components/data-table"
import { SiteAddressPlanDialog } from "@/components/site-address-plan"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// The Sites page's Overview: one row per site, its risk and what it holds
// (docs/features/site-overview.md). "-" is a number the reader may not view;
// a 0 is a real one, muted so the others stand out.

export const RISK_VARIANT = {
  high: "destructive",
  medium: "warning",
  low: "success",
  no_data: "secondary",
} as const satisfies Record<RiskLevel, string>

type Context = Pick<SiteOverview, "installed_rack_statuses">

export function OverviewAnchor({
  to,
  className = "link",
  children,
}: {
  to: OverviewLink
  className?: string
  children: ReactNode
}) {
  return (
    <Link
      to={to.to}
      params={to.params as never}
      search={to.search as never}
      className={className}
    >
      {children}
    </Link>
  )
}

/** The risk pill; pressed, it lists why. */
export function RiskCell({
  row,
  data,
}: {
  row: SiteOverviewRow
  data: Context
}) {
  const { level, reasons } = row.risk
  const pill = <Badge variant={RISK_VARIANT[level]}>{RISK_LABELS[level]}</Badge>
  if (!reasons.length) return pill
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={`Risk ${RISK_LABELS[level]}: reasons`}
          className="rounded-[5px] focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          {pill}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-auto p-2">
        <ul className="space-y-1.5 text-sm">
          {reasons.map((r) => {
            const to = reasonLink(row, r, data)
            const text = reasonText(r)
            return (
              <li
                key={r.code}
                className="flex items-center gap-2 whitespace-nowrap"
              >
                <Badge variant={RISK_VARIANT[r.level]}>
                  {RISK_LABELS[r.level]}
                </Badge>
                {to ? <OverviewAnchor to={to}>{text}</OverviewAnchor> : text}
              </li>
            )
          })}
        </ul>
      </PopoverContent>
    </Popover>
  )
}

const zero = <span className="num text-muted-foreground">0</span>

/** No CVE found, but no device there has a known version to look one up by. */
const cvesUnknown = (r: SiteOverviewRow) =>
  r.cves === 0 && !!r.coverage?.total && !r.coverage.known

export function ArrivingCell({ row }: { row: SiteOverviewRow }) {
  const { devices, parts, late_devices, late_parts } = row.arriving
  if (devices == null && parts == null) return dash
  if (!devices && !parts) return zero
  const kinds = [
    { what: "devices", noun: "device", n: devices ?? 0, late: late_devices },
    { what: "parts", noun: "part", n: parts ?? 0, late: late_parts },
  ] as const
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      {kinds
        .filter((k) => k.n > 0)
        .map((k) => (
          <span key={k.what} className="inline-flex items-center gap-1.5">
            <OverviewAnchor
              to={arrivingLink(row, k.what)}
              className="link tabular-nums"
            >
              {k.n.toLocaleString()} {k.n === 1 ? k.noun : `${k.noun}s`}
            </OverviewAnchor>
            {k.late > 0 && (
              <Badge asChild variant="destructive">
                <OverviewAnchor
                  to={arrivingLink(row, k.what, true)}
                  className=""
                >
                  {k.late.toLocaleString()} late
                </OverviewAnchor>
              </Badge>
            )}
          </span>
        ))}
    </span>
  )
}

/** The site's blocks, how much of them is split, and what for: links to the
 * site's address plan, which the button opens over the page. */
export function AddressSpaceCell({ row }: { row: SiteOverviewRow }) {
  const [plan, setPlan] = useState(false)
  const a = row.address_space
  if (!a) return dash
  if (!a.blocks) return <span className="text-muted-foreground">None</span>
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label={`Address plan of ${row.name}`}
            onClick={() => setPlan(true)}
          >
            <ListTree />
          </Button>
        </TooltipTrigger>
        <TooltipContent>Address plan</TooltipContent>
      </Tooltip>
      <Link
        to="/sites/$id"
        params={{ id: row.id }}
        search={{ tab: "prefixes", view: "plan" } as never}
        className="link font-mono text-[13px]"
      >
        {a.first}
      </Link>
      {a.blocks > 1 && (
        <span className="num text-xs text-muted-foreground">
          +{(a.blocks - 1).toLocaleString()}
        </span>
      )}
      {a.used_pct != null && (
        <span className="num text-xs text-muted-foreground">
          {Math.round(a.used_pct)}% split
        </span>
      )}
      {a.roles.map((r) => (
        <ColorBadge
          key={r.id}
          name={`${r.name} ${r.size}`}
          color={r.color || undefined}
        />
      ))}
      {a.reserved && <Badge variant="outline">Reserved {a.reserved}</Badge>}
      {plan && (
        <SiteAddressPlanDialog site={row} onClose={() => setPlan(false)} />
      )}
    </span>
  )
}

const ADDRESS_STATE_LABELS = {
  none: "No address space",
  unlabelled: "Unlabelled space",
  labelled: "Labelled",
} as const

function addressState(
  r: SiteOverviewRow
): keyof typeof ADDRESS_STATE_LABELS | null {
  const a = r.address_space
  if (!a) return null
  if (!a.blocks) return "none"
  return a.unlabelled ? "unlabelled" : "labelled"
}

const share = (part: number, total: number) =>
  total ? Math.round((part / total) * 100) : undefined

export function buildSiteOverviewColumns(
  data: Context
): ColumnDef<SiteOverviewRow, unknown>[] {
  const number = (
    row: SiteOverviewRow,
    n: number | null,
    metric?: OverviewMetric
  ) => {
    if (n == null) return dash
    if (!n) return zero
    const to = metric ? overviewLink(row, metric, data) : null
    const text = n.toLocaleString()
    return to ? (
      <OverviewAnchor to={to} className="num link">
        {text}
      </OverviewAnchor>
    ) : (
      <span className="num">{text}</span>
    )
  }
  const count = (
    id: "devices" | "racks" | "stock" | "alerts" | "ending" | "tasks",
    label: string,
    metric?: OverviewMetric
  ): ColumnDef<SiteOverviewRow, unknown> => ({
    id,
    accessorFn: (r) => r[id] ?? undefined,
    sortUndefined: "last",
    header: ({ column }) => <SortHeader column={column} label={label} />,
    cell: ({ row }) => number(row.original, row.original[id], metric),
    meta: { label },
  })

  return [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      cell: ({ row }) => (
        <Link
          to="/sites/$id"
          params={{ id: row.original.id }}
          className="link font-medium"
        >
          {row.original.name}
        </Link>
      ),
      meta: {
        label: "Site",
        facet: {
          kind: "enum",
          label: "Site",
          get: (r: SiteOverviewRow) => r.id,
          formatValue: (_v, r) => ({ label: r.name }),
          onlyWhenActive: true,
        },
        facetClickable: false,
      },
    },
    {
      id: "region",
      accessorFn: (r) => r.region?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Region" />,
      cell: ({ row }) => row.original.region?.name ?? dash,
      meta: {
        label: "Region",
        facet: {
          kind: "enum",
          label: "Region",
          get: (r: SiteOverviewRow) => r.region?.id ?? "__none__",
          formatValue: (v, r) => ({
            label: v === "__none__" ? "No region" : (r.region?.name ?? v),
          }),
        },
      },
    },
    {
      id: "risk",
      // Worst sorts highest, as the counts beside it do.
      accessorFn: (r) => RISK_LEVELS.length - RISK_LEVELS.indexOf(r.risk.level),
      header: ({ column }) => <SortHeader column={column} label="Risk" />,
      cell: ({ row }) => <RiskCell row={row.original} data={data} />,
      meta: {
        label: "Risk",
        facet: {
          kind: "enum",
          label: "Risk",
          get: (r: SiteOverviewRow) => r.risk.level,
          formatValue: (v) => ({ label: RISK_LABELS[v as RiskLevel] }),
        },
        facetClickable: false,
        export: { value: (r: SiteOverviewRow) => RISK_LABELS[r.risk.level] },
      },
    },
    {
      id: "cves",
      accessorFn: (r) => (cvesUnknown(r) ? undefined : (r.cves ?? undefined)),
      sortUndefined: "last",
      header: ({ column }) => <SortHeader column={column} label="CVEs" />,
      cell: ({ row }) => {
        const r = row.original
        if (cvesUnknown(r))
          return <span className="text-muted-foreground">No data</span>
        const fix = overviewLink(r, "fix_first", data)
        const text = `${(r.fix_first ?? 0).toLocaleString()} fix first`
        return (
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
            {number(r, r.cves, "cves")}
            {!!r.fix_first && (
              <Badge asChild={!!fix} variant="destructive-solid">
                {fix ? (
                  <OverviewAnchor to={fix} className="">
                    {text}
                  </OverviewAnchor>
                ) : (
                  text
                )}
              </Badge>
            )}
          </span>
        )
      },
      meta: { label: "CVEs" },
    },
    count("devices", "Devices", "devices"),
    count("racks", "Racks", "racks"),
    {
      id: "capacity",
      accessorFn: (r) => r.capacity?.pct ?? undefined,
      sortUndefined: "last",
      header: ({ column }) => <SortHeader column={column} label="Capacity" />,
      cell: ({ row }) => {
        const c = row.original.capacity
        if (c?.pct == null) return dash
        const to = overviewLink(row.original, "capacity", data)
        const text = `${Math.round(c.pct)}%`
        return (
          <span className="inline-flex items-center gap-2 whitespace-nowrap">
            <CapacityBar ratio={c.pct / 100} />
            {to ? (
              <OverviewAnchor to={to} className="num link">
                {text}
              </OverviewAnchor>
            ) : (
              <span className="num">{text}</span>
            )}
          </span>
        )
      },
      meta: { label: "Capacity" },
    },
    {
      id: "arriving",
      accessorFn: ({ arriving: a }) =>
        a.devices == null && a.parts == null
          ? undefined
          : (a.devices ?? 0) + (a.parts ?? 0),
      sortUndefined: "last",
      header: ({ column }) => <SortHeader column={column} label="Arriving" />,
      cell: ({ row }) => <ArrivingCell row={row.original} />,
      meta: { label: "Arriving" },
    },
    {
      id: "address_space",
      accessorFn: (r) => r.address_space?.used_pct ?? undefined,
      sortUndefined: "last",
      header: ({ column }) => (
        <SortHeader column={column} label="Address space" />
      ),
      cell: ({ row }) => <AddressSpaceCell row={row.original} />,
      meta: {
        label: "Address space",
        facet: {
          kind: "enum",
          label: "Address space",
          get: (r: SiteOverviewRow) => addressState(r),
          formatValue: (v) => ({
            label: ADDRESS_STATE_LABELS[v as keyof typeof ADDRESS_STATE_LABELS],
          }),
        },
        facetClickable: false,
        export: {
          value: (r: SiteOverviewRow) => {
            const a = r.address_space
            if (!a?.blocks) return ""
            return [
              a.first,
              a.blocks > 1 ? `+${a.blocks - 1}` : "",
              ...a.roles.map((x) => `${x.name} ${x.size}`),
              a.reserved ? `Reserved ${a.reserved}` : "",
            ]
              .filter(Boolean)
              .join(" ")
          },
        },
      },
    },
    count("stock", "In stock", "stock"),
    count("alerts", "Open alerts", "alerts"),
    count("ending", "Ending soon", "ending"),
    count("tasks", "Open tasks"),
    {
      id: "coverage",
      accessorFn: ({ coverage: c }) =>
        c ? share(c.known, c.total) : undefined,
      sortUndefined: "last",
      header: ({ column }) => (
        <SortHeader column={column} label="Software version known" />
      ),
      cell: ({ row }) => {
        const c = row.original.coverage
        if (!c?.total) return dash
        return (
          <span className="num whitespace-nowrap">
            {share(c.known, c.total)}%{" "}
            <span className="text-muted-foreground">
              {c.known.toLocaleString()}/{c.total.toLocaleString()}
            </span>
          </span>
        )
      },
      meta: { label: "Software version known" },
    },
  ]
}

/** The rail's Prefix role group: the roles a site's address space carries.
 * They show as pills in Address space, so this filters without a column. */
export const SITE_PREFIX_ROLE_FACET: ColumnDef<SiteOverviewRow, unknown> = {
  id: "prefix_role",
  meta: {
    facet: {
      kind: "tags",
      label: "Prefix role",
      get: (r) =>
        (r.address_space?.roles ?? []).map((x) => ({
          slug: x.id,
          name: x.name,
          color: x.color || undefined,
        })),
    },
  },
}
