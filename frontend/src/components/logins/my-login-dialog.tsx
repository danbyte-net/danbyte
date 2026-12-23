import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { MY_LOGINS_KEY, MY_LOGINS_URL } from "@/lib/logins"
import type { MyLogin, MyLoginKind } from "@/lib/logins"
import { ProofCancelled, proven } from "@/lib/prove"
import { KeptBy } from "@/components/kept-by"
import {
  Field,
  FormFooter,
  FormRow,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { IdMultiSelect } from "@/components/cells/id-multi-select"
import type { IdOption } from "@/components/cells/id-multi-select"
import { SecretField } from "@/components/logins/secret-field"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

const KINDS = [
  { value: "ssh_password", label: "Password" },
  { value: "ssh_key", label: "SSH key" },
]

const ids = (rows: { id: string }[] | undefined) =>
  (rows ?? []).map((r) => r.id)

/** Add a login of your own, or change one. Needs a name, a user name and the
 * password or key; the rest can wait. */
export function MyLoginDialog({
  login,
  keysOnly = false,
  onClose,
  onDone,
}: {
  /** Null to add one. */
  login: MyLogin | null
  keysOnly?: boolean
  onClose: () => void
  onDone?: (login: MyLogin) => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [name, setName] = useState(login?.name ?? "")
  const [kind, setKind] = useState<MyLoginKind>(
    login?.kind ?? (keysOnly ? "ssh_key" : "ssh_password")
  )
  const [username, setUsername] = useState(login?.username ?? "")
  const [port, setPort] = useState(login?.port ? String(login.port) : "")
  const [password, setPassword] = useState("")
  const [privateKey, setPrivateKey] = useState("")
  const [passphrase, setPassphrase] = useState("")
  const [sites, setSites] = useState(ids(login?.default_sites))
  const [roles, setRoles] = useState(ids(login?.default_roles))
  const [tags, setTags] = useState(ids(login?.default_tags))
  useEffect(() => reset(), [reset])

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        name: name.trim(),
        kind,
        username: username.trim(),
        port: port.trim() === "" ? null : Number(port),
        default_site_ids: sites,
        default_role_ids: roles,
        default_tag_ids: tags,
      }
      if (kind === "ssh_password" && password) body.password = password
      if (kind === "ssh_key" && privateKey) {
        body.private_key = privateKey
        if (passphrase) body.passphrase = passphrase
      }
      return proven(() =>
        api<MyLogin>(login ? `${MY_LOGINS_URL}${login.id}/` : MY_LOGINS_URL, {
          method: login ? "PATCH" : "POST",
          body: JSON.stringify(body),
        })
      )
    },
    gcTime: 0,
    onSuccess: (saved) => {
      void qc.invalidateQueries({ queryKey: MY_LOGINS_KEY })
      void qc.invalidateQueries({ queryKey: ["login-choices"] })
      toast.success(`Saved ${saved.name}`)
      onDone?.(saved)
      onClose()
    },
    onError: (err) => {
      if (err instanceof ProofCancelled) return
      if (handleApiError(err) !== null) apiErrorToast(err)
    },
  })
  const keep =
    login && login.kind === kind ? "Leave empty to keep the saved one" : ""

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {login ? `Edit ${login.name}` : "Add login"}
          </DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-4"
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault()
            e.stopPropagation()
            reset()
            save.mutate()
          }}
        >
          <FormRow>
            <FormText
              label="Name"
              required
              autoFocus={!login}
              value={name}
              onChange={setName}
              placeholder="AD admin"
              autoComplete="off"
              error={fieldErrors.name}
            />
            <FormSelect
              label="Kind"
              value={kind}
              onChange={(v) => setKind(v as MyLoginKind)}
              options={keysOnly ? KINDS.slice(1) : KINDS}
              error={fieldErrors.kind}
            />
          </FormRow>
          <FormRow>
            <FormText
              label="User name"
              required
              mono
              value={username}
              onChange={setUsername}
              autoComplete="off"
              error={fieldErrors.username}
            />
            <FormText
              label="Port"
              inputMode="numeric"
              value={port}
              onChange={setPort}
              placeholder="22"
              error={fieldErrors.port}
            />
          </FormRow>
          {kind === "ssh_password" ? (
            <SecretField
              label="Password"
              value={password}
              onChange={setPassword}
              hint={keep}
              error={fieldErrors.password}
            />
          ) : (
            <>
              <FormTextarea
                label="Private key"
                rows={5}
                value={privateKey}
                onChange={setPrivateKey}
                hint={keep}
                placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                error={fieldErrors.private_key}
              />
              <SecretField
                label="Passphrase"
                value={passphrase}
                onChange={setPassphrase}
                error={fieldErrors.passphrase}
              />
            </>
          )}
          <KeptBy />
          <Field
            label="Offer first on machines"
            info="Connect picks this login first there. You can always pick another."
            group
            error={
              fieldErrors.default_site_ids ||
              fieldErrors.default_role_ids ||
              fieldErrors.default_tag_ids
            }
          >
            <div className="grid gap-2 sm:grid-cols-3">
              <Picker what="sites" value={sites} onChange={setSites} />
              <Picker what="device-roles" value={roles} onChange={setRoles} />
              <Picker what="tags" value={tags} onChange={setTags} />
            </div>
          </Field>
          <FormFooter
            onCancel={onClose}
            submitting={save.isPending}
            submitLabel="Save"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

const WHAT = {
  sites: "Sites",
  "device-roles": "Roles",
  tags: "Tags",
} as const

function Picker({
  what,
  value,
  onChange,
}: {
  what: keyof typeof WHAT
  value: string[]
  onChange: (v: string[]) => void
}) {
  const label = WHAT[what]
  const q = useQuery({
    queryKey: [what, "picker"],
    queryFn: () =>
      apiAll<{ id: string; name: string; color?: string }>(
        `/api/${what}/${what === "tags" ? "" : "?picker=1"}`
      ),
    select: (d): IdOption[] =>
      d.results.map((o) => ({
        id: o.id,
        name: o.name,
        ...(what === "sites" ? {} : { color: o.color || null }),
      })),
  })
  return (
    <div className="space-y-1">
      <span className="text-xs text-muted-foreground">{label}</span>
      <IdMultiSelect
        options={q.data ?? []}
        value={value}
        onChange={onChange}
        placeholder="None"
        searchPlaceholder={`Search ${label.toLowerCase()}…`}
      />
    </div>
  )
}
