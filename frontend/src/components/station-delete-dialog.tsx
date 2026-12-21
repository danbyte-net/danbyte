import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { Station } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidateStationViews } from "@/lib/stations"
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

export interface StationDeleteDialogProps {
  station: Station | null
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}

/** Deleting a station keeps its modules: they carry on as plain devices,
 * their slots cleared. The dialog says how many. */
export function StationDeleteDialog({
  station,
  onOpenChange,
  onDeleted,
}: StationDeleteDialogProps) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: (target: Station) =>
      api<void>(`/api/stations/${target.id}/`, { method: "DELETE" }),
    onSuccess: (_, target) => {
      toast.success(`Deleted ${target.name}`)
      invalidateStationViews(qc)
      onOpenChange(false)
      onDeleted?.()
    },
    onError: (err) => apiErrorToast(err),
  })
  const n = station?.member_count ?? 0

  return (
    <AlertDialog open={!!station} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete station {station?.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            {n > 0
              ? `Its ${n} ${n === 1 ? "device stays" : "devices stay"}, without a slot.`
              : "This action can't be undone."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={m.isPending}
            onClick={(e) => {
              e.preventDefault()
              if (station) m.mutate(station)
            }}
          >
            {m.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
