import { useEffect, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  SharedCredential,
  SharedCredentialKind,
  SharedCredentialMatches,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import type { Named } from "@/lib/logins"
import { ProofCancelled, proven } from "@/lib/prove"
import { KeptBy } from "@/components/kept-by"
import { Loading } from "@/components/loading"
import { Group, Searched } from "@/components/logins/host-fields"
import {
  SHARED_LOGINS_URL,
  sharedLoginMoved,
} from "@/components/logins/set-login"
import { QueryError } from "@/components/query-error"
import { SHARED_CREDENTIAL_KINDS as KINDS } from "@/components/columns/shared-credential-columns"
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
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  FormCheckbox,
  FormFooter,
  FormRow,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"

// One login for every host its scope matches, tried after a host's own login.
// The secret is write-only and lives in the secret store.

/** What a rule can ask of a host. */
type Lists = Record<
  "roles" | "device_types" | "platforms" | "sites" | "tags",
  Named[]
>
type Kinds = "both" | "devices" | "vms"
const HOST_KINDS = [
  { value: "both", label: "Devices and virtual machines" },
  { value: "devices", label: "Devices only" },
  { value: "vms", label: "Virtual machines only" },
]
const NO_LISTS: Lists = {
  roles: [],
  device_types: [],
  platforms: [],
  sites: [],
  tags: [],
}
const ids = (rows: Named[]) => rows.map((r) => r.id)
const named = (rows: { id: string; name: string; color?: string }[]) =>
  rows.map((r) => ({ id: r.id, name: r.name, color: r.color ?? "" }))

/** Add a shared login, or change one: the login, and its hosts. */
export function SharedLoginDialog({
  credential,
  open,
  onOpenChange,
}: {
  credential: SharedCredential | null
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const isEdit = !!credential
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [name, setName] = useState("")
  const [kind, setKind] = useState<SharedCredentialKind>("ssh_key")
  const [username, setUsername] = useState("")
  const [port, setPort] = useState("")
  const [password, setPassword] = useState("")
  const [privateKey, setPrivateKey] = useState("")
  const [passphrase, setPassphrase] = useState("")
  const [certificate, setCertificate] = useState("")
  const [weight, setWeight] = useState("100")
  const [enabled, setEnabled] = useState(true)
  const [fallThrough, setFallThrough] = useState(false)
  const [kinds, setKinds] = useState<Kinds>("both")
  const [allHosts, setAllHosts] = useState(false)
  const [lists, setLists] = useState<Lists>(NO_LISTS)
  const [devices, setDevices] = useState<Named[]>([])
  const [vms, setVms] = useState<Named[]>([])
  const [description, setDescription] = useState("")
  // The ones it was set on by hand, as far as one sees them.
  const byHand = useQuery({
    queryKey: ["shared-credentials", credential?.id, "hosts"],
    queryFn: () =>
      api<{ hosts: { kind: string; id: string; name: string }[] }>(
        `${SHARED_LOGINS_URL}${credential!.id}/hosts/`
      ),
    enabled: open && !!credential?.named_hosts,
    gcTime: 0,
  })
  const reading = byHand.isFetching || byHand.isError
  useEffect(() => {
    const hosts = byHand.data?.hosts
    if (!open || !hosts) return
    const of = (what: string) => named(hosts.filter((h) => h.kind === what))
    setDevices(of("device"))
    setVms(of("virtualmachine"))
  }, [open, byHand.data])

  useEffect(() => {
    if (!open) return
    reset()
    const c = credential
    setName(c?.name ?? "")
    setKind(c?.kind ?? "ssh_key")
    setUsername(c?.username ?? "")
    setPort(c?.port != null ? String(c.port) : "")
    setPassword("")
    setPrivateKey("")
    setPassphrase("")
    setCertificate("")
    setWeight(String(c?.weight ?? 100))
    setEnabled(c?.enabled ?? true)
    setFallThrough(c?.fall_through ?? false)
    setKinds(
      !c || c.applies_to_devices === c.applies_to_vms
        ? "both"
        : c.applies_to_devices
          ? "devices"
          : "vms"
    )
    setAllHosts(c?.all_hosts ?? false)
    setLists(
      c
        ? {
            roles: named(c.scope.roles),
            device_types: named(c.scope.device_types),
            platforms: named(c.scope.platforms),
            sites: named(c.scope.sites),
            tags: named(c.scope.tags),
          }
        : NO_LISTS
    )
    setDevices([])
    setVms([])
    setDescription(c?.description ?? "")
  }, [open, credential, reset])

  const scopeBody = {
    role_ids: ids(lists.roles),
    device_type_ids: ids(lists.device_types),
    platform_ids: ids(lists.platforms),
    site_ids: ids(lists.sites),
    tag_ids: ids(lists.tags),
    all_hosts: allHosts,
    applies_to_devices: kinds !== "vms",
    applies_to_vms: kinds !== "devices",
    device_ids: ids(devices),
    virtual_machine_ids: ids(vms),
  }
  const preview = useQuery({
    queryKey: ["shared-credentials", "preview", scopeBody],
    queryFn: () =>
      api<SharedCredentialMatches>(`${SHARED_LOGINS_URL}preview/`, {
        method: "POST",
        body: JSON.stringify(scopeBody),
      }),
    enabled: open,
    placeholderData: (prev) => prev,
  })

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        name: name.trim(),
        kind,
        username: username.trim(),
        port: port.trim() === "" ? null : Number(port),
        weight: weight.trim() === "" ? 100 : Number(weight),
        enabled,
        fall_through: fallThrough,
        description: description.trim(),
        ...scopeBody,
      }
      if (kind === "ssh_key" || kind === "winrm_cert") {
        if (privateKey) body.private_key = privateKey
        if (passphrase) body.passphrase = passphrase
        if (kind === "winrm_cert" && certificate) body.certificate = certificate
      } else if (password) body.password = password
      return proven(() =>
        api<SharedCredential>(
          isEdit ? `${SHARED_LOGINS_URL}${credential.id}/` : SHARED_LOGINS_URL,
          {
            method: isEdit ? "PATCH" : "POST",
            body: JSON.stringify(body),
          }
        )
      )
    },
    onSuccess: (c) => {
      sharedLoginMoved(qc)
      toast.success(isEdit ? `Updated ${c.name}` : `Created ${c.name}`)
      onOpenChange(false)
    },
    onError: (err) => {
      if (err instanceof ProofCancelled) return
      if (handleApiError(err) !== null) apiErrorToast(err)
    },
  })

  const set = (k: keyof Lists) => (v: Named[]) =>
    setLists((l) => ({ ...l, [k]: v }))
  // One list filled in makes a rule, and the empty ones then ask nothing.
  // Without any there is no rule, so an empty list is no host.
  const rule = Object.values(lists).some((l) => l.length > 0)
  const empty = rule ? "Any" : "None"
  const keep =
    isEdit && credential.secret_set ? "Leave empty to keep the saved value" : ""
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            {isEdit ? `Edit ${credential.name}` : "Add shared login"}
          </DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <FormRow>
            <FormText
              label="Name"
              required
              autoFocus={!isEdit}
              value={name}
              onChange={setName}
              error={fieldErrors.name}
            />
            <FormSelect
              label="Kind"
              value={kind}
              onChange={(v) => v && setKind(v as SharedCredentialKind)}
              options={KINDS}
              error={fieldErrors.kind}
            />
          </FormRow>
          <FormRow>
            <FormText
              label="Username"
              required={kind === "ssh_key" || kind === "ssh_password"}
              value={username}
              onChange={setUsername}
              error={fieldErrors.username}
            />
            <FormText
              label="Port"
              type="number"
              value={port}
              onChange={setPort}
              placeholder="22"
              error={fieldErrors.port}
            />
          </FormRow>
          {kind === "ssh_key" || kind === "winrm_cert" ? (
            <>
              {kind === "winrm_cert" && (
                <FormTextarea
                  label="Client certificate"
                  rows={4}
                  value={certificate}
                  onChange={setCertificate}
                  placeholder={keep || "-----BEGIN CERTIFICATE-----"}
                  error={fieldErrors.certificate}
                  info="For WinRM over HTTPS."
                />
              )}
              <FormTextarea
                label="Private key"
                rows={4}
                value={privateKey}
                onChange={setPrivateKey}
                placeholder={keep || "-----BEGIN OPENSSH PRIVATE KEY-----"}
                error={fieldErrors.private_key}
              />
              <FormText
                label="Passphrase"
                type="password"
                value={passphrase}
                onChange={setPassphrase}
                placeholder={keep}
                error={fieldErrors.passphrase}
              />
            </>
          ) : (
            <FormText
              label="Password"
              type="password"
              value={password}
              onChange={setPassword}
              placeholder={keep}
              error={fieldErrors.password}
            />
          )}
          <KeptBy
            store={credential?.secret_set ? credential.secret_provider : ""}
          />
          <FormSection
            title="Hosts"
            info="Used on the hosts you pick here, and on all hosts that match below."
          >
            {reading ? (
              byHand.isError ? (
                <QueryError error={byHand.error} />
              ) : (
                <Loading />
              )
            ) : (
              <FormRow>
                <Searched
                  kind="device"
                  value={devices}
                  onChange={setDevices}
                  placeholder="None"
                  error={fieldErrors.device_ids}
                />
                <Searched
                  kind="virtualmachine"
                  value={vms}
                  onChange={setVms}
                  placeholder="None"
                  error={fieldErrors.virtual_machine_ids}
                />
              </FormRow>
            )}
          </FormSection>
          <FormSection
            title="And all hosts that match"
            info="A host must match every list you fill in. In one list, any of the values is enough."
          >
            <FormCheckbox
              label="All hosts"
              checked={allHosts}
              onChange={setAllHosts}
            />
            {!allHosts && (
              <>
                <FormRow>
                  <Group
                    what="device-roles"
                    value={lists.roles}
                    onChange={set("roles")}
                    placeholder={empty}
                    error={fieldErrors.role_ids}
                  />
                  <Searched
                    kind="devicetype"
                    value={lists.device_types}
                    onChange={set("device_types")}
                    placeholder={empty}
                    error={fieldErrors.device_type_ids}
                  />
                </FormRow>
                <FormRow>
                  <Group
                    what="platforms"
                    value={lists.platforms}
                    onChange={set("platforms")}
                    placeholder={empty}
                    error={fieldErrors.platform_ids}
                  />
                  <Group
                    what="sites"
                    value={lists.sites}
                    onChange={set("sites")}
                    placeholder={empty}
                    error={fieldErrors.site_ids}
                  />
                </FormRow>
              </>
            )}
            <FormRow>
              {!allHosts && (
                <Group
                  what="tags"
                  value={lists.tags}
                  onChange={set("tags")}
                  placeholder={empty}
                  error={fieldErrors.tag_ids}
                />
              )}
              {(allHosts || rule) && (
                <FormSelect
                  label="Kind of host"
                  value={kinds}
                  onChange={(v) => v && setKinds(v as Kinds)}
                  options={HOST_KINDS}
                />
              )}
            </FormRow>
            <HostCount said={preview.data} />
          </FormSection>
          <FormRow>
            <FormText
              label="Weight"
              type="number"
              value={weight}
              onChange={setWeight}
              error={fieldErrors.weight}
              info="Lowest is tried first. With the same weight, the login with more lists filled in is tried first."
            />
            <div className="flex flex-col justify-center gap-2 sm:pt-5">
              <FormCheckbox
                label="Enabled"
                checked={enabled}
                onChange={setEnabled}
              />
              <FormCheckbox
                label="Try the next login if this one is refused"
                checked={fallThrough}
                onChange={setFallThrough}
                info="Several wrong logins can lock the account on the host. At most three logins are tried per host."
              />
            </div>
          </FormRow>
          <FormTextarea
            label="Description"
            value={description}
            onChange={setDescription}
            error={fieldErrors.description}
          />
          <FormFooter
            onCancel={() => onOpenChange(false)}
            submitting={save.isPending}
            disabled={reading}
            submitLabel={isEdit ? "Save" : "Create"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** On how many hosts it is used, and which. */
function HostCount({ said }: { said: SharedCredentialMatches | undefined }) {
  if (!said) return <p className="text-xs text-muted-foreground">Counting…</p>
  const { count, sample } = said
  if (!count)
    return (
      <p className="text-xs text-muted-foreground">
        Not used on any host yet. Choose hosts above, or All hosts.
      </p>
    )
  return (
    <div className="text-xs text-muted-foreground">
      Used on{" "}
      <Popover>
        <PopoverTrigger asChild>
          <button type="button" className="link font-medium">
            {count.toLocaleString()} host{count === 1 ? "" : "s"}
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-72 p-0">
          <ul className="max-h-64 divide-y divide-border overflow-y-auto text-sm">
            {sample.map((h) => (
              <li key={h.id} className="truncate px-3 py-1.5">
                <Link
                  to={
                    h.kind === "device"
                      ? "/devices/$id"
                      : "/virtual-machines/$id"
                  }
                  params={{ id: h.id }}
                  target="_blank"
                  className="link"
                >
                  {h.name}
                </Link>
              </li>
            ))}
            {count > sample.length && (
              <li className="px-3 py-1.5 text-muted-foreground">
                and {(count - sample.length).toLocaleString()} more
              </li>
            )}
          </ul>
        </PopoverContent>
      </Popover>
    </div>
  )
}

export function SharedLoginDelete({
  credential,
  onOpenChange,
  onDeleted,
}: {
  credential: SharedCredential | null
  onOpenChange: (o: boolean) => void
  onDeleted?: () => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () =>
      api<void>(`${SHARED_LOGINS_URL}${credential!.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success(`Deleted ${credential!.name}`)
      onOpenChange(false)
      onDeleted?.()
      void qc.invalidateQueries({ queryKey: ["shared-credentials"] })
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <AlertDialog open={!!credential} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {credential?.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            Hosts that used it try their own login or another shared login.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            writes="DELETE /api/monitoring/shared-credentials/{}/"
            variant="destructive"
            disabled={m.isPending}
            onClick={(e) => {
              e.preventDefault()
              m.mutate()
            }}
          >
            {m.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
