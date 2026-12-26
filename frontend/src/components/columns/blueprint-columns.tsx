import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { Blueprint, BlueprintDeployment } from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"
import { dash } from "@/components/cells/dash"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { numidColumn } from "@/components/cells/numid"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { LocalityBadge } from "@/components/locality-badge"
import { DeploymentStateBadge } from "@/components/blueprints/deployment-state"
import { PersonLink } from "@/components/user-avatar"

// The one source of truth for "a table of blueprints" and "a table of blueprint
// deployments" (docs/features/blueprints.md).

export type BlueprintColumnId =
  | "numid"
  | "name"
  | "locality"
  | "contents"
  | "version"
  | "deployments"
  | "description"
  | "updated"

export interface BlueprintColumnOpts {
  omit?: BlueprintColumnId[]
  /** Leading "#" numid column - gate on `useMe().humanIds`. */
  humanIds?: boolean
  /** Leading checkbox column for bulk selection. */
  selection?: boolean
  actions?: ActionsColumnOpts<Blueprint>
}

export function buildBlueprintColumns(
  opts: BlueprintColumnOpts = {}
): ColumnDef<Blueprint, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  if (!opts.humanIds) omit.add("numid")
  const all: Record<BlueprintColumnId, ColumnDef<Blueprint, unknown>> = {
    numid: numidColumn<Blueprint>({ get: (r) => r.numid }),
    name: {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <Link
          to="/blueprints/$id"
          params={{ id: row.original.id }}
          className="link font-medium whitespace-nowrap"
        >
          {row.original.name}
        </Link>
      ),
    },
    locality: {
      id: "locality",
      accessorFn: (r) => r.owning_site?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Scope" />,
      cell: ({ row }) => (
        <LocalityBadge owningSite={row.original.owning_site} />
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "Scope",
          get: (r: Blueprint) => r.owning_site?.id ?? "__global__",
          formatValue: (_v: unknown, r: Blueprint) => ({
            label: r.owning_site ? `Local - ${r.owning_site.name}` : "Global",
          }),
          hideWhenSingle: true,
        },
      },
    },
    contents: {
      id: "contents",
      accessorKey: "summary_text",
      header: "Makes",
      cell: ({ row }) =>
        row.original.summary_text ? (
          <span className="whitespace-nowrap text-muted-foreground">
            {row.original.summary_text}
          </span>
        ) : (
          dash
        ),
    },
    version: {
      id: "version",
      accessorKey: "version",
      header: ({ column }) => <SortHeader column={column} label="Version" />,
      cell: ({ row }) => <span className="num">v{row.original.version}</span>,
    },
    deployments: {
      id: "deployments",
      accessorKey: "deployment_count",
      header: ({ column }) => (
        <SortHeader column={column} label="Deployments" />
      ),
      cell: ({ row }) => (
        <span className="num">{row.original.deployment_count}</span>
      ),
    },
    description: {
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) =>
        row.original.description ? (
          <span className="line-clamp-1 text-muted-foreground">
            {row.original.description}
          </span>
        ) : (
          dash
        ),
    },
    updated: timeAgoColumn<Blueprint>({ get: (r) => r.updated_at }),
  }
  const order: BlueprintColumnId[] = [
    "numid",
    "name",
    "locality",
    "contents",
    "version",
    "deployments",
    "description",
    "updated",
  ]
  const cols: ColumnDef<Blueprint, unknown>[] = []
  if (opts.selection) cols.push(selectionColumn<Blueprint>())
  cols.push(...order.filter((id) => !omit.has(id)).map((id) => all[id]))
  if (opts.actions) cols.push(actionsColumn<Blueprint>(opts.actions))
  return cols
}

export type BlueprintDeploymentColumnId =
  | "numid"
  | "blueprint"
  | "version"
  | "site"
  | "state"
  | "contents"
  | "by"
  | "created"

export interface BlueprintDeploymentColumnOpts {
  omit?: BlueprintDeploymentColumnId[]
  humanIds?: boolean
  /** An Upgrade link beside "vN available" on applied deployments. */
  onUpgrade?: (d: BlueprintDeployment) => void
}

/** Whether a newer version of its blueprint is there to upgrade to. */
function behind(d: BlueprintDeployment): boolean {
  return !!d.blueprint && d.blueprint.version > d.blueprint_version
}

