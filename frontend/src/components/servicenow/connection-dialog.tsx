import { useState } from "react"
import { useNavigate } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { FileCode } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ServiceNowConnection } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  FormCheckbox,
  FormCombobox,
  FormFooter,
  FormSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { usePickerOptions } from "./use-picker-options"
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
 * on edit keeps the stored one, and a new address asks for the secret again.
 * Adding asks only for the sign-in, then opens the connection and tests it;
 * the schedule comes with the import setup, and editing shows it too. */
export function ServiceNowConnectionDialog({
  connection,
  onOpenChange,
}: {
  /** Present = edit; absent = create. */
  connection?: ServiceNowConnection
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const isEdit = !!connection
  const [name, setName] = useState(connection?.name ?? "")
  const [instance, setInstance] = useState(connection?.instance ?? "")
  const [kind, setKind] = useState<AuthKind>(connection?.auth_kind ?? "oauth")
  const [identity, setIdentity] = useState("")
  const [secret, setSecret] = useState("")
  const [verifySsl, setVerifySsl] = useState(connection?.verify_ssl ?? true)
  const [enabled, setEnabled] = useState(connection?.enabled ?? true)
  const [mode, setMode] = useState(connection?.sync_mode ?? "review")
  const [interval, setInterval] = useState(
    String(connection?.poll_interval_minutes ?? 60)
  )
  const [grace, setGrace] = useState(String(connection?.grace_days ?? 7))
  const [vrf, setVrf] = useState(connection?.vrf_id ?? null)
  const [vrfMode, setVrfMode] = useState(connection?.vrf_mode ?? "pinned")
  const vrfs = usePickerOptions("vrfs-picker", "/api/vrfs/?picker=1")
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
      }
      if (isEdit)
        Object.assign(body, {
          enabled,
          sync_mode: mode,
          poll_interval_minutes: Number(interval) || 60,
          grace_days: Number(grace) || 0,
          vrf_id: vrf,
          vrf_mode: vrfMode,
        })
      if (identity.trim()) body[auth.idField] = identity.trim()
      if (secret) body[auth.secretField] = secret
      return api<ServiceNowConnection>(
        isEdit
          ? `/api/servicenow-connections/${connection.id}/`
          : "/api/servicenow-connections/",
        { method: isEdit ? "PATCH" : "POST", body: JSON.stringify(body) }
      )
    },
    onSuccess: (saved) => {
      reset()
      toast.success(isEdit ? "Connection saved" : "Connection added")
      void qc.invalidateQueries({ queryKey: ["servicenow-connections"] })
      void qc.invalidateQueries({ queryKey: ["servicenow-connection"] })
      void qc.invalidateQueries({ queryKey: ["setup-checklist"] })
      onOpenChange(false)
      // A new connection opens with its test running.
      if (!isEdit)
        void nav({
          to: "/servicenow/$id",
          params: { id: saved.id },
          search: { test: 1 },
        })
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
          {isEdit && (
            <div className="mt-1 border-t border-border pt-3">
              <Section title="Schedule">
                <div className="grid gap-3 sm:grid-cols-3">
                  <FormSelect
                    label="Mode"
                    value={mode}
                    onChange={(v) =>
                      setMode(v === "auto" || v === "manual" ? v : "review")
                    }
                    options={[
                      { value: "review", label: "Review" },
                      { value: "auto", label: "Automatic" },
                      { value: "manual", label: "Manual" },
                    ]}
                    error={fieldErrors.sync_mode}
                  />
                  <FormText
                    label="Interval in minutes"
                    type="number"
                    value={interval}
                    onChange={setInterval}
                    disabled={mode === "manual"}
                    error={fieldErrors.poll_interval_minutes}
                  />
                  <FormText
                    label="Missing after days"
                    type="number"
                    value={grace}
                    onChange={setGrace}
                    error={fieldErrors.grace_days}
                  />
                  <FormCombobox
                    label="Address VRF"
                    value={vrf}
                    onChange={setVrf}
                    noneLabel="Global"
                    placeholder="Global"
                    options={vrfs}
                  />
                  <FormSelect
                    label="Address outside it"
                    value={vrfMode}
                    onChange={(v) =>
                      setVrfMode(v === "search" ? "search" : "pinned")
                    }
                    options={[
                      { value: "pinned", label: "Skip" },
                      { value: "search", label: "Look in other VRFs" },
                    ]}
                  />
                </div>
              </Section>
            </div>
          )}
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
