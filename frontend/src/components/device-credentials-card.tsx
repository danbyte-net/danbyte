import { useEffect, useState } from "react"
import type { ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { toast } from "sonner"
import { Pencil, Plus, Trash2 } from "lucide-react"

import { api } from "@/lib/api"
import type { SharedCredential, SharedLoginReason } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import type { ConnectHost } from "@/lib/connect-host"
import {
  myLoginsQuery,
  pickHere,
  refreshLogins,
  useLoginsHere,
} from "@/lib/logins"
import type { LoginChoice, LoginsHere, MyLogin } from "@/lib/logins"
import { ProofCancelled, proven } from "@/lib/prove"
import { EmptyState } from "@/components/empty-state"
import { HostTerminal } from "@/components/host-connect-menu"
import { Loading } from "@/components/loading"
import { MyLoginDialog } from "@/components/logins/my-login-dialog"
import {
  SetLoginDialog,
  sharedLoginMoved,
  stopUsing,
  useCanSetLogin,
} from "@/components/logins/set-login"
import { QueryError } from "@/components/query-error"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { KeptBy } from "@/components/kept-by"
import { useMe } from "@/lib/use-me"
import { OutsideGate } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"
import { IconTip } from "@/components/icon-tip"
import { RevealSecret, secretParts } from "@/components/reveal-secret"
import { Badge } from "@/components/ui/badge"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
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
  FormCheckbox,
  FormFooter,
  FormRow,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"

interface DeviceCredential {
  id: string
  name: string
  kind:
    | "ssh_password"
    | "ssh_key"
    | "https_login"
    | "windows_login"
    | "proxmox"
    | "vmware"
    | "winrm_cert"
  username: string
  port: number | null
  secret_managed: boolean
  secret_provider: string
  secret_path: string
  secret_set: boolean
}

const KINDS = [
  { value: "ssh_password", label: "SSH password" },
  { value: "ssh_key", label: "SSH key" },
  { value: "https_login", label: "HTTPS login" },
  { value: "windows_login", label: "Windows login" },
  { value: "proxmox", label: "Proxmox API token" },
  { value: "vmware", label: "VMware login" },
  { value: "winrm_cert", label: "WinRM certificate" },
]
const KIND_LABEL: Record<string, string> = Object.fromEntries(
  KINDS.map((k) => [k.value, k.label])
)

/** One login on the tab, whoever's it is. */
interface Row {
  id: string
  /** What the terminal is asked for; "" when it can't be used there. */
  choice: string
  name: string
  kind: string
  username: string
  port: number | null
  problem?: string
  credential?: DeviceCredential
  shared?: boolean
  /** A shared one: what brings it here. */
  here?: SharedLoginReason[]
  rule?: LoginChoice["rule"]
}

const SHOWN = 5

const WHY: Record<Exclude<LoginsHere["why"], "">, string> = {
  picked: "picked for it",
  last: "used last",
  tag: "by tag",
  device_type: "by device type",
  role: "by role",
  site: "by site",
  only: "the only one",
}

const BY: Record<Exclude<SharedLoginReason["by"], "host" | "all">, string> = {
  role: "role",
  device_type: "device type",
  platform: "platform",
  site: "site",
  tag: "tag",
}

/** Why a shared login is used here, in a line. */
export function whyHere(why: SharedLoginReason[], noun: string): string {
  const rule = why.flatMap((w) =>
    w.by === "host" || w.by === "all" ? [] : [`${BY[w.by]} ${w.name}`]
  )
  const parts = [
    why.some((w) => w.by === "host") && `Set on this ${noun}`,
    why.some((w) => w.by === "all") && "For all hosts",
    rule.length > 0 && `By ${rule.join(", ")}`,
  ].filter((p): p is string => !!p)
  return parts
    .map((p, i) => (i ? p.charAt(0).toLowerCase() + p.slice(1) : p))
    .join(", and ")
}

/** What Connect offers and the lists don't say: a login one may use and not
 * look up in the list it is from. */
function withOffered(
  rows: Row[],
  here: LoginsHere | undefined,
  source: LoginChoice["source"]
): Row[] {
  const known = new Set(rows.map((r) => r.id))
  return [
    ...rows,
    ...(here?.logins ?? [])
      .filter((l) => l.source === source)
      .map((l) => ({
        id: l.choice.slice(source.length + 1),
        choice: l.choice,
        name: l.name,
        kind: l.kind,
        username: l.username,
        port: l.port === 22 ? null : l.port,
        problem: l.problem,
        rule: l.rule,
      }))
      .filter((r) => !known.has(r.id)),
  ]
}

/** A host's Logins tab: the ones kept on it, the shared ones that cover it,
 * and the reader's own. What each secret is, is never in a list; *Reveal*
 * (its own right) fetches one. */
export function DeviceCredentialsCard({ host }: { host: ConnectHost }) {
  const { canDo } = useMe()
  const canView = canDo("devicecredential", "view")
  const canAdd = canDo("devicecredential", "add")
  const canChange = canDo("devicecredential", "change")
  const canDelete = canDo("devicecredential", "delete")
  const canReveal = canDo("devicecredential", "reveal")
  const seesShared = canDo("sharedcredential", "view")
  const hostField = host.kind === "device" ? "device" : "virtual_machine"

  const [editing, setEditing] = useState<DeviceCredential | null>(null)
  const [adding, setAdding] = useState(false)
  const [deleting, setDeleting] = useState<DeviceCredential | null>(null)
  const [giving, setGiving] = useState(false)
  const [mine, setMine] = useState<MyLogin | "new" | null>(null)
  const [all, setAll] = useState(false)
  const [as, setAs] = useState<string | null>(null)

  const q = useQuery({
    queryKey: ["device-credentials", host.id],
    queryFn: () =>
      apiAll<DeviceCredential>(
        `/api/monitoring/device-credentials/?${hostField}=${host.id}`
      ),
    enabled: canView,
  })
  const sharedQ = useQuery({
    queryKey: ["shared-credentials", "covering", host.id],
    queryFn: () =>
      apiAll<SharedCredential>(
        `/api/monitoring/shared-credentials/?${hostField}=${host.id}`
      ),
    enabled: seesShared,
  })
  const hereQ = useLoginsHere(host)
  const here = hereQ.data

  const qc = useQueryClient()
  const pick = useMutation({
    mutationFn: (id: string | null) => pickHere(qc, host, id),
    onError: (err) => apiErrorToast(err),
  })
  const canSet = useCanSetLogin(host.kind)
  const mayGive = canSet && !!here?.may_give
  const stop = useMutation({
    mutationFn: (r: Row) => stopUsing(host.kind, host.id, r.id),
    onSuccess: (_, r) => {
      const others = r.here?.filter((w) => w.by !== "host") ?? []
      toast.success(
        others.length
          ? `${r.name} is still used here. ${whyHere(others, "")}.`
          : `${r.name} is no longer used here`
      )
    },
    onError: (err) => apiErrorToast(err),
    onSettled: () => sharedLoginMoved(qc),
  })
  // The whole login, as it is now: the tab has only what Connect shows.
  const edit = useMutation({
    mutationFn: (_id: string) =>
      qc.fetchQuery({ ...myLoginsQuery, staleTime: 0 }),
    onSuccess: (d, id) => setMine(d.logins.find((l) => l.id === id) ?? null),
    onError: (err) => apiErrorToast(err),
  })

  // The lists one may not read are not asked for here, but the Connect menu
  // shares their place in the cache and may have been refused one.
  const asked = [
    hereQ,
    ...(canView ? [q] : []),
    ...(seesShared ? [sharedQ] : []),
  ]
  if (asked.some((x) => x.isLoading)) return <Loading />
  const failed = asked.find((x) => x.error)?.error
  if (failed) return <QueryError error={failed} />

  const offered = new Set(here?.logins.map((l) => l.choice))
  const kept = withOffered(
    (q.data?.results ?? []).map((c) => ({
      ...c,
      choice: offered.has(`device:${c.id}`) ? `device:${c.id}` : "",
      problem: undefined,
      credential: c,
    })),
    here,
    "device"
  )
  const shared = withOffered(
    (sharedQ.data?.results ?? []).map((c) => ({
      id: c.id,
      choice: offered.has(`shared:${c.id}`) ? `shared:${c.id}` : "",
      name: c.name,
      kind: c.kind,
      username: c.username,
      port: c.port,
      shared: true,
      here: c.why ?? [],
    })),
    here,
    "shared"
  )
  const first = (r: Row) => (r.choice === here?.best ? 0 : r.rule ? 1 : 2)
  const own = withOffered([], here, "personal").sort(
    (a, b) => first(a) - first(b)
  )
  const ownShown = all ? own : own.slice(0, SHOWN)
  const noun = host.kind === "device" ? "device" : "virtual machine"

  const columns = (buttons: (r: Row) => ReactNode): SimpleColumn<Row>[] => [
    {
      id: "name",
      header: "Name",
      flex: true,
      cell: (r) => (
        <span className="block min-w-0">
          <span className="inline-flex max-w-full items-center gap-1.5">
            {r.shared ? (
              <Link to="/device-access" className="link truncate">
                {r.name}
              </Link>
            ) : (
              <span className="truncate font-medium">{r.name}</span>
            )}
            {r.credential && !r.credential.secret_managed && (
              <Badge variant="secondary">external</Badge>
            )}
            {r.problem && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span>
                    <Badge variant="warning">Can't be used</Badge>
                  </span>
                </TooltipTrigger>
                <TooltipContent>{r.problem}</TooltipContent>
              </Tooltip>
            )}
          </span>
          {!!r.here?.length && (
            <span className="block text-xs whitespace-normal text-muted-foreground">
              {whyHere(r.here, noun)}
            </span>
          )}
        </span>
      ),
    },
    {
      id: "username",
      header: "User name",
      className: "w-48 min-w-48 max-w-48 truncate",
      cell: (r) => (
        <span className="font-mono text-xs text-muted-foreground">
          {r.username || "-"}
          {r.username && r.port ? `:${r.port}` : ""}
        </span>
      ),
    },
    {
      id: "kind",
      header: "Kind",
      className: "w-36 min-w-36",
      cell: (r) => (
        <span className="text-xs">{KIND_LABEL[r.kind] ?? r.kind}</span>
      ),
    },
    {
      id: "connect",
      header: "In Connect",
      className: "w-48 min-w-48",
      cell: (r) =>
        r.choice && r.choice === here?.best && here.why ? (
          <span className="inline-flex items-center gap-1.5">
            <Badge variant="info">First</Badge>
            <span className="text-xs text-muted-foreground">
              {WHY[here.why]}
            </span>
          </span>
        ) : null,
    },
    {
      id: "actions",
      header: "",
      align: "right",
      className: "w-64 min-w-64",
      cell: (r) => (
        <div className="flex h-7 items-center justify-end gap-1">
          {buttons(r)}
          {here?.may_connect && r.choice && !r.problem && (
            <Button
              size="sm"
              variant="outline"
              className="h-7"
              onClick={() => setAs(r.choice)}
            >
              Connect
            </Button>
          )}
        </div>
      ),
    },
  ]

  return (
    <div className="space-y-6">
      {(canView || kept.length > 0) && (
        <Kind
          title={`This ${noun}`}
          line="Logins of this host only. Everyone who may connect can use them."
          rows={kept}
          columns={columns((r) => (
            <CredentialButtons
              credential={r.credential}
              canReveal={canReveal}
              onEdit={canChange ? setEditing : undefined}
              onDelete={canDelete ? setDeleting : undefined}
            />
          ))}
          action={
            canAdd && (
              <OutsideGate type="monitoring.devicecredential">
                <Button
                  writes="POST /api/monitoring/device-credentials/"
                  size="sm"
                  variant="outline"
                  onClick={() => setAdding(true)}
                >
                  <Plus className="h-3.5 w-3.5" /> Add login
                </Button>
              </OutsideGate>
            )
          }
        />
      )}
      {(seesShared || shared.length > 0) && (
        <Kind
          title="Shared"
          line="One login for many hosts."
          empty="None is used here yet."
          rows={shared}
          columns={columns((r) =>
            mayGive && r.here?.some((w) => w.by === "host") ? (
              <Button
                writes="POST /api/monitoring/shared-credentials/{}/hosts/"
                size="sm"
                variant="ghost"
                className="h-7 text-muted-foreground"
                disabled={stop.isPending}
                onClick={() => stop.mutate(r)}
              >
                Stop using here
              </Button>
            ) : null
          )}
          action={
            mayGive && (
              <Button
                writes="POST /api/monitoring/shared-credentials/{}/hosts/"
                size="sm"
                variant="outline"
                onClick={() => setGiving(true)}
              >
                <Plus className="h-3.5 w-3.5" /> Use a shared login
              </Button>
            )
          }
        />
      )}
      {here?.own && (
        <Kind
          title="Yours"
          line="Only you see and use these."
          rows={ownShown}
          columns={columns((r) => (
            <>
              {r.rule === "picked" ? (
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 text-muted-foreground"
                  disabled={pick.isPending}
                  onClick={() => pick.mutate(null)}
                >
                  Stop using here
                </Button>
              ) : (
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7"
                  disabled={pick.isPending}
                  onClick={() => pick.mutate(r.id)}
                >
                  Use here
                </Button>
              )}
              <IconTip label="Edit">
                <Button
                  size="icon"
                  variant="ghost"
                  className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  disabled={edit.isPending}
                  onClick={() => edit.mutate(r.id)}
                >
                  <Pencil className="h-3.5 w-3.5" />
                </Button>
              </IconTip>
            </>
          ))}
          action={
            here.may_save && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => setMine("new")}
              >
                <Plus className="h-3.5 w-3.5" /> Add login
              </Button>
            )
          }
          footer={
            own.length > SHOWN && (
              <Button
                size="sm"
                variant="ghost"
                className="h-7 text-xs text-muted-foreground"
                onClick={() => setAll(!all)}
              >
                {all ? "Show fewer" : `Show all ${own.length}`}
              </Button>
            )
          }
        />
      )}
      {!canView && !seesShared && !here?.own && !here?.logins.length && (
        <EmptyState title="No logins you can use here" />
      )}

      {(adding || editing) && (
        <CredentialForm
          deviceId={host.id}
          hostField={hostField}
          credential={editing}
          onClose={() => {
            setAdding(false)
            setEditing(null)
          }}
        />
      )}
      {giving && (
        <SetLoginDialog
          kind={host.kind}
          ids={[host.id]}
          name={host.name}
          except={shared
            .filter((r) => r.here?.some((w) => w.by === "host"))
            .map((r) => r.id)}
          onClose={() => setGiving(false)}
        />
      )}
      <DeleteDialog credential={deleting} onClose={() => setDeleting(null)} />
      {mine && (
        <MyLoginDialog
          login={mine === "new" ? null : mine}
          machine={host}
          keysOnly={here?.keys_only}
          onClose={() => setMine(null)}
        />
      )}
      {here?.may_connect && (
        <HostTerminal
          host={host}
          open={!!as}
          onOpenChange={(open) => !open && setAs(null)}
          as={as ?? undefined}
        />
      )}
    </div>
  )
}