function Available({
  d,
  onUpgrade,
}: {
  d: BlueprintDeployment
  onUpgrade?: (d: BlueprintDeployment) => void
}) {
  if (!behind(d)) return null
  return (
    <>
      <Badge variant="warning" className="ml-2">
        v{d.blueprint!.version} available
      </Badge>
      {onUpgrade && d.state === "applied" && (
        <Button
          variant="link"
          size="xs"
          className="ml-1 h-auto p-0"
          onClick={() => onUpgrade(d)}
        >
          Upgrade
        </Button>
      )}
    </>
  )
}

export function buildBlueprintDeploymentColumns(
  opts: BlueprintDeploymentColumnOpts = {}
): ColumnDef<BlueprintDeployment, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  if (!opts.humanIds) omit.add("numid")
  // The blueprint column names the version; Version stands in for it only
  // where that column is left out (a blueprint's own Deployments tab).
  if (!omit.has("blueprint")) omit.add("version")
  const all: Record<
    BlueprintDeploymentColumnId,
    ColumnDef<BlueprintDeployment, unknown>
  > = {
    numid: numidColumn<BlueprintDeployment>({
      get: (r) => r.numid,
    }),
    blueprint: {
      id: "blueprint",
      accessorFn: (r) => r.blueprint_name,
      header: ({ column }) => <SortHeader column={column} label="Blueprint" />,
      cell: ({ row }) => (
        <span className="whitespace-nowrap">
          <Link
            to="/blueprint-deployments/$id"
            params={{ id: row.original.id }}
            className="link font-medium"
          >
            {row.original.blueprint_name}{" "}
            <span className="text-muted-foreground">
              v{row.original.blueprint_version}
            </span>
          </Link>
          <Available d={row.original} onUpgrade={opts.onUpgrade} />
        </span>
      ),
    },
    version: {
      id: "version",
      accessorFn: (r) => r.blueprint_version,
      header: ({ column }) => <SortHeader column={column} label="Version" />,
      cell: ({ row }) => (
        <span className="whitespace-nowrap">
          <Link
            to="/blueprint-deployments/$id"
            params={{ id: row.original.id }}
            className="link"
          >
            v{row.original.blueprint_version}
          </Link>
          <Available d={row.original} onUpgrade={opts.onUpgrade} />
        </span>
      ),
    },
    site: {
      id: "site",
      accessorFn: (r) => r.site.name,
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      cell: ({ row }) => (
        <Link
          to="/sites/$id"
          params={{ id: row.original.site.id }}
          className="link whitespace-nowrap"
        >
          {row.original.site.name}
          {row.original.location && (
            <span className="text-muted-foreground">
              {" "}
              · {row.original.location.name}
            </span>
          )}
        </Link>
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "Site",
          get: (r: BlueprintDeployment) => r.site.id,
          formatValue: (_v: unknown, r: BlueprintDeployment) => ({
            label: r.site.name,
          }),
          hideWhenSingle: true,
        },
      },
    },
    state: {
      id: "state",
      accessorKey: "state",
      header: ({ column }) => <SortHeader column={column} label="State" />,
      cell: ({ row }) => <DeploymentStateBadge state={row.original.state} />,
      meta: {
        facet: {
          kind: "enum",
          label: "State",
          get: (r: BlueprintDeployment) => r.state,
          formatValue: (v: unknown) => ({
            label:
              v === "planned"
                ? "Planned"
                : v === "removed"
                  ? "Removed"
                  : "Applied",
          }),
          hideWhenSingle: true,
        },
      },
    },
    contents: {
      id: "contents",
      accessorKey: "summary_text",
      header: "Made",
      cell: ({ row }) => (
        <span className="whitespace-nowrap text-muted-foreground">
          {row.original.summary_text || "-"}
        </span>
      ),
    },
    by: {
      id: "by",
      accessorFn: (r) => r.created_by?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="By" />,
      cell: ({ row }) =>
        row.original.created_by ? (
          <PersonLink
            name={row.original.created_by.name}
            id={row.original.created_by.id}
          />
        ) : (
          dash
        ),
    },
    created: timeAgoColumn<BlueprintDeployment>({
      id: "created",
      header: "Deployed",
      get: (r) => r.created_at,
    }),
  }
  const order: BlueprintDeploymentColumnId[] = [
    "numid",
    "blueprint",
    "version",
    "site",
    "state",
    "by",
    "created",
    "contents",
  ]
  return order.filter((id) => !omit.has(id)).map((id) => all[id])
}
