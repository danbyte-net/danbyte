import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import type { OnCallTeam } from "@/lib/oncall"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { useRefreshOnCall } from "./use-oncall"

export function OnCallTeamDeleteDialog({
  team,
  onClose,
  onDeleted,
}: {
  team: OnCallTeam | null
  onClose: () => void
  onDeleted?: () => void
}) {
  const refresh = useRefreshOnCall()
  const remove = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/oncall/teams/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success(`Deleted ${team?.name}`)
      onClose()
      onDeleted?.()
      void refresh()
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <ConfirmDialog
      open={!!team}
      onOpenChange={(o) => !o && onClose()}
      title={`Delete ${team?.name}?`}
      description="Its rotation, shifts and history are deleted too."
      pending={remove.isPending}
      writes="DELETE /api/oncall/teams/{}/"
      onConfirm={() => team && remove.mutate(team.id)}
    />
  )
}
