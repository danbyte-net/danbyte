import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { ApiError, api, apiErrorMessage } from "@/lib/api"
import type { CableType } from "@/lib/api"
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
import { apiErrorToast } from "@/lib/api-toast"

export interface CableTypeDeleteDialogProps {
  cableType: CableType | null
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}

/** A type in use can't be deleted: the server answers 409 with how many
 * cables use it. The dialog says so up front from the type's count, and
 * shows the server's answer when cables took the type after it loaded. */
export function CableTypeDeleteDialog({
  cableType,
  onOpenChange,
  onDeleted,
}: CableTypeDeleteDialogProps) {
  const qc = useQueryClient()
  // Kept per type, so the dialog opened on another one starts clean.
  const [refused, setRefused] = useState<{ id: string; detail: string }>()
  const m = useMutation({
    mutationFn: (target: CableType) =>
      api<void>(`/api/cable-types/${target.id}/`, { method: "DELETE" }),
    onSuccess: (_, target) => {
      toast.success(`Deleted ${target.name}`)
      qc.invalidateQueries({ queryKey: ["cable-types"] })
      qc.invalidateQueries({ queryKey: ["cable-type-search"] })
      onOpenChange(false)
      onDeleted?.()
    },
    onError: (err, target) => {
      if (err instanceof ApiError && err.status === 409) {
        setRefused({ id: target.id, detail: apiErrorMessage(err) })
        qc.invalidateQueries({ queryKey: ["cable-types"] })
        qc.invalidateQueries({ queryKey: ["cable-type", target.id] })
        return
      }
      apiErrorToast(err)
    },
  })

  const used = cableType?.cable_count ?? 0
  const inUse =
    cableType && refused?.id === cableType.id
      ? refused.detail
      : used > 0
        ? `${used} cable${used === 1 ? " uses" : "s use"} this type.`
        : null

  return (
    <AlertDialog open={!!cableType} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {cableType?.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            {inUse ?? "This action can't be undone."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={m.isPending || !!inUse}
            onClick={(e) => {
              e.preventDefault()
              if (cableType) m.mutate(cableType)
            }}
          >
            {m.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
