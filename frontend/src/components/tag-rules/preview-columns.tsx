import type { ColumnDef } from "@tanstack/react-table"

import type { Tag, TagRulePreview } from "@/lib/api"
import { TagBadge } from "@/components/cells/tag-badge"
import { ObjectLink } from "@/components/columns/compliance-columns"
import { Badge } from "@/components/ui/badge"

type Row = TagRulePreview["hosts"][number]

/** The hosts a rule would change: which tags come or go, and what was found. */
export function previewColumns(tags: Map<string, Tag>): ColumnDef<Row>[] {
  return [
    {
      id: "host",
      accessorKey: "name",
      header: "Host",
      cell: ({ row: { original: r } }) => (
        <ObjectLink objectType={r.object_type} id={r.id} label={r.name} />
      ),
    },
    {
      id: "change",
      accessorKey: "change",
      header: "Change",
      cell: ({ row: { original: r } }) => (
        <span className="inline-flex items-center gap-1.5">
          <Badge variant={r.change === "tag" ? "success" : "warning"}>
            {r.change === "tag" ? "Add" : "Remove"}
          </Badge>
          {r.tags.map((id) => {
            const tag = tags.get(id)
            return tag && <TagBadge key={id} tag={tag} byRule />
          })}
        </span>
      ),
    },
    {
      id: "found",
      accessorKey: "found",
      header: "Found",
      cell: ({ row: { original: r } }) => (
        <span className="whitespace-normal text-muted-foreground">
          {r.found || "-"}
        </span>
      ),
    },
    {
      id: "site",
      accessorKey: "site_name",
      header: "Site",
      cell: ({ row: { original: r } }) => (
        <span className="text-muted-foreground">{r.site_name || "-"}</span>
      ),
    },
  ]
}
