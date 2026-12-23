import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { KeyRound } from "lucide-react"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { MY_LOGINS_KEY, MY_LOGINS_URL, useMyLogins } from "@/lib/logins"
import type { MyLogin } from "@/lib/logins"
import { useMe } from "@/lib/use-me"
import { KeptBy } from "@/components/kept-by"
import { TimeCell } from "@/components/cells/time-ago"
import { MyLoginDialog } from "@/components/logins/my-login-dialog"
import { RevealSecret, secretParts } from "@/components/reveal-secret"
import { RowActions } from "@/components/row-actions"
import { SettingsCard } from "@/components/settings/settings-card"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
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

/** Preferences: the logins only you use, for the SSH terminal. */
export function MyLoginsCard() {
  const { me } = useMe()
  const qc = useQueryClient()
  const q = useMyLogins()
  const [open, setOpen] = useState<MyLogin | "new" | null>(null)
  const [removing, setRemoving] = useState<MyLogin | null>(null)
  const remove = useMutation({
    mutationFn: (l: MyLogin) =>
      api<void>(`${MY_LOGINS_URL}${l.id}/`, { method: "DELETE" }),
    onSuccess: (_r, l) => {
      void qc.invalidateQueries({ queryKey: MY_LOGINS_KEY })
      toast.success(`Removed ${l.name}`)
      setRemoving(null)
    },
    onError: (err) => apiErrorToast(err),
  })

  const d = q.data
  // Nothing to use them with, and nothing kept: no card.
  if (!d || (!d.logins.length && (!d.terminal_on || d.mode === "off")))
    return null

  const columns: SimpleColumn<MyLogin>[] = [
    {
      id: "name",
      header: "Name",
      flex: true,
      cell: (l) => (
        <span className="grid min-w-0">
          <span className="inline-flex items-center gap-1.5 font-medium">
            <span className="truncate">{l.name}</span>
            {l.problem && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span>
                    <Badge variant="warning">Can't be used</Badge>
                  </span>
                </TooltipTrigger>
                <TooltipContent>{l.problem}</TooltipContent>
              </Tooltip>
            )}
          </span>
          <span className="truncate font-mono text-[11px] text-muted-foreground">
            {l.username}
          </span>
        </span>
      ),
    },
    {
      id: "kind",
      header: "Kind",
      cell: (l) => <span className="text-xs">{l.kind_label}</span>,
    },
    {
      id: "used",
      header: "Last used",
      cell: (l) => (
        <span className="text-xs text-muted-foreground">
          {l.last_used_at ? <TimeCell iso={l.last_used_at} /> : "never"}
        </span>
      ),
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (l) => (
        <RowActions
          extra={
            d.show_own && !l.problem ? (
              <RevealSecret
                title={l.name}
                load={async () =>
                  secretParts(
                    (
                      await api<{ secret: Record<string, unknown> }>(
                        `${MY_LOGINS_URL}${l.id}/show/`,
                        { method: "POST" }
                      )
                    ).secret
                  )
                }
              />
            ) : undefined
          }
          onEdit={() => setOpen(l)}
          onDelete={() => setRemoving(l)}
          deleteLabel="Remove"
        />
      ),
    },
  ]
  const may = d.mode !== "off" && d.store_ready

  return (
    <SettingsCard
      title="My logins"
      description={`For the SSH terminal in ${me.active_tenant?.name ?? "this tenant"}. Only you can use them.`}
      layout="plain"
      footer={
        may ? (
          <Button size="sm" variant="outline" onClick={() => setOpen("new")}>
            <KeyRound className="h-3.5 w-3.5" /> Add login
          </Button>
        ) : d.mode === "off" ? (
          <span className="text-xs text-muted-foreground">
            Personal logins are switched off here.
          </span>
        ) : (
          <KeptBy label={false} />
        )
      }
    >
      <SimpleTable
        columns={columns}
        data={d.logins}
        getRowKey={(l) => l.id}
        empty="None yet."
      />
      {open && (
        <MyLoginDialog
          login={open === "new" ? null : open}
          keysOnly={d.mode === "keys"}
          onClose={() => setOpen(null)}
        />
      )}
      <AlertDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove {removing?.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              Its password or key is deleted. A terminal opened with it closes.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={remove.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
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
    </SettingsCard>
  )
}
