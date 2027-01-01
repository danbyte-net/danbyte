import { Copy, Download } from "lucide-react"

import type { BlueprintRackCheck, BlueprintParts } from "@/lib/api"
import { copyWithToast } from "@/lib/clipboard"
import { downloadBlob, toCsv } from "@/lib/table-export"
import { EmptyState } from "@/components/empty-state"
import { OverviewTable } from "@/components/overview-table"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import type { SimpleColumn } from "@/components/ui/simple-table"

/** One line of the parts list: a device type, a rack type or a cable. */
export interface PartRow {
  kind: "Device" | "Rack" | "Cable"
  manufacturer: string
  part: string
  size: string
  count: number
  /** Units the devices take; racks and cables take none. */
  units: number | null
}

/** The parts as one list: devices, then racks, then cables. */
export function partRows(parts: BlueprintParts | null | undefined): PartRow[] {
  if (!parts) return []
  return [
    ...parts.devices.map((d): PartRow => ({
      kind: "Device",
      manufacturer: d.manufacturer,
      part: d.model,
      size: `${d.u_each} U`,
      count: d.count,
      units: d.u_total,
    })),
    ...parts.racks.map((r): PartRow => ({
      kind: "Rack",
      manufacturer: r.manufacturer,
      part: r.type,
      size: `${r.u_height} U`,
      count: r.count,
      units: null,
    })),
    ...parts.cables.map((c): PartRow => ({
      kind: "Cable",
      manufacturer: "",
      part: c.type,
      size: c.length ? `${c.length} ${c.length_unit}`.trim() : "",
      count: c.count,
      units: null,
    })),
  ]
}

/** The parts list as CSV, one row per part. */
export function partsCsv(rows: PartRow[]): string {
  return toCsv(
    ["Kind", "Manufacturer", "Part", "Size", "Count", "Total U"].map(
      (header) => ({ header })
    ),
    rows.map((r) => [
      r.kind,
      r.manufacturer,
      r.part,
      r.size,
      String(r.count),
      r.units == null ? "" : String(r.units),
    ])
  )
}

const muted = (text: string) => (
  <span className="text-muted-foreground">{text}</span>
)

const PART_COLUMNS: SimpleColumn<PartRow>[] = [
  {
    id: "kind",
    header: "Kind",
    cell: (r) => muted(r.kind),
  },
  {
    id: "part",
    header: "Part",
    cell: (r) =>
      r.part
        ? [r.manufacturer, r.part].filter(Boolean).join(" ")
        : muted("No type"),
  },
  { id: "size", header: "Size", cell: (r) => r.size || muted("-") },
  {
    id: "count",
    header: "Count",
    align: "right",
    cell: (r) => <span className="num">{r.count}</span>,
  },
  {
    id: "units",
    header: "Total U",
    cell: (r) =>
      r.units == null ? muted("-") : <span className="num">{r.units}</span>,
  },
]

/** What a deploy makes, counted, with Copy and Download as CSV. Adopted
 * and existing objects are not on it: nothing to buy for those. */
export function PartsCard({
  parts,
  filename,
}: {
  parts: BlueprintParts | null | undefined
  /** Download name, without `.csv`. */
  filename: string
}) {
  const rows = partRows(parts)
  if (rows.length === 0)
    return (
      <Section title="Parts">
        <EmptyState title="No parts." />
      </Section>
    )
  const csv = () => partsCsv(rows)
  return (
    <OverviewTable
      title="Parts"
      count={rows.length}
      columns={PART_COLUMNS}
      data={rows}
      getRowKey={(r, i) => `${r.kind}${r.manufacturer}${r.part}${r.size}${i}`}
      actions={
        <>
          <Button
            variant="outline"
            size="xs"
            onClick={() => void copyWithToast(csv(), "Copied")}
          >
            <Copy /> Copy CSV
          </Button>
          <Button
            variant="outline"
            size="xs"
            onClick={() =>
              downloadBlob(`${filename}.csv`, "text/csv;charset=utf-8", csv())
            }
          >
            <Download /> Download CSV
          </Button>
        </>
      }
    />
  )
}

/** The checks grouped by rack, racks in the order the server sent them. */
export function checksByRack(
  checks: BlueprintRackCheck[]
): [string, BlueprintRackCheck[]][] {
  const out = new Map<string, BlueprintRackCheck[]>()
  for (const c of checks) {
    const key = c.rack.id ?? `name:${c.rack.name}`
    const list = out.get(key)
    if (list) list.push(c)
    else out.set(key, [c])
  }
  return [...out.values()].map((list) => [list[0].rack.name, list])
}

/** The warnings, one line each, as the apply confirm names them. */
export function warningLines(checks: BlueprintRackCheck[]): string[] {
  return checks
    .filter((c) => c.level === "warning")
    .map((c) => `${c.rack.name}: ${c.text}`)
}

const KIND_LABEL: Record<string, string> = {
  space: "Space",
  power: "Power",
  cooling: "Cooling",
  weight: "Weight",
  floor_plan: "Floor plan",
}

/** Space, power, cooling and weight of the racks a deploy fills: one row
 * per rack. A warning does not stop apply. */
export function ChecksCard({ checks }: { checks: BlueprintRackCheck[] }) {
  if (checks.length === 0) return null
  const warnings = checks.filter((c) => c.level === "warning").length
  return (
    <Section
      title="Checks"
      badge={
        warnings > 0 && (
          <Badge variant="warning">
            {warnings} {warnings === 1 ? "warning" : "warnings"}
          </Badge>
        )
      }
    >
      <ul className="divide-y divide-border rounded-lg border border-border">
        {checksByRack(checks).map(([name, list]) => (
          <li
            key={`${list[0].rack.id ?? ""}${name}`}
            className="flex items-baseline gap-3 px-3 py-2 text-[13px]"
          >
            <span className="w-32 shrink-0 truncate font-medium">{name}</span>
            <ul className="min-w-0 flex-1 space-y-1">
              {list.map((c) => (
                <li
                  key={`${c.kind}${c.level}${c.text}`}
                  className="flex items-baseline gap-2"
                >
                  <Badge
                    variant={c.level === "warning" ? "warning" : "info"}
                    className="shrink-0"
                  >
                    {(c.kind && KIND_LABEL[c.kind]) ?? "Rack"}
                  </Badge>
                  <span
                    className={
                      c.level === "warning"
                        ? undefined
                        : "text-muted-foreground"
                    }
                  >
                    {c.text}
                  </span>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </Section>
  )
}
