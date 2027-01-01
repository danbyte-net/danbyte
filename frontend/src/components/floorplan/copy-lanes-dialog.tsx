import { useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { apiAll } from "@/lib/api-all"
import { FormCombobox } from "@/components/forms"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

import type { Lane } from "./tray-lanes"

/** A row of `GET tray-lane-sets/`. */
interface LaneSetRow {
  id: string
  name: string
  site: { id: string; name: string } | null
  lanes: Lane[]
  tray_count: number
}

/** Pick another run to take the lanes of. */
export function CopyLanesDialog({
  open,
  own,
  onOpenChange,
  onCopy,
}: {
  open: boolean
  /** The lanes of this run: not offered. */
  own: string | null
  onOpenChange: (open: boolean) => void
  onCopy: (lanes: Lane[]) => void
}) {
  const [id, setId] = useState<string | null>(null)
  const sets = useQuery({
    queryKey: ["tray-lane-sets"],
    queryFn: () => apiAll<LaneSetRow>("/api/tray-lane-sets/"),
    enabled: open,
  })
  const rows = (sets.data?.results ?? []).filter(
    (s) => s.id !== own && s.lanes.length
  )
  const from = rows.find((s) => s.id === id)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Lanes of another run</DialogTitle>
        </DialogHeader>
        {sets.isError ? (
          <QueryError error={sets.error} />
        ) : (
          <FormCombobox
            label="Run"
            value={id}
            placeholder={sets.isLoading ? "Loading…" : "Choose a run…"}
            emptyText="No other run has lanes."
            options={rows.map((s) => ({
              value: s.id,
              label: s.name || "Run",
              detail: s.lanes.map((l) => l.name).join(", "),
              hint: s.site?.name,
            }))}
            onChange={setId}
          />
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            disabled={!from}
            onClick={() => {
              if (from) onCopy(from.lanes)
              setId(null)
              onOpenChange(false)
            }}
          >
            Copy
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
