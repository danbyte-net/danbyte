import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ServiceNowConnection } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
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

export function ServiceNowDeleteDialog({
  connection,
  onClose,
  onDeleted,
}: {
  connection: ServiceNowConnection
  onClose: () => void
  onDeleted?: () => void
}) {
  const qc = useQueryClient()
  const del = useMutation({
    mutationFn: () =>
      api(`/api/servicenow-connections/${connection.id}/`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      toast.success("Connection removed")
      void qc.invalidateQueries({ queryKey: ["servicenow-connections"] })
      onClose()
      onDeleted?.()
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <AlertDialog open onOpenChange={(o) => !o && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {connection.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            Removes the connection and its stored login.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={del.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            writes="DELETE /api/servicenow-connections/{}/"
            variant="destructive"
            disabled={del.isPending}
            onClick={(e) => {
              e.preventDefault()
              del.mutate()
            }}
          >
            {del.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
