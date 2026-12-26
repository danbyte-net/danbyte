import { useState } from "react"
import { useNavigate } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { CatalystConnection } from "@/lib/api"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  FormCheckbox,
  FormFooter,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { Section } from "@/components/ui/section"
import { ScheduleFields, scheduleBody, scheduleOf } from "./schedule-fields"

/** Create or edit a Catalyst Center connection. The login is write-only:
 * blank on edit keeps the stored one, and a new address asks for the password
 * again. Adding asks only for the sign-in, then opens the connection and
 * tests it; the schedule comes with the import setup. */
export function CatalystConnectionDialog({
  connection,
  onOpenChange,
}: {
  /** Present = edit; absent = create. */
  connection?: CatalystConnection
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const isEdit = !!connection
  const [name, setName] = useState(connection?.name ?? "")
  const [address, setAddress] = useState(connection?.address ?? "")
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [verifySsl, setVerifySsl] = useState(connection?.verify_ssl ?? true)
  const [enabled, setEnabled] = useState(connection?.enabled ?? true)
  const [schedule, setSchedule] = useState(() => scheduleOf(connection))
  const passwordRequired =
    !isEdit || address.trim() !== connection.address || !!username.trim()

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        name: name.trim(),
        address: address.trim(),
        verify_ssl: verifySsl,
        ...(isEdit ? { enabled, ...scheduleBody(schedule) } : {}),
      }
      if (username.trim()) body.username = username.trim()
      if (password) body.password = password
      return api<CatalystConnection>(
        isEdit
          ? `/api/catalyst-connections/${connection.id}/`
          : "/api/catalyst-connections/",
        { method: isEdit ? "PATCH" : "POST", body: JSON.stringify(body) }
      )
    },
    onSuccess: (saved) => {
      reset()
      toast.success(isEdit ? "Connection saved" : "Connection added")
      for (const key of [
        "catalyst-connections",
        "catalyst-connection",
        "setup-checklist",
      ])
        void qc.invalidateQueries({ queryKey: [key] })
      onOpenChange(false)
      // A new connection opens with its test running.
      if (!isEdit)
        void nav({
          to: "/catalyst/$id",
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
    !!address.trim() &&
    (isEdit || !!username.trim()) &&
    (!passwordRequired || !!password)

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent size="2xl" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>
            {isEdit
              ? "Edit Catalyst Center connection"
              : "Add Catalyst Center connection"}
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
              placeholder="Campus"
              error={fieldErrors.name}
            />
            <FormText
              label="Address"
              value={address}
              onChange={setAddress}
              required
              mono
              placeholder="catalyst.example.com"
              error={fieldErrors.address}
            />
            <FormText
              label="Username"
              value={username}
              onChange={setUsername}
              required={!isEdit}
              mono
              autoComplete="off"
              placeholder={isEdit ? "Unchanged" : ""}
              error={fieldErrors.username}
            />
            <FormText
              label="Password"
              value={password}
              onChange={setPassword}
              type="password"
              required={passwordRequired}
              autoComplete="new-password"
              placeholder={passwordRequired ? "" : "Unchanged"}
              error={fieldErrors.password}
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
                <ScheduleFields
                  value={schedule}
                  onChange={setSchedule}
                  errors={fieldErrors}
                />
              </Section>
            </div>
          )}
          <FormFooter
            onCancel={() => onOpenChange(false)}
            submitting={save.isPending}
            submitLabel={isEdit ? "Save changes" : "Add connection"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
