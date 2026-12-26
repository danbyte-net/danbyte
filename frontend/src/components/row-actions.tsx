import { Link, type LinkProps } from "@tanstack/react-router"
import { Pencil, Trash2 } from "lucide-react"

import { OutsideGate } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"

/**
 * Inline row action buttons for DataTable "actions" columns - replaces the
 * per-row "…" dropdown with always-visible, subtle icon buttons (the row's
 * name is the Open link, so we only surface Edit + Delete here, plus any
 * `extra` actions a page needs). Right-aligned to sit at the table's edge.
 */
export function RowActions({
  editTo,
  editParams,
  onEdit,
  onDelete,
  deleteLabel = "Delete",
  extra,
  outside,
  edits,
  removes,
}: {
  /** Edit route (e.g. "/manufacturers/$id/edit") + its params. */
  editTo?: LinkProps["to"]
  editParams?: Record<string, string>
  /** Dialog-based editors: click handler instead of an edit route. */
  onEdit?: () => void
  onDelete?: () => void
  deleteLabel?: string
  /** Page-specific buttons rendered before Edit (already icon-sized). */
  extra?: React.ReactNode
  /** Why this row can't be changed in the change set the tab works in. */
  outside?: string | null
  /** The requests Edit and Delete make (change-sets/write-gate.tsx). */
  edits?: string
  removes?: string
}) {
  return (
    <div className="flex items-center justify-end gap-0.5">
      {extra}
      {onEdit && !editTo && (
        <OutsideGate why={outside}>
          <Button
            writes={edits}
            variant="ghost"
            size="icon"
            className="h-7 w-7 text-muted-foreground hover:text-foreground"
            title="Edit"
            onClick={onEdit}
          >
            <Pencil className="h-3.5 w-3.5" />
            <span className="sr-only">Edit</span>
          </Button>
        </OutsideGate>
      )}
      {editTo && (
        <Button
          variant="ghost"
          size="icon"
          className="h-7 w-7 text-muted-foreground hover:text-foreground"
          title="Edit"
          asChild
        >
          <Link to={editTo} params={editParams}>
            <Pencil className="h-3.5 w-3.5" />
            <span className="sr-only">Edit</span>
          </Link>
        </Button>
      )}
      {onDelete && (
        <OutsideGate why={outside}>
          <Button
            writes={removes}
            variant="ghost"
            size="icon"
            className="h-7 w-7 text-muted-foreground hover:text-destructive"
            title={deleteLabel}
            onClick={onDelete}
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span className="sr-only">{deleteLabel}</span>
          </Button>
        </OutsideGate>
      )}
    </div>
  )
}
