import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { KeyRound } from "lucide-react"

import { api } from "@/lib/api"
import type { SharedCredential } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { ConnectHost } from "@/lib/connect-host"
import { proven, toastUnlessCancelled } from "@/lib/prove"
import { useMe } from "@/lib/use-me"
import { refreshLogins } from "@/lib/logins"
import { kindLabel } from "@/components/columns/shared-credential-columns"
import { FormCombobox, FormFooter } from "@/components/forms"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

type Kind = ConnectHost["kind"]

export const SHARED_LOGINS_URL = "/api/monitoring/shared-credentials/"
const FIELD: Record<Kind, string> = {
  device: "device_ids",
  virtualmachine: "virtual_machine_ids",
}

/** After a shared login was set somewhere, or is no longer used there. */
export function sharedLoginMoved(qc: QueryClient) {
  void qc.invalidateQueries({ queryKey: ["shared-credentials"] })
  refreshLogins(qc)
}

/** *Stop using here*, for a login that was set on the host by hand. */
export async function stopUsing(kind: Kind, hostId: string, loginId: string) {
  return api<{ changed: number }>(`${SHARED_LOGINS_URL}${loginId}/hosts/`, {
    method: "POST",
    body: JSON.stringify({ [FIELD[kind]]: [hostId], remove: true }),
  })
}

/** The login and every host it is sent to are the caller's to change. */
export function useCanSetLogin(kind: Kind): boolean {
  const { canDo } = useMe()
  return canDo("sharedcredential", "change") && canDo(kind, "change")
}

/** Sets a shared login on the selected hosts, besides its scope. */
export function SetLoginButton({
  kind,
  ids,
  onDone,
}: {
  kind: Kind
  ids: string[]
  onDone: () => void
}) {
  const can = useCanSetLogin(kind)
  const [open, setOpen] = useState(false)
  if (!can) return null
  return (
    <>
      <Button
        writes="POST /api/monitoring/shared-credentials/{}/hosts/"
        size="sm"
        variant="ghost"
        className="h-7 px-2"
        onClick={() => setOpen(true)}
      >
        <KeyRound className="mr-1 h-3 w-3" /> Set login
      </Button>
      {open && (
        <SetLoginDialog
          kind={kind}
          ids={ids}
          onClose={() => setOpen(false)}
          onDone={onDone}
        />
      )}
    </>
  )
}

/** Which shared login, for the selected hosts or for the one whose tab it is. */
export function SetLoginDialog({
  kind,
  ids,
  name,
  except = [],
  onClose,
  onDone,
}: {
  kind: Kind
  ids: string[]
  /** The host, when it is one. */
  name?: string
  /** Logins that are set there already. */
  except?: string[]
  onClose: () => void
  onDone?: () => void
}) {
  const qc = useQueryClient()
  const [picked, setPicked] = useState<string | null>(null)
  const q = useQuery({
    queryKey: ["shared-credentials", "enabled"],
    queryFn: () => apiAll<SharedCredential>(`${SHARED_LOGINS_URL}?enabled=1`),
  })
  const save = useMutation({
    mutationFn: () =>
      proven(() =>
        api<{ changed: number }>(`${SHARED_LOGINS_URL}${picked}/hosts/`, {
          method: "POST",
          body: JSON.stringify({ [FIELD[kind]]: ids }),
        })
      ),
    onSuccess: ({ changed }) => {
      sharedLoginMoved(qc)
      toast.success(
        changed
          ? `Login set on ${changed} host${changed === 1 ? "" : "s"}`
          : "These hosts already had this login"
      )
      onClose()
      onDone?.()
    },
    onError: toastUnlessCancelled,
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>
            {name
              ? `Use a shared login on ${name}`
              : `Set login on ${ids.length} host${ids.length === 1 ? "" : "s"}`}
          </DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (picked) save.mutate()
          }}
        >
          <FormCombobox
            label="Shared login"
            required
            value={picked}
            onChange={setPicked}
            options={(q.data?.results ?? [])
              .filter((c) => !except.includes(c.id))
              .map((c) => ({
                value: c.id,
                label: c.name,
                hint: [kindLabel(c.kind), c.username]
                  .filter(Boolean)
                  .join(" · "),
              }))}
            placeholder={q.isLoading ? "Loading…" : "Pick a login"}
            emptyText={
              q.data?.results.length
                ? "Every shared login is used here already."
                : "No shared logins yet. Add one in Device access."
            }
          />
          <p className="text-xs text-muted-foreground">
            Used by Discovery, and offered in the SSH terminal to users who may
            use it.
          </p>
          <FormFooter
            writes="POST /api/monitoring/shared-credentials/{}/hosts/"
            onCancel={onClose}
            submitting={save.isPending}
            disabled={!picked}
            submitLabel={name ? "Use login" : "Set login"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
