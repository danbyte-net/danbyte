import type { ColumnDef } from "@tanstack/react-table"

import type {
  ServiceNowCustomField,
  ServiceNowFieldColumn,
  ServiceNowFieldPlan,
  ServiceNowRule,
} from "@/lib/api"
import { fieldTypeLabel } from "@/lib/custom-fields"
import { SortHeader } from "@/components/data-table"
import { Badge } from "@/components/ui/badge"
import { Checkbox } from "@/components/ui/checkbox"
import { Combobox } from "@/components/ui/combobox"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { dash } from "@/components/cells/dash"
import { FormSelect } from "@/components/forms"

// The ServiceNow setup's Fields step: which columns go into which custom
// field, and the preview of what saving does to custom fields.

export const SERVICENOW_RULES: { value: ServiceNowRule; label: string }[] = [
  { value: "danbyte", label: "Keep Danbyte" },
  { value: "servicenow", label: "Use ServiceNow" },
  { value: "merge", label: "Merge" },
]

/** A ticked column. */
export interface PickedColumn {
  column: string
  label: string
  rule: ServiceNowRule
  /** The custom field it goes into; null makes a new one. */
  field: string | null
  key: string
  type: string
  /** ServiceNow's choice labels. */
  choices: string[]
}

const NEW = "__new__"

/** The choices saving would add to the field. */
export function addedChoices(
  p: PickedColumn,
  fields: ServiceNowCustomField[]
): string[] {
  const target = p.field ? fields.find((f) => f.id === p.field) : null
  if (target) {
    if (target.type !== "select") return []
    return p.choices.filter((c) => !target.choices.includes(c))
  }
  return p.type === "select" ? p.choices : []
}

function ListBadge({
  items,
  label,
  variant = "outline",
}: {
  items: string[]
  label: string
  variant?: "outline" | "warning"
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant={variant} className="text-[10px] whitespace-nowrap">
          {label}
        </Badge>
      </TooltipTrigger>
      <TooltipContent variant="panel" className="max-w-96">
        {items.slice(0, 20).join(", ")}
        {items.length > 20 && ` … ${items.length - 20} more`}
      </TooltipContent>
    </Tooltip>
  )
}

export function buildServiceNowFieldMapColumns(opts: {
  picked: Partial<Record<string, PickedColumn>>
  fields: ServiceNowCustomField[]
  types: { value: string; label: string }[]
  onPick: (c: ServiceNowFieldColumn, on: boolean) => void
  onChange: (column: string, patch: Partial<PickedColumn>) => void
}): ColumnDef<ServiceNowFieldColumn, unknown>[] {
  const { picked, fields, types, onPick, onChange } = opts
  const targets = [
    { value: NEW, label: "New field" },
    ...fields.map((f) => ({ value: f.id, label: f.label })),
  ]
  return [
    {
      id: "on",
      header: "",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => (
        <Checkbox
          aria-label={`Bring over ${row.original.label}`}
          checked={!!picked[row.original.name]}
          onCheckedChange={(v) => onPick(row.original, v === true)}
        />
      ),
    },
    {
      id: "label",
      accessorKey: "label",
      header: ({ column }) => <SortHeader column={column} label="Column" />,
      cell: ({ row }) => (
        <span className="flex items-center gap-2 whitespace-nowrap">
          <span className="font-medium">{row.original.label}</span>
          <span className="font-mono text-[11px] text-muted-foreground">
            {row.original.name}
          </span>
          {!row.original.type && (
            <Badge variant="secondary" className="text-[10px]">
              Type unknown
            </Badge>
          )}
        </span>
      ),
    },
    {
      id: "samples",
      accessorFn: (c) => c.samples.join(", "),
      header: "Samples",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.samples.length === 0 ? (
          dash
        ) : (
          <span className="block max-w-64 truncate text-xs text-muted-foreground">
            {row.original.samples.join(" · ")}
          </span>
        ),
    },
    {
      id: "field",
      header: "Custom field",
      enableSorting: false,
      cell: ({ row }) => {
        const p = picked[row.original.name]
        return (
          <div className="w-52">
            <Combobox
              aria-label={`Custom field of ${row.original.label}`}
              value={p ? (p.field ?? NEW) : null}
              disabled={!p}
              options={targets}
              placeholder="Not brought over"
              onChange={(v) => {
                const target = fields.find((f) => f.id === v)
                onChange(row.original.name, {
                  field: target?.id ?? null,
                  type: target ? target.type : row.original.guess,
                })
              }}
            />
          </div>
        )
      },
    },
    {
      id: "type",
      header: "Type",
      enableSorting: false,
      cell: ({ row }) => {
        const p = picked[row.original.name]
        if (!p) return null
        if (p.field)
          return (
            <span className="text-xs whitespace-nowrap text-muted-foreground">
              {fieldTypeLabel(p.type)}
            </span>
          )
        return (
          <div className="w-40">
            <FormSelect
              label={`Type of ${row.original.label}`}
              labelHidden
              value={p.type}
              options={types}
              onChange={(v) =>
                onChange(row.original.name, { type: v ?? "text" })
              }
            />
          </div>
        )
      },
    },
    {
      id: "choices",
      header: "Choices",
      enableSorting: false,
      cell: ({ row }) => {
        const p = picked[row.original.name]
        if (!p) return null
        const added = addedChoices(p, fields)
        if (added.length === 0) return dash
        return (
          <ListBadge
            items={added}
            label={p.field ? `+${added.length} new` : `${added.length}`}
          />
        )
      },
    },
    {
      id: "rule",
      header: "When both differ",
      enableSorting: false,
      cell: ({ row }) => {
        const p = picked[row.original.name]
        if (!p) return null
        return (
          <div className="w-40">
            <FormSelect
              label={`Rule for ${row.original.label}`}
              labelHidden
              value={p.rule}
              options={SERVICENOW_RULES}
              onChange={(v) =>
                onChange(row.original.name, {
                  rule:
                    SERVICENOW_RULES.find((r) => r.value === v)?.value ??
                    "danbyte",
                })
              }
            />
          </div>
        )
      },
    },
  ]
}

