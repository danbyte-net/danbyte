import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { PersonPage } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { TimeCell } from "@/components/cells/time-ago"
import { RowActions } from "@/components/row-actions"
import { Badge } from "@/components/ui/badge"
import { SimpleTable } from "@/components/ui/simple-table"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"

interface Row {
  id: string
  name: string
  kind_label: string
  saved_at: string | null
  last_used_at: string | null
  locked: boolean
}

/** For administrators: that somebody keeps logins of their own, and a way to
 * remove one. What is in them stays with the person. */
export function PersonLogins({ person }: { person: PersonPage }) {
  const qc = useQueryClient()
  const url = `/api/people/${person.id}/logins/`
  const key = ["person-logins", person.id]
  const [removing, setRemoving] = useState<Row | null>(null)
  const q = useQuery({
    queryKey: key,
    queryFn: () => api<{ logins: Row[] }>(url),
  })
  const remove = useMutation({
    mutationFn: (r: Row) => api<void>(`${url}${r.id}/`, { method: "DELETE" }),
    onSuccess: (_r, row) => {
      void qc.invalidateQueries({ queryKey: key })
      toast.success(`Removed ${row.name}`)
      setRemoving(null)
    },
    onError: (err) => apiErrorToast(err),
  })
  if (!q.data) return null
  return (
    <section>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wide uppercase">
        Personal logins
      </h2>
      <SimpleTable
        data={q.data.logins}
        getRowKey={(r) => r.id}
        empty="None."
        columns={[
          {
            id: "name",
            header: "Name",
            flex: true,
            cell: (r) => (
              <span className="inline-flex items-center gap-1.5 font-medium">
                {r.name}
                {r.locked && <Badge variant="warning">Locked</Badge>}
              </span>
            ),
          },
          { id: "kind", header: "Kind", cell: (r) => r.kind_label },
          {
            id: "saved",
            header: "Saved",
            cell: (r) => (r.saved_at ? <TimeCell iso={r.saved_at} /> : "-"),
          },
          {
            id: "used",
            header: "Last used",
            cell: (r) =>
              r.last_used_at ? <TimeCell iso={r.last_used_at} /> : "Never",
          },
          {
            id: "actions",
            header: "",
            align: "right",
            cell: (r) => (
              <RowActions
                removes="DELETE /api/people/{}/logins/{}/"
                onDelete={() => setRemoving(r)}
                deleteLabel="Remove"
              />
            ),
          },
        ]}
      />
      <AlertDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove {removing?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              {person.display_name || person.username} can save it again.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={remove.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              writes="DELETE /api/people/{}/logins/{}/"
              variant="destructive"
              disabled={remove.isPending}
              onClick={(e) => {
                e.preventDefault()
                if (removing) remove.mutate(removing)
              }}
            >
              {remove.isPending ? "Removing…" : "Remove"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  )
}
