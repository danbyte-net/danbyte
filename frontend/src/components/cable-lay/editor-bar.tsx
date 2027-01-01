import { Redo2, Undo2 } from "lucide-react"

import { BarTip } from "@/components/map-toolbar"
import { Button } from "@/components/ui/button"

// What the editors of cables in trays and managers have in common around the
// drawing: undo and redo, and the heading of a part.

interface Steps {
  canUndo: boolean
  canRedo: boolean
  undo: () => void
  redo: () => void
}

export function UndoRedo({ history: h }: { history: Steps }) {
  return (
    <>
      <BarTip tip="Undo" shortcut="Ctrl Z">
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="Undo"
          disabled={!h.canUndo}
          onClick={h.undo}
        >
          <Undo2 />
        </Button>
      </BarTip>
      <BarTip tip="Redo" shortcut="Ctrl Shift Z">
        <Button
          variant="outline"
          size="icon-sm"
          aria-label="Redo"
          disabled={!h.canRedo}
          onClick={h.redo}
        >
          <Redo2 />
        </Button>
      </BarTip>
    </>
  )
}

/** Ctrl Z and Ctrl Shift Z (or Ctrl Y) inside an editor. */
export const undoKeys =
  (h: Steps, canEdit: boolean, after: () => void) =>
  (e: React.KeyboardEvent) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return
    if ((e.target as Element).closest("input, textarea")) return
    const key = e.key.toLowerCase()
    if (key !== "z" && key !== "y") return
    // Not the undo of the page behind it.
    e.preventDefault()
    e.stopPropagation()
    if (!canEdit) return
    if (key === "y" || e.shiftKey) h.redo()
    else h.undo()
    after()
  }

export function Head({
  title,
  scope,
  info,
  action,
}: {
  title: string
  /** An (i) after the title. */
  info?: React.ReactNode
  /** How far a change below goes, where that is not obvious. */
  scope?: string
  action?: React.ReactNode
}) {
  return (
    <div className="flex h-7 items-center gap-2">
      <h3 className="truncate text-sm font-medium">{title}</h3>
      {info}
      {scope && (
        <span className="shrink-0 text-xs whitespace-nowrap text-muted-foreground">
          {scope}
        </span>
      )}
      <div className="ml-auto shrink-0">{action}</div>
    </div>
  )
}
