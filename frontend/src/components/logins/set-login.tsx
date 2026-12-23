import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { KeyRound, X } from "lucide-react"

import { api } from "@/lib/api"
import type { SharedCredential } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import type { ConnectHost } from "@/lib/connect-host"
import { proven, toastUnlessCancelled } from "@/lib/prove"
import { useMe } from "@/lib/use-me"
import { FormCombobox, FormFooter } from "@/components/forms"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

type Kind = ConnectHost["kind"]

const URL = "/api/monitoring/shared-credentials/"
const FIELD: Record<Kind, string> = {
  device: "device_ids",
  virtualmachine: "virtual_machine_ids",
}

/** The login and every machine it is sent to are the caller's to change. */
export function useCanSetLogin(kind: Kind): boolean {
  const { canDo } = useMe()
  return canDo("sharedcredential", "change") && canDo(kind, "change")
}

/** Gives a shared login to the selected machines, besides its scope. */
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

function SetLoginDialog({
  kind,
  ids,
  onClose,
  onDone,
}: {
  kind: Kind
  ids: string[]
  onClose: () => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  const [picked, setPicked] = useState<string | null>(null)
  const q = useQuery({
    queryKey: ["shared-credentials", "enabled"],
    queryFn: () => apiAll<SharedCredential>(`${URL}?enabled=1`),
  })
  const save = useMutation({
    mutationFn: () =>
      proven(() =>
        api<{ changed: number }>(`${URL}${picked}/hosts/`, {
          method: "POST",
          body: JSON.stringify({ [FIELD[kind]]: ids }),
        })
      ),
    onSuccess: ({ changed }) => {
      void qc.invalidateQueries({ queryKey: ["shared-credentials"] })
      void qc.invalidateQueries({ queryKey: ["login-choices"] })
      toast.success(
        changed
          ? `Login set on ${changed} host${changed === 1 ? "" : "s"}`
          : "These hosts already had this login"
      )
      onClose()
      onDone()
    },
    onError: toastUnlessCancelled,
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>
            Set login on {ids.length} host{ids.length === 1 ? "" : "s"}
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
            value={picked}
            onChange={setPicked}
            options={(q.data?.results ?? []).map((c) => ({
              value: c.id,
              label: c.username ? `${c.name} (${c.username})` : c.name,
            }))}
            placeholder={q.isLoading ? "Loading…" : "Pick a login"}
            emptyText="No shared logins yet."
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
            submitLabel="Set login"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** In the login's own dialog: the machines it was given one by one. */
export function NamedHosts({ credentialId }: { credentialId: string }) {
  const qc = useQueryClient()
  const key = ["shared-credentials", credentialId, "hosts"]
  const url = `${URL}${credentialId}/hosts/`
  const q = useQuery({
    queryKey: key,
    queryFn: () =>
      api<{ hosts: { kind: Kind; id: string; name: string }[] }>(url),
  })
  const take = useMutation({
    mutationFn: (h: { kind: Kind; id: string }) =>
      api(url, {
        method: "POST",
        body: JSON.stringify({ [FIELD[h.kind]]: [h.id], remove: true }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["shared-credentials"] })
      void qc.invalidateQueries({ queryKey: ["login-choices"] })
    },
    onError: (err) => apiErrorToast(err),
  })
  const hosts = q.data?.hosts ?? []
  if (!hosts.length) return null
  return (
    <div className="space-y-1.5">
      <span className="text-sm font-medium">Also set on</span>
      <ul className="max-h-40 divide-y divide-border overflow-y-auto rounded-md border border-border">
        {hosts.map((h) => (
          <li
            key={h.id}
            className="flex items-center gap-2 py-1 pr-1 pl-3 text-sm"
          >
            <span className="truncate">{h.name}</span>
            <Button
              writes="POST /api/monitoring/shared-credentials/{}/hosts/"
              type="button"
              size="icon"
              variant="ghost"
              className="ml-auto h-6 w-6"
              aria-label={`Remove the login from ${h.name}`}
              disabled={take.isPending}
              onClick={() => take.mutate(h)}
            >
              <X className="h-3 w-3" />
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}