const ACTION: Record<
  ServiceNowFieldPlan["action"],
  { label: string; variant: "success" | "info" | "secondary" }
> = {
  create: { label: "New", variant: "success" },
  extend: { label: "Changed", variant: "info" },
  use: { label: "As it is", variant: "secondary" },
}

export function buildServiceNowFieldPlanColumns(
  notChoices: Record<string, string[]>
): ColumnDef<ServiceNowFieldPlan, unknown>[] {
  return [
    {
      id: "label",
      accessorKey: "label",
      header: ({ column }) => (
        <SortHeader column={column} label="Custom field" />
      ),
      cell: ({ row }) => (
        <span className="flex items-center gap-2 whitespace-nowrap">
          <span className="font-medium">{row.original.label}</span>
          <span className="font-mono text-[11px] text-muted-foreground">
            {row.original.key}
          </span>
        </span>
      ),
    },
    {
      id: "action",
      accessorFn: (p) => ACTION[p.action].label,
      header: ({ column }) => <SortHeader column={column} label="Saving" />,
      cell: ({ row }) => {
        const a = ACTION[row.original.action]
        return (
          <Badge variant={a.variant} className="text-[10px]">
            {a.label}
          </Badge>
        )
      },
    },
    {
      id: "type",
      accessorFn: (p) => fieldTypeLabel(p.type),
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ row }) => (
        <span className="whitespace-nowrap">
          {fieldTypeLabel(row.original.type)}
        </span>
      ),
    },
    {
      id: "column",
      accessorKey: "column",
      header: "From",
      cell: ({ row }) => (
        <span className="font-mono text-[11px] text-muted-foreground">
          {row.original.column}
        </span>
      ),
    },
    {
      id: "detail",
      header: "Detail",
      enableSorting: false,
      cell: ({ row }) => {
        const p = row.original
        const missing = notChoices[p.label] ?? []
        const parts = [
          p.choices.length > 0 && (
            <ListBadge
              key="choices"
              items={p.choices}
              label={
                p.action === "create"
                  ? `${p.choices.length} choices`
                  : `+${p.choices.length} choices`
              }
            />
          ),
          p.adds_device && (
            <Badge key="device" variant="outline" className="text-[10px]">
              + Devices
            </Badge>
          ),
          missing.length > 0 && (
            <ListBadge
              key="missing"
              items={missing}
              variant="warning"
              label={`${missing.length} not a choice`}
            />
          ),
        ].filter(Boolean)
        return parts.length ? (
          <span className="flex items-center gap-1.5">{parts}</span>
        ) : (
          dash
        )
      },
    },
  ]
}
