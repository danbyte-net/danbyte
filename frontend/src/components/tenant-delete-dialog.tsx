import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api, backgroundRuns } from "@/lib/api"
import type { BackgroundRun, Tenant } from "@/lib/api"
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
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  refreshTenants,
  TenantDeletingDialog,
} from "@/components/tenant-deleting"
import { apiErrorToast } from "@/lib/api-toast"

export interface TenantDeleteDialogProps {
  tenant: Tenant | null
  onOpenChange: (open: boolean) => void
  onDeleted?: () => void
}

// Tenant deletes are catastrophic - every prefix/IP/VLAN under them
// cascades. Require the user to type the tenant name to confirm, like
// GitHub does for repo deletion. A large one is deleted by a background run,
// which is shown here then, also to who opens this again.
export function TenantDeleteDialog({
  tenant,
  onOpenChange,
  onDeleted,
}: TenantDeleteDialogProps) {
  const qc = useQueryClient()
  const [typed, setTyped] = useState("")

  const [started, setStarted] = useState<{ of: string; run: string }>()
  const going = useQuery({
    queryKey: ["background-runs", "tenant_delete", tenant?.id],
    queryFn: () => backgroundRuns("?kind=tenant_delete&active=1"),
    enabled: !!tenant?.deleting,
    gcTime: 0,
  })
  const found = going.data?.find((r) => r.object_id === tenant?.id)?.id
  // Kept: once it is through it is no longer among them.
  if (tenant && found && started?.run !== found)
    setStarted({ of: tenant.id, run: found })

  const m = useMutation({
    mutationFn: () =>
      api<{ run: BackgroundRun } | undefined>(`/api/tenants/${tenant!.id}/`, {
        method: "DELETE",
      }),
    onSuccess: (answer) => {
      setTyped("")
      refreshTenants(qc, !answer)
      if (answer) {
        setStarted({ of: tenant!.id, run: answer.run.id })
        return
      }
      toast.success(`Deleted ${tenant!.name}`)
      onOpenChange(false)
      onDeleted?.()
    },
    onError: (err) => apiErrorToast(err),
  })

  if (tenant && started?.of === tenant.id)
    return (
      <TenantDeletingDialog
        runId={started.run}
        name={tenant.name}
        onClose={(deleted) => {
          setStarted(undefined)
          onOpenChange(false)
          if (deleted) onDeleted?.()
        }}
      />
    )

  const matches = typed === tenant?.name
  const total =
    (tenant?.site_count ?? 0) +
    (tenant?.prefix_count ?? 0) +
    (tenant?.vlan_count ?? 0) +
    (tenant?.ip_count ?? 0)

  return (
    <AlertDialog
      open={!!tenant}
      onOpenChange={(o) => {
        if (!o) setTyped("")
        onOpenChange(o)
      }}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete tenant {tenant?.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            {total > 0
              ? `This will permanently delete ${tenant?.site_count} site${tenant?.site_count === 1 ? "" : "s"}, ${tenant?.prefix_count} prefix${tenant?.prefix_count === 1 ? "" : "es"}, ${tenant?.vlan_count} VLAN${tenant?.vlan_count === 1 ? "" : "s"}, ${tenant?.ip_count} IP${tenant?.ip_count === 1 ? "" : "s"}, and every other record owned by this tenant.`
              : "This action can't be undone."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <div className="grid gap-1.5">
          <Label className="text-xs">
            Type <span className="font-mono font-semibold">{tenant?.name}</span>{" "}
            to confirm
          </Label>
          <Input
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            placeholder={tenant?.name}
            autoComplete="off"
            autoFocus
          />
        </div>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            writes="DELETE /api/tenants/{}/"
            variant="destructive"
            disabled={m.isPending || !matches}
            onClick={(e) => {
              e.preventDefault()
              m.mutate()
            }}
          >
            {m.isPending ? "Deleting…" : "Delete tenant"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
