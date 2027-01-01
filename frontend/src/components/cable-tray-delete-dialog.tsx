import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { CableTrayRow } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidateTrays } from "@/lib/tray-types"
import { ConfirmDialog } from "@/components/confirm-dialog"

export function CableTrayDeleteDialog({
  tray,
  onOpenChange,
  onDeleted,
}: {
  tray: Pick<
    CableTrayRow,
    "id" | "name" | "cable_count" | "hidden_cable_count"
  > | null
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/floor-plan-trays/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success(`Deleted ${tray?.name || "the tray"}`)
      invalidateTrays(qc)
      onOpenChange(false)
      onDeleted?.()
    },
    onError: (err) => apiErrorToast(err),
  })
  const n = tray ? tray.cable_count + tray.hidden_cable_count : 0
  return (
    <ConfirmDialog
      open={!!tray}
      onOpenChange={onOpenChange}
      title={`Delete ${tray?.name || "this tray"}?`}
      description={
        n > 0
          ? `It goes from its floor plan. ${n} ${n === 1 ? "cable runs" : "cables run"} through it; ${n === 1 ? "it is" : "they are"} kept.`
          : "It goes from its floor plan."
      }
      pending={m.isPending}
      writes="DELETE /api/floor-plan-trays/{}/"
      onConfirm={() => tray && m.mutate(tray.id)}
    />
  )
}
