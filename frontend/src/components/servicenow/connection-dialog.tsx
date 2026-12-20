import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { FileCode } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ServiceNowConnection } from "@/lib/api"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  FormCheckbox,
  FormFooter,
  FormSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { ServiceNowSetupScriptDialog } from "./setup-script-dialog"

const AUTH = {
  oauth: {
    idField: "client_id",
    idLabel: "Client ID",
    secretField: "client_secret",
    secretLabel: "Client secret",
  },
  basic: {
    idField: "username",
    idLabel: "Username",
    secretField: "password",
    secretLabel: "Password",
  },
} as const

type AuthKind = keyof typeof AUTH

/** Create or edit a ServiceNow connection. The login is write-only: blank
 * on edit keeps the stored one, and a new address asks for the secret again. */
export function ServiceNowConnectionDialog({
  connection,
  onOpenChange,
}: {
  /** Present = edit; absent = create. */
  connection?: ServiceNowConnection
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const isEdit = !!connection
  const [name, setName] = useState(connection?.name ?? "")
  const [instance, setInstance] = useState(connection?.instance ?? "")
  const [kind, setKind] = useState<AuthKind>(connection?.auth_kind ?? "oauth")
  const [identity, setIdentity] = useState("")
  const [secret, setSecret] = useState("")
  const [verifySsl, setVerifySsl] = useState(connection?.verify_ssl ?? true)
  const [enabled, setEnabled] = useState(connection?.enabled ?? true)
  const [scripting, setScripting] = useState(false)
  const auth = AUTH[kind]

  const newLogin = !isEdit || kind !== connection.auth_kind
  const newAddress = isEdit && instance.trim() !== connection.instance
  const secretRequired = newLogin || newAddress

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        name: name.trim(),
        instance: instance.trim(),
        auth_kind: kind,
        verify_ssl: verifySsl,
        enabled,
      }
      if (identity.trim()) body[auth.idField] = identity.trim()
      if (secret) body[auth.secretField] = secret
      return api<ServiceNowConnection>(
        isEdit
          ? `/api/servicenow-connections/${connection.id}/`
          : "/api/servicenow-connections/",
        { method: isEdit ? "PATCH" : "POST", body: JSON.stringify(body) }
      )
    },
    onSuccess: () => {
      reset()
      toast.success(isEdit ? "Connection saved" : "Connection added")
      void qc.invalidateQueries({ queryKey: ["servicenow-connections"] })
      void qc.invalidateQueries({ queryKey: ["servicenow-connection"] })
      void qc.invalidateQueries({ queryKey: ["setup-checklist"] })
      onOpenChange(false)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const valid =
    !!name.trim() &&
    !!instance.trim() &&
    (!newLogin || !!identity.trim()) &&
    (!secretRequired || !!secret)

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle>
            {isEdit
              ? "Edit ServiceNow connection"
              : "Add ServiceNow connection"}
          </DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (valid && !save.isPending) save.mutate()
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <FormText
              label="Name"
              value={name}
              onChange={setName}
              required
              placeholder="Production"
              error={fieldErrors.name}
            />
            <FormText
              label="Instance"
              value={instance}
              onChange={setInstance}
              required
              mono
              placeholder="dev12345.service-now.com"
              error={fieldErrors.instance}
            />
            <FormSelect
              label="Sign-in"
              value={kind}
              onChange={(v) => {
                setKind(v === "basic" ? "basic" : "oauth")
                setIdentity("")
                setSecret("")
              }}
              options={[
                { value: "oauth", label: "OAuth client credentials" },
                { value: "basic", label: "Username and password" },
              ]}
              error={fieldErrors.auth_kind}
            />
            <div className="hidden sm:block" />
            <FormText
              label={auth.idLabel}
              value={identity}
              onChange={setIdentity}
              required={newLogin}
              mono
              autoComplete="off"
              placeholder={newLogin ? "" : "Unchanged"}
              error={fieldErrors[auth.idField]}
            />
            <FormText
              label={auth.secretLabel}
              value={secret}
              onChange={setSecret}
              type="password"
              required={secretRequired}
              autoComplete="new-password"
              placeholder={secretRequired ? "" : "Unchanged"}
              error={fieldErrors[auth.secretField]}
            />
            <FormCheckbox
              label="Verify TLS certificate"
              checked={verifySsl}
              onChange={setVerifySsl}
            />
            {isEdit && (
              <FormCheckbox
                label="Enabled"
                checked={enabled}
                onChange={setEnabled}
              />
            )}
          </div>
          <FormFooter
            onCancel={() => onOpenChange(false)}
            submitting={save.isPending}
            submitLabel={isEdit ? "Save changes" : "Add connection"}
            secondary={
              !isEdit && (
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setScripting(true)}
                >
                  <FileCode className="h-3.5 w-3.5" /> Setup script
                </Button>
              )
            }
          />
        </form>
        {scripting && (
          <ServiceNowSetupScriptDialog onOpenChange={setScripting} />
        )}
      </DialogContent>
    </Dialog>
  )
}