/** One of the three kinds: whose they are in a line, then its rows. */
function Kind({
  title,
  line,
  empty = "None yet.",
  rows,
  columns,
  action,
  footer,
}: {
  title: string
  line: string
  empty?: string
  rows: Row[]
  columns: SimpleColumn<Row>[]
  action?: ReactNode
  footer?: ReactNode
}) {
  return (
    <section aria-label={title} className="space-y-2">
      <div className="flex min-h-8 items-center gap-2">
        <h3 className="text-sm font-semibold">{title}</h3>
        <span className="text-xs text-muted-foreground">
          {line}
          {rows.length === 0 && ` ${empty}`}
        </span>
        <span className="ml-auto">{action}</span>
      </div>
      {rows.length > 0 && (
        <SimpleTable columns={columns} data={rows} getRowKey={(r) => r.id} />
      )}
      {footer}
    </section>
  )
}

function CredentialButtons({
  credential: c,
  canReveal,
  onEdit,
  onDelete,
}: {
  credential?: DeviceCredential
  canReveal: boolean
  onEdit?: (c: DeviceCredential) => void
  onDelete?: (c: DeviceCredential) => void
}) {
  if (!c) return null
  return (
    <>
      {canReveal && c.secret_set && (
        <RevealSecret
          title={c.name}
          objectType="monitoring.devicecredential"
          writes="POST /api/monitoring/device-credentials/{}/reveal/"
          load={async () =>
            secretParts(
              (
                await api<{ secret: Record<string, unknown> }>(
                  `/api/monitoring/device-credentials/${c.id}/reveal/`,
                  { method: "POST" }
                )
              ).secret
            )
          }
        />
      )}
      {onEdit && (
        <IconTip label="Edit">
          <OutsideGate type="monitoring.devicecredential">
            <Button
              size="icon"
              variant="ghost"
              className="h-7 w-7 text-muted-foreground hover:text-foreground"
              onClick={() => onEdit(c)}
            >
              <Pencil className="h-3.5 w-3.5" />
            </Button>
          </OutsideGate>
        </IconTip>
      )}
      {onDelete && (
        <IconTip label="Delete">
          <OutsideGate type="monitoring.devicecredential">
            <Button
              size="icon"
              variant="ghost"
              className="h-7 w-7 text-muted-foreground hover:text-destructive"
              onClick={() => onDelete(c)}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </OutsideGate>
        </IconTip>
      )}
    </>
  )
}

