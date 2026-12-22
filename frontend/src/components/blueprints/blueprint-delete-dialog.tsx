import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { Blueprint } from "@/lib/api"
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

/** Delete one blueprint. Its deployments and what they made stay; each
 * deployment keeps its own copy of the body it used. */
export function BlueprintDeleteDialog({
  blueprint: b,
  onOpenChange,
  onDeleted,
}: {
  blueprint: Blueprint | null
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () =>
      api<void>(`/api/blueprints/${b!.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success(`Deleted ${b!.name}`)
      qc.invalidateQueries({ queryKey: ["blueprints"] })
      qc.invalidateQueries({ queryKey: ["blueprint-deployments"] })
      onOpenChange(false)
      onDeleted?.()
    },
    onError: (err) => apiErrorToast(err),
  })
  const deployed = (b?.deployment_count ?? 0) > 0
  return (
    <AlertDialog open={!!b} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete blueprint {b?.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            {deployed
              ? "Its deployments and what they made stay."
              : "This action can't be undone."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            writes="DELETE /api/blueprints/{}/"
            variant="destructive"
            disabled={m.isPending}
            onClick={(e) => {
              e.preventDefault()
              m.mutate()
            }}
          >
            {m.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
