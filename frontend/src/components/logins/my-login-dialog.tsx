import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import type { ConnectHost } from "@/lib/connect-host"
import { MY_LOGINS_URL, refreshLogins } from "@/lib/logins"
import type { MyLogin, MyLoginKind, Named } from "@/lib/logins"
import { ProofCancelled, proven } from "@/lib/prove"
import { KeptBy } from "@/components/kept-by"
import {
  Field,
  FormFooter,
  FormRow,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { PickedChip } from "@/components/cells/id-multi-select"
import { DevicePicker } from "@/components/device-picker"
import { DeviceTypePicker } from "@/components/device-type-picker"
import { VMPicker } from "@/components/vm-picker"
import { MultiCombobox } from "@/components/ui/multi-combobox"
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

const ids = (rows: Named[]) => rows.map((r) => r.id)

/** Add a login of your own, or change one. Needs a name, a user name and the
 * password or key; the rest can wait. */
export function MyLoginDialog({
  login,
  keysOnly = false,
  machine,
  onClose,
  onDone,
}: {
  /** Null to add one. */
  login: MyLogin | null
  keysOnly?: boolean
  /** A new one is picked for this machine to begin with. */
  machine?: ConnectHost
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
  const [sites, setSites] = useState(login?.default_sites ?? [])
  const [roles, setRoles] = useState(login?.default_roles ?? [])
  const [types, setTypes] = useState(login?.default_device_types ?? [])
  const [tags, setTags] = useState(login?.default_tags ?? [])
  const here = machine
    ? [{ id: machine.id, name: machine.name, color: "" }]
    : []
  const [devices, setDevices] = useState(
    login?.default_devices ?? (machine?.kind === "device" ? here : [])
  )
  const [vms, setVms] = useState(
    login?.default_virtual_machines ??
      (machine?.kind === "virtualmachine" ? here : [])
  )
  useEffect(() => reset(), [reset])

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        name: name.trim(),
        kind,
        username: username.trim(),
        port: port.trim() === "" ? null : Number(port),
        default_site_ids: ids(sites),
        default_role_ids: ids(roles),
        default_device_type_ids: ids(types),
        default_tag_ids: ids(tags),
        default_device_ids: ids(devices),
        default_virtual_machine_ids: ids(vms),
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
      refreshLogins(qc)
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
    login && login.kind === kind ? "Leave empty to keep the saved value" : ""

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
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
              label="Username"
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
          <FormSection
            title="Use first on"
            info="The login offered first on these devices and VMs. If several match, this order counts: device or VM, last used, tag, device type, role, site."
          >
            <FormRow>
              <Searched
                kind="device"
                value={devices}
                onChange={setDevices}
                error={fieldErrors.default_device_ids}
              />
              <Searched
                kind="virtualmachine"
                value={vms}
                onChange={setVms}
                error={fieldErrors.default_virtual_machine_ids}
              />
            </FormRow>
            <FormRow>
              <Group
                what="tags"
                value={tags}
                onChange={setTags}
                error={fieldErrors.default_tag_ids}
              />
              <Group
                what="device-roles"
                value={roles}
                onChange={setRoles}
                error={fieldErrors.default_role_ids}
              />
            </FormRow>
            <FormRow>
              <Searched
                kind="devicetype"
                value={types}
                onChange={setTypes}
                error={fieldErrors.default_device_type_ids}
              />
              <Group
                what="sites"
                value={sites}
                onChange={setSites}
                error={fieldErrors.default_site_ids}
              />
            </FormRow>
          </FormSection>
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

const without = (rows: Named[], id: string) => rows.filter((r) => r.id !== id)

/** What was picked, under its picker. */
function Chosen({
  value,
  onChange,
  colored = false,
}: {
  value: Named[]
  onChange: (v: Named[]) => void
  colored?: boolean
}) {
  if (!value.length) return null
  return (
    <div className="flex flex-wrap gap-1">
      {value.map((o) => (
        <PickedChip
          key={o.id}
          option={{
            id: o.id,
            name: o.name,
            ...(colored ? { color: o.color || null } : {}),
          }}
          onRemove={() => onChange(without(value, o.id))}
        />
      ))}
    </div>
  )
}

const LONG = {
  device: { Picker: DevicePicker, label: "Devices" },
  virtualmachine: { Picker: VMPicker, label: "Virtual machines" },
  devicetype: { Picker: DeviceTypePicker, label: "Device types" },
}

/** The lists long enough for a search of their own. */
function Searched({
  kind,
  value,
  onChange,
  error,
}: {
  kind: keyof typeof LONG
  value: Named[]
  onChange: (v: Named[]) => void
  error?: string
}) {
  const { Picker, label } = LONG[kind]
  return (
    <div className="grid min-w-0 content-start gap-1.5">
      <Picker
        label={label}
        value={null}
        onChange={() => {}}
        excludeIds={value.map((o) => o.id)}
        onPickMany={(items) =>
          onChange([
            ...value,
            ...items.map((o) => ({ id: o.id, name: o.label, color: "" })),
          ])
        }
        error={error}
      />
      <Chosen value={value} onChange={onChange} />
    </div>
  )
}

function Group({
  what,
  value,
  onChange,
  error,
}: {
  what: keyof typeof WHAT
  value: Named[]
  onChange: (v: Named[]) => void
  error?: string
}) {
  const label = WHAT[what]
  const colored = what !== "sites"
  const q = useQuery({
    queryKey: [what, "picker"],
    queryFn: () =>
      apiAll<{ id: string | number; name: string; color?: string }>(
        `/api/${what}/${what === "tags" ? "" : "?picker=1"}`
      ),
  })
  const all = (q.data?.results ?? []).map((o) => ({
    id: String(o.id),
    name: o.name,
    color: o.color ?? "",
  }))
  return (
    <div className="grid min-w-0 content-start gap-1.5">
      <Field label={label} error={error}>
        <MultiCombobox
          options={all
            .filter((o) => !value.some((v) => v.id === o.id))
            .map((o) => ({
              value: o.id,
              label: o.name,
              ...(colored ? { color: o.color || null } : {}),
            }))}
          onAdd={(picked) => {
            const chosen = new Set(picked.map((p) => p.value))
            onChange([...value, ...all.filter((o) => chosen.has(o.id))])
          }}
          placeholder={`Pick ${label.toLowerCase()}`}
          searchPlaceholder={`Search ${label.toLowerCase()}…`}
          emptyText={`No ${label.toLowerCase()}.`}
          loading={q.isLoading}
        />
      </Field>
      <Chosen value={value} onChange={onChange} colored={colored} />
    </div>
  )
}
