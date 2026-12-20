import type { ColumnDef } from "@tanstack/react-table"

import type { Arrival } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { dash } from "@/components/cells/dash"
import { SortHeader } from "@/components/data-table"
import { Badge } from "@/components/ui/badge"

// When planned equipment should arrive, on devices and parts.
//
//   <ExpectedOn date={d.expected_on} arrival={d.arrival} />
//   expectedOnColumn<Device>()     - hidden until ticked, with the Arrival facet

/** The facet's values, as the server counts them (api/arrival.py). */
export const ARRIVAL_LABELS: Record<string, string> = {
  due: "Due",
  late: "Late",
  __none__: "Not planned",
}

export function ExpectedOn({
  date,
  arrival,
}: {
  date?: string | null
  arrival?: Arrival | null
}) {
  const { formatDate } = useDateFormat()
  if (!date) return dash
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span className="num text-xs">{formatDate(date)}</span>
      {arrival === "late" && <Badge variant="destructive">Late</Badge>}
    </span>
  )
}

export function expectedOnColumn<
  T extends { expected_on?: string | null; arrival?: Arrival | null },
>(): ColumnDef<T, unknown> {
  return {
    id: "expected_on",
    accessorFn: (r) => r.expected_on ?? undefined,
    sortUndefined: "last",
    header: ({ column }) => <SortHeader column={column} label="Expected on" />,
    cell: ({ row }) => (
      <ExpectedOn
        date={row.original.expected_on}
        arrival={row.original.arrival}
      />
    ),
    meta: {
      label: "Expected on",
      defaultHidden: true,
      facet: {
        kind: "enum",
        label: "Arrival",
        get: (r: T) => r.arrival ?? "__none__",
        formatValue: (v) => ({ label: ARRIVAL_LABELS[v] ?? v }),
      },
      export: { value: (r: T) => r.expected_on ?? "" },
    },
  }
}
