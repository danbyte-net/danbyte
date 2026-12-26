import type { ColumnDef } from "@tanstack/react-table"

import type { ServiceNowLocation } from "@/lib/api"
import { SortHeader } from "@/components/data-table"
import { Checkbox } from "@/components/ui/checkbox"
import { Combobox } from "@/components/ui/combobox"
import type { ComboboxOption } from "@/components/ui/combobox"
import { dash } from "@/components/cells/dash"

// The ServiceNow setup's Sites step: which location is which site.

/** What a location becomes: a site that exists, or a new one. */
export interface ServiceNowPlace {
  name: string
  site: string | null
  create: boolean
}
export type ServiceNowPlaces = Partial<Record<string, ServiceNowPlace>>

export function buildServiceNowSiteColumns(opts: {
  places: ServiceNowPlaces
  sites: ComboboxOption[]
  /** The mapped location above one that is not mapped itself. */
  via: (l: ServiceNowLocation) => string
  counted: boolean
  onSet: (
    l: ServiceNowLocation,
    p: Omit<ServiceNowPlace, "name"> | null
  ) => void
}): ColumnDef<ServiceNowLocation, unknown>[] {
  const { places, sites, via, counted, onSet } = opts
  const cols: ColumnDef<ServiceNowLocation, unknown>[] = [
    {
      id: "path",
      accessorKey: "path",
      header: ({ column }) => <SortHeader column={column} label="Location" />,
      cell: ({ row }) => {
        const above = row.original.path.slice(0, -row.original.name.length)
        return (
          <span className="whitespace-nowrap">
            <span className="text-muted-foreground">{above}</span>
            <span className="font-medium">{row.original.name}</span>
          </span>
        )
      },
    },
  ]
  if (counted)
    cols.push({
      id: "records",
      accessorKey: "records",
      header: ({ column }) => <SortHeader column={column} label="Records" />,
      cell: ({ row }) =>
        row.original.records ? (
          <span className="num">{row.original.records.toLocaleString()}</span>
        ) : (
          dash
        ),
    })
  cols.push(
    {
      id: "site",
      accessorFn: (l) => places[l.sys_id]?.site ?? "",
      header: "Site",
      enableSorting: false,
      cell: ({ row }) => {
        const p = places[row.original.sys_id]
        const above = p ? "" : via(row.original)
        return (
          <div className="w-56">
            <Combobox
              aria-label={`Site of ${row.original.name}`}
              value={p?.site ?? null}
              onChange={(v) =>
                onSet(row.original, v ? { site: v, create: false } : null)
              }
              options={sites}
              noneLabel="Not a site"
              placeholder={
                p?.create ? "New site" : above ? `In ${above}` : "Not a site"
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
          checked={places[row.original.sys_id]?.create ?? false}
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
