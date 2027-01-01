import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { TrayType } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidateTrays } from "@/lib/tray-types"
import { ConfirmDialog } from "@/components/confirm-dialog"

/** Its trays keep their size and lanes, without a type. */
export function TrayTypeDeleteDialog({
  type,
  onOpenChange,
  onDeleted,
}: {
  type: TrayType | null
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/tray-types/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success(`Deleted ${type?.name ?? "the tray type"}`)
      invalidateTrays(qc)
      onOpenChange(false)
      onDeleted?.()
    },
    onError: (err) => apiErrorToast(err),
  })
  const n = type?.tray_count ?? 0
  return (
    <ConfirmDialog
      open={!!type}
      onOpenChange={onOpenChange}
      title={`Delete ${type?.name ?? "this tray type"}?`}
      description={
        n > 0
          ? `${n} ${n === 1 ? "tray has" : "trays have"} this type. ${n === 1 ? "It keeps its" : "They keep their"} size and lanes.`
          : "No tray has this type."
      }
      pending={m.isPending}
      onConfirm={() => type && m.mutate(type.id)}
    />
  )
}