function CredentialForm({
  deviceId,
  hostField,
  credential,
  onClose,
}: {
  deviceId: string
  hostField: "device" | "virtual_machine"
  credential: DeviceCredential | null
  onClose: () => void
}) {
  const isEdit = !!credential
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  // Only a deployment administrator points one at an external path; for
  // everybody else the line under the fields says where it is kept.
  const { canManageDeployment: canExternal } = useMe()

  const [name, setName] = useState("")
  const [kind, setKind] = useState<DeviceCredential["kind"]>("ssh_password")
  const [username, setUsername] = useState("")
  const [port, setPort] = useState("")
  const [managed, setManaged] = useState(true)
  const [password, setPassword] = useState("")
  const [privateKey, setPrivateKey] = useState("")
  const [passphrase, setPassphrase] = useState("")
  const [certificate, setCertificate] = useState("")
  const [provider, setProvider] = useState<"local" | "vault">("local")
  const [path, setPath] = useState("")

  useEffect(() => {
    setName(credential?.name ?? "")
    setKind(credential?.kind ?? "ssh_password")
    setUsername(credential?.username ?? "")
    setPort(credential?.port != null ? String(credential.port) : "")
    setManaged(credential?.secret_managed ?? true)
    setPassword("")
    setPrivateKey("")
    setPassphrase("")
    setCertificate("")
    setProvider((credential?.secret_provider as "local" | "vault") || "local")
    setPath(credential?.secret_path ?? "")
    reset()
  }, [credential, reset])

  const mutation = useMutation({
    mutationFn: () => {
      const payload: Record<string, unknown> = {
        [hostField]: deviceId,
        name: name.trim(),
        kind,
        username: username.trim(),
        port: port.trim() === "" ? null : Number(port),
        secret_managed: managed,
      }
      if (managed) {
        // Only send the fields relevant to the kind; blanks on edit keep the
        // stored secret untouched.
        if (kind === "ssh_key" || kind === "winrm_cert") {
          if (privateKey) payload.private_key = privateKey
          if (passphrase) payload.passphrase = passphrase
          if (kind === "winrm_cert" && certificate)
            payload.certificate = certificate
        } else if (password) {
          payload.password = password
        }
      } else {
        payload.secret_provider = provider
        payload.secret_path = path.trim()
      }
      const base = "/api/monitoring/device-credentials/"
      return isEdit
        ? // Sending a kept secret somewhere else asks who is there.
          proven(() =>
            api(`${base}${credential.id}/`, {
              method: "PATCH",
              body: JSON.stringify(payload),
            })
          )
        : api(base, { method: "POST", body: JSON.stringify(payload) })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["device-credentials", deviceId] })
      refreshLogins(qc)
      toast.success(isEdit ? "Credential updated" : "Credential added")
      onClose()
    },
    onError: (err) => {
      if (err instanceof ProofCancelled) return
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const secretHint = isEdit ? "Leave empty to keep the saved value" : undefined

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {isEdit ? `Edit ${credential.name}` : "Add login"}{" "}
          </DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            mutation.mutate()
          }}
          className="grid gap-4"
        >
          <FormText
            label="Name"
            required
            autoFocus={!isEdit}
            value={name}
            onChange={setName}
            placeholder="admin login"
            error={fieldErrors.name}
          />
          <FormRow>
            <FormSelect
              label="Kind"
              value={kind}
              onChange={(v) =>
                setKind((v as DeviceCredential["kind"]) ?? "ssh_password")
              }
              options={KINDS}
            />
            <FormText
              label="Username"
              required={kind === "ssh_key" || kind === "ssh_password"}
              value={username}
              onChange={setUsername}
              placeholder="netadmin"
              error={fieldErrors.username}
            />
          </FormRow>
          <FormRow>
            <FormText
              label="Port"
              type="number"
              value={port}
              onChange={setPort}
              placeholder={kind === "https_login" ? "443" : "22"}
              error={fieldErrors.port}
            />
            <div />
          </FormRow>

          <div className="grid gap-1">
            {canExternal && (
              <FormCheckbox
                label="Kept by Danbyte"
                checked={managed}
                onChange={setManaged}
                info="Off for a secret you already keep in the store yourself: Danbyte then reads it from the path you give."
              />
            )}
            <KeptBy
              label={!canExternal}
              managed={managed}
              store={credential?.secret_set ? credential.secret_provider : ""}
            />
          </div>

          {managed ? (
            kind === "ssh_key" || kind === "winrm_cert" ? (
              <>
                {kind === "winrm_cert" && (
                  <FormTextarea
                    label="Client certificate"
                    value={certificate}
                    onChange={setCertificate}
                    rows={4}
                    placeholder="-----BEGIN CERTIFICATE-----"
                    hint={secretHint}
                    error={fieldErrors.certificate}
                    info="For WinRM over HTTPS. The certificate must be mapped to a local account on the host; discovery reads only."
                  />
                )}
                <FormTextarea
                  label="Private key"
                  value={privateKey}
                  onChange={setPrivateKey}
                  rows={5}
                  placeholder={
                    kind === "winrm_cert"
                      ? "-----BEGIN PRIVATE KEY-----"
                      : "-----BEGIN OPENSSH PRIVATE KEY-----"
                  }
                  hint={secretHint}
                  error={fieldErrors.private_key}
                />
                <FormText
                  label="Passphrase"
                  type="password"
                  value={passphrase}
                  onChange={setPassphrase}
                  error={fieldErrors.passphrase}
                />
              </>
            ) : (
              <FormText
                label="Password"
                type="password"
                value={password}
                onChange={setPassword}
                hint={secretHint}
                error={fieldErrors.password}
              />
            )
          ) : !canExternal ? null : (
            <div className="space-y-2 rounded-md border border-border p-3">
              <FormRow>
                <FormSelect
                  label="Store"
                  value={provider}
                  onChange={(v) =>
                    setProvider((v as "local" | "vault") ?? "local")
                  }
                  options={[
                    { value: "local", label: "Local" },
                    { value: "vault", label: "Vault" },
                  ]}
                />
                <FormText
                  label="Path"
                  mono
                  value={path}
                  onChange={setPath}
                  placeholder="kv/data/team/ssh"
                  error={fieldErrors.secret_path}
                />
              </FormRow>
            </div>
          )}

          <FormFooter
            writes="POST /api/monitoring/device-credentials/"
            onCancel={onClose}
            submitting={mutation.isPending}
            submitLabel={isEdit ? "Save changes" : "Add login"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

function DeleteDialog({
  credential,
  onClose,
}: {
  credential: DeviceCredential | null
  onClose: () => void
}) {
  const qc = useQueryClient()
  const del = useMutation({
    mutationFn: () =>
      api(`/api/monitoring/device-credentials/${credential!.id}/`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["device-credentials"] })
      refreshLogins(qc)
      toast.success("Login deleted")
      onClose()
    },
    onError: (e) => apiErrorToast(e, "Could not delete the login"),
  })
  return (
    <AlertDialog
      open={credential != null}
      onOpenChange={(o) => !o && onClose()}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {credential?.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            The password or key is deleted from the secret store too. If it is
            in a store you manage yourself, it stays there.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            writes="DELETE /api/monitoring/device-credentials/{}/"
            onClick={(e) => {
              e.preventDefault()
              del.mutate()
            }}
            className="text-destructive-foreground bg-destructive hover:bg-destructive/90"
          >
            {del.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
