import {
  PROFILE_KINDS,
  PROFILE_KIND_LABELS,
} from "@/components/discovery/profile-kinds"
import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import {
  AUTO_ACCEPT_INFO,
  AUTO_ACCEPT_LABELS,
  AUTO_ACCEPT_MEANS,
  AUTO_ACCEPT_OPTIONS,
  AUTO_MAP_INFO,
  AUTO_MAP_LABELS,
  AUTO_MAP_OPTIONS,
} from "@/components/discovery/auto-accept"
import type {
  AutoAccept,
  AutoMap,
  DiscoveryOutpost,
  DiscoveryPolicyScope,
  DiscoveryRunsOn,
  DiscoverySettings,
  DiscoveryProfileKind,
  InventoryProfile,
  SharedCredential,
  Site,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import {
  Field,
  FormCheckbox,
  FormCombobox,
  FormFooter,
  FormFromTo,
  FormRow,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Badge } from "@/components/ui/badge"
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
import { DevicePicker } from "@/components/device-picker"
import { VMPicker } from "@/components/vm-picker"
import { PrefixPicker } from "@/components/prefix-picker"
import { DeviceTypePicker } from "@/components/device-type-picker"
import { ObjectPicker } from "@/components/object-picker"
import type { ObjectPickerSpec } from "@/components/object-picker"

// Create or edit a discovery profile (#451 B2, B3): package inventory or a
// service scan, chosen when it is created. Saving a statement in
// "Authorisation" records you and now as who authorised the scope; changing
// the scope without one clears the authorisation, and an unauthorised
// profile never runs.

type Ref = { id: string; label: string }

/** The shared-credential kinds a profile can pin: their order, and the
 * group they are listed under in the picker. */
const PIN_KINDS: Partial<Record<string, [number, string]>> = {
  ssh_key: [0, "SSH key"],
  ssh_password: [1, "SSH password"],
  winrm_cert: [2, "WinRM certificate"],
}

/** The Credential picker's options: every kind a profile can pin, grouped
 * by kind in the order they are tried. */
export function pinOptions(
  creds: readonly { id: string; name: string; kind: string }[]
): { value: string; label: string; group: string }[] {
  return creds
    .filter((c) => PIN_KINDS[c.kind])
    .sort((a, b) => PIN_KINDS[a.kind]![0] - PIN_KINDS[b.kind]![0])
    .map((c) => ({ value: c.id, label: c.name, group: PIN_KINDS[c.kind]![1] }))
}
type ScopeKey =
  | "sites"
  | "prefixes"
  | "devices"
  | "virtual_machines"
  | "regions"
  | "vrfs"
  | "platforms"
  | "device_types"
  | "device_roles"
const ID_FIELD: Record<ScopeKey, string> = {
  sites: "site_ids",
  prefixes: "prefix_ids",
  devices: "device_ids",
  virtual_machines: "virtual_machine_ids",
  regions: "region_ids",
  vrfs: "vrf_ids",
  platforms: "platform_ids",
  device_types: "device_type_ids",
  device_roles: "device_role_ids",
}
const SCOPE_ERRORS = [...Object.values(ID_FIELD), "scope_global"]
const FIELD_KEY = Object.fromEntries(
  Object.entries(ID_FIELD).map(([k, v]) => [v, k as ScopeKey])
) as Record<string, ScopeKey>

/** A plain catalog's ObjectPicker preset, for the scope pickers that have
 *  none of their own (site, region, VRF, platform, device role). */
function CatalogPicker(props: {
  label: string
  noun: string
  path: string
  excludeIds: string[]
  onPickMany: (items: Ref[]) => void
}) {
  const { noun, path, ...rest } = props
  const spec = useMemo<ObjectPickerSpec<Site>>(
    () => ({
      noun,
      pickerEndpoint: `/api/${path}/?picker=1`,
      pickerQueryKey: [`${path}-picker`],
      detailEndpoint: (id) => `/api/${path}/${id}/`,
      detailQueryKey: (id) => [path, id],
      listEndpoint: `/api/${path}/`,
      searchHint: "Search name…",
      filters: [],
      columns: [{ header: "Name", cell: (s) => s.name }],
    }),
    [noun, path]
  )
  return (
    <ObjectPicker
      spec={spec}
      value={null}
      onChange={() => undefined}
      {...rest}
    />
  )
}

/** The pickers of the monitoring policy kinds, in the registry's order. */
const POLICY_KINDS: {
  key: ScopeKey
  label: string
  noun: string
  path: string
}[] = [
  { key: "regions", label: "Regions", noun: "region", path: "regions" },
  { key: "vrfs", label: "VRFs", noun: "VRF", path: "vrfs" },
  { key: "platforms", label: "Platforms", noun: "platform", path: "platforms" },
  {
    key: "device_roles",
    label: "Device roles",
    noun: "device role",
    path: "device-roles",
  },
]

export function policyScopeLabel(p: DiscoveryPolicyScope): string {
  return p.global ? "Global" : `${p.scope_label} · ${p.target?.name ?? "none"}`
}

function Chips({
  items,
  onRemove,
}: {
  items: Ref[]
  onRemove: (id: string) => void
}) {
  if (!items.length) return null
  return (
    <div className="flex flex-wrap gap-1">
      {items.map((i) => (
        <Badge key={i.id} variant="secondary" className="gap-1 pr-1">
          <span className="font-mono">{i.label}</span>
          <button
            type="button"
            className="rounded-sm text-muted-foreground hover:text-foreground"
            onClick={() => onRemove(i.id)}
            aria-label={`Remove ${i.label}`}
          >
            <X className="h-3 w-3" />
          </button>
        </Badge>
      ))}
    </div>
  )
}

function initialScope(p: InventoryProfile | null): Record<ScopeKey, Ref[]> {
  const map = (rows: { id: string; name: string }[] | undefined) =>
    (rows ?? []).map((r) => ({ id: r.id, label: r.name }))
  return {
    sites: map(p?.scope.sites),
    prefixes: map(p?.scope.prefixes),
    devices: map(p?.scope.devices),
    virtual_machines: map(p?.scope.virtual_machines),
    regions: map(p?.scope.regions),
    vrfs: map(p?.scope.vrfs),
    platforms: map(p?.scope.platforms),
    device_types: map(p?.scope.device_types),
    device_roles: map(p?.scope.device_roles),
  }
}

const ENGINE_OPTIONS = [
  { value: "builtin", label: "Built-in" },
  { value: "nmap", label: "nmap" },
]
const INTENSITY_OPTIONS = [0, 1, 2, 3, 4, 5].map((n) => ({
  value: String(n),
  label: n === 2 ? "2 (light)" : String(n),
}))
const TIMING_OPTIONS = [
  { value: "2", label: "Polite (-T2)" },
  { value: "3", label: "Normal (-T3)" },
  { value: "4", label: "Aggressive (-T4)" },
]

/** The Runs on picker's value for "each host's Outpost"; an Outpost is its
 *  id and the server is the empty value. */
const HOST_OUTPOST = "__host__"
/** The Accept automatically picker's value for the tenant's setting. */
const TENANT = "__tenant__"

const OUTPOST_STATE: Record<string, string> = {
  outpost_offline: "Offline",
  outpost_unsupported: "Cannot run this",
  no_outpost: "No Outpost",
}

/** Whether the picked Outpost can take this profile's work now. */
function OutpostState({
  outpost,
  kind,
  engine,
  named,
}: {
  outpost: DiscoveryOutpost
  kind: DiscoveryProfileKind
  engine: "builtin" | "nmap"
  /** Says which of the two it is about. */
  named: boolean
}) {
  const what = named ? `${PROFILE_KIND_LABELS[kind]}: ` : ""
  const can =
    kind === "service_scan" && engine === "nmap"
      ? outpost.can.nmap
      : outpost.can[kind]
  if (can.ok)
    return (
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="success">Ready</Badge>
        <span>
          {what}
          {outpost.agent_version ? `Agent ${outpost.agent_version}` : ""}
          {kind === "service_scan" && outpost.nmap_version
            ? `, nmap ${outpost.nmap_version}`
            : ""}
        </span>
      </div>
    )
  return (
    <div className="flex items-start gap-2 text-xs text-muted-foreground">
      <Badge variant="warning" className="whitespace-nowrap">
        {OUTPOST_STATE[can.status] ?? "Unavailable"}
      </Badge>
      <span>
        {what}
        {can.reason}
      </span>
    </div>
  )
}

/** "22, 80, 8000-8100" -> [22, 80, "8000-8100"]; the server validates. */
function parsePorts(text: string): (number | string)[] {
  return text
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) => (/^\d+$/.test(s) ? Number(s) : s))
}

export function ProfileDialog({
  open,
  onOpenChange,
  profile,
  onSaved,
  fromPolicy,
  addSoftware = false,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  /** The profile to change; null creates one. */
  profile: InventoryProfile | null
  onSaved?: (p: InventoryProfile) => void
  /** A new profile starts with this monitoring policy's scope, copied. */
  fromPolicy?: DiscoveryPolicyScope | null
  /** Opens with Installed software ticked as well. */
  addSoftware?: boolean
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const [enabled, setEnabled] = useState(false)
  const [scope, setScope] = useState<Record<ScopeKey, Ref[]>>(
    initialScope(null)
  )
  const [scopeGlobal, setScopeGlobal] = useState(false)
  /** Global waits for this confirm before it is ticked. */
  const [confirmGlobal, setConfirmGlobal] = useState(false)
  const [interval, setInterval] = useState("24")
  const [windowStart, setWindowStart] = useState("")
  const [windowEnd, setWindowEnd] = useState("")
  const [concurrency, setConcurrency] = useState("4")
  const [timeout, setTimeoutSecs] = useState("60")
  const [authorisation, setAuthorisation] = useState("")
  /** Sign the same statement again: a wider setting asks for that. */
  const [again, setAgain] = useState(false)
  const [accept, setAccept] = useState<AutoAccept | "">("")
  const [map, setMap] = useState<AutoMap | "">("")
  const [follow, setFollow] = useState(false)
  const [publicAddress, setPublicAddress] = useState(false)
  const [sharedId, setSharedId] = useState<string | null>(null)
  /** Null until somebody ticks: then the default counts. */
  const [ticked, setTicked] = useState<DiscoveryProfileKind[] | null>(null)
  const [ports, setPorts] = useState("")
  const [rate, setRate] = useState("20")
  const [engine, setEngine] = useState<"builtin" | "nmap">("builtin")
  const [intensity, setIntensity] = useState("2")
  const [timing, setTiming] = useState("3")
  const [runsOn, setRunsOn] = useState<DiscoveryRunsOn>("server")
  const [outpostId, setOutpostId] = useState<string | null>(null)
  const outposts = useQuery({
    queryKey: ["discovery", "outposts"],
    queryFn: () =>
      api<{ results: DiscoveryOutpost[] }>("/api/discovery/outposts/"),
    enabled: open,
  })
  const picked =
    runsOn === "outpost"
      ? (outposts.data?.results.find((o) => o.id === outpostId) ??
        (profile?.outpost?.id === outpostId ? profile.outpost : null))
      : null
  const { canDo } = useMe()
  const settings = useQuery({
    queryKey: ["discovery", "settings"],
    queryFn: () => api<DiscoverySettings>("/api/discovery/settings/"),
    enabled: open,
  }).data
  const nmapOn = !!settings?.nmap.enabled
  // A new profile does both when the tenant has a login to sign in with.
  const kinds =
    ticked ??
    PROFILE_KINDS.map((k) => k.value).filter(
      (k) => k === "service_scan" || !!settings?.logins
    )
  const scan = kinds.includes("service_scan")
  const reads = kinds.includes("inventory")
  const gains =
    !!profile &&
    (kinds.some((k) => !profile.kinds.includes(k)) ||
      (publicAddress && runsOn === "server" && !profile.use_public_address))
  const shared = useQuery({
    queryKey: ["shared-credentials", "discovery"],
    queryFn: () =>
      apiAll<SharedCredential>("/api/monitoring/shared-credentials/?enabled=1"),
    enabled: open && canDo("sharedcredential", "view"),
    select: (d) => pinOptions(d.results),
  })

  useEffect(() => {
    if (!open) return
    reset()
    setName(profile?.name ?? "")
    setDescription(profile?.description ?? "")
    setEnabled(profile?.enabled ?? false)
    setScope(initialScope(profile))
    setScopeGlobal(profile?.scope_global ?? false)
    setInterval(String(profile?.interval_hours ?? 24))
    setWindowStart(profile?.window_start?.slice(0, 5) ?? "")
    setWindowEnd(profile?.window_end?.slice(0, 5) ?? "")
    setConcurrency(String(profile?.max_concurrency ?? 4))
    setTimeoutSecs(String(profile?.timeout_seconds ?? 60))
    setAuthorisation(profile?.authorisation ?? "")
    setAgain(false)
    setAccept(profile?.auto_accept ?? "")
    setMap(profile?.auto_map ?? "")
    setSharedId(profile?.shared_credential_id ?? null)
    setTicked(
      profile
        ? addSoftware
          ? PROFILE_KINDS.map((k) => k.value)
          : profile.kinds
        : null
    )
    setPorts((profile?.ports ?? []).join(", "))
    setRate(String(profile?.connects_per_second ?? 20))
    setEngine(profile?.scan_engine ?? "builtin")
    setIntensity(String(profile?.nmap_version_intensity ?? 2))
    setTiming(String(profile?.nmap_timing ?? 3))
    setRunsOn(profile?.runs_on ?? "server")
    setFollow(profile?.follow_neighbours ?? false)
    setPublicAddress(profile?.use_public_address ?? false)
    setOutpostId(profile?.outpost_id ?? null)
    if (!profile && fromPolicy) copyPolicy(fromPolicy)
    // copyPolicy only reads its argument and the setters.
  }, [open, profile, reset, fromPolicy, addSoftware])

  const policies = useQuery({
    queryKey: ["discovery", "policy-scopes"],
    queryFn: () =>
      api<{ results: DiscoveryPolicyScope[] }>("/api/discovery/policy-scopes/"),
    enabled: open,
  })

  /** Copy a monitoring policy's scope into this profile's own. A copy, not
   *  a link: the policy changing later never widens what this scans. */
  function copyPolicy(p: DiscoveryPolicyScope) {
    if (!p.copyable) {
      toast.error(p.reason || "Nothing to copy.")
      return
    }
    if (p.global) {
      setConfirmGlobal(true)
    } else if (p.field && p.target) {
      const key = FIELD_KEY[p.field]
      const item = { id: p.target.id, label: p.target.name }
      setScope((s) =>
        s[key].some((x) => x.id === item.id)
          ? s
          : { ...s, [key]: [...s[key], item] }
      )
    }
    if (p.filters)
      toast.info("Scope copied", {
        description:
          "The policy's filters and IP target are not part of a profile's scope.",
      })
  }

  const add = (key: ScopeKey) => (items: Ref[]) =>
    setScope((s) => ({
      ...s,
      [key]: [
        ...s[key],
        ...items.filter((i) => !s[key].some((x) => x.id === i.id)),
      ],
    }))
  const remove = (key: ScopeKey) => (id: string) =>
    setScope((s) => ({ ...s, [key]: s[key].filter((x) => x.id !== id) }))
  const ids = (key: ScopeKey) => scope[key].map((i) => i.id)

  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        name,
        description,
        enabled,
        interval_hours: Number(interval),
        window_start: windowStart || null,
        window_end: windowEnd || null,
        max_concurrency: Number(concurrency),
        runs_on: runsOn,
        follow_neighbours: follow,
        use_public_address: publicAddress && runsOn === "server",
        auto_accept: accept,
        auto_map: map,
        outpost_id: runsOn === "outpost" ? outpostId : null,
      }
      body.kinds = kinds
      if (scan) {
        body.ports = parsePorts(ports)
        body.connects_per_second = Number(rate)
        body.scan_engine = engine
        if (engine === "nmap") {
          body.nmap_version_intensity = Number(intensity)
          body.nmap_timing = Number(timing)
        }
      }
      if (reads) {
        body.timeout_seconds = Number(timeout)
        body.shared_credential_id = sharedId
      }
      for (const k of Object.keys(ID_FIELD) as ScopeKey[])
        body[ID_FIELD[k]] = ids(k)
      body.scope_global = scopeGlobal
      if (scopeGlobal && !profile?.scope_global) body.confirm_global = true
      // Only a new or changed statement re-records the authoriser.
      if (!profile || again || authorisation.trim() !== profile.authorisation)
        body.authorisation = authorisation
      return api<InventoryProfile>(
        profile
          ? `/api/discovery/profiles/${profile.id}/`
          : "/api/discovery/profiles/",
        { method: profile ? "PATCH" : "POST", body: JSON.stringify(body) }
      )
    },
    onSuccess: (p) => {
      toast.success(profile ? "Profile saved" : "Profile created")
      qc.invalidateQueries({ queryKey: ["discovery", "profiles"] })
      qc.setQueryData(["discovery", "profile", p.id], p)
      onOpenChange(false)
      onSaved?.(p)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg !== null) apiErrorToast(err)
    },
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            {profile ? `Edit ${profile.name}` : "New discovery profile"}
          </DialogTitle>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <FormText
            label="Name"
            value={name}
            onChange={setName}
            required
            error={fieldErrors.name}
            autoFocus
          />
          <Field
            label="What it does"
            group
            error={fieldErrors.kinds ?? fieldErrors.kind}
          >
            <div className="grid gap-2">
              {PROFILE_KINDS.map((k) => (
                <FormCheckbox
                  key={k.value}
                  label={k.label}
                  hint={k.does}
                  checked={kinds.includes(k.value)}
                  onChange={(on) =>
                    setTicked(
                      PROFILE_KINDS.map((x) => x.value).filter((x) =>
                        x === k.value ? on : kinds.includes(x)
                      )
                    )
                  }
                />
              ))}
            </div>
          </Field>
          <FormTextarea
            label="Description"
            value={description}
            onChange={setDescription}
            error={fieldErrors.description}
          />
          <FormCheckbox
            label="Enabled"
            checked={enabled}
            onChange={setEnabled}
          />
          <div className="space-y-1.5">
            <FormCombobox
              label="Runs on"
              value={
                runsOn === "server"
                  ? null
                  : runsOn === "host"
                    ? HOST_OUTPOST
                    : outpostId
              }
              onChange={(v) => {
                if (!v) setRunsOn("server")
                else if (v === HOST_OUTPOST) setRunsOn("host")
                else {
                  setRunsOn("outpost")
                  setOutpostId(v)
                }
              }}
              noneLabel="Server"
              searchPlaceholder="Search Outposts…"
              options={[
                { value: HOST_OUTPOST, label: "The host's Outpost" },
                ...(outposts.data?.results ?? []).map((o) => ({
                  value: o.id,
                  label: o.name,
                  group: "Outposts",
                })),
                // Keep the saved one when the list does not carry it.
                ...(profile?.outpost &&
                !(outposts.data?.results ?? []).some(
                  (o) => o.id === profile.outpost!.id
                )
                  ? [
                      {
                        value: profile.outpost.id,
                        label: profile.outpost.name,
                        group: "Outposts",
                      },
                    ]
                  : []),
              ]}
              error={fieldErrors.runs_on || fieldErrors.outpost_id}
              info="Server reads from the Danbyte workers. An Outpost reads from its own network, for hosts the server cannot reach. The host's Outpost follows the monitoring engine bindings. A host whose Outpost is offline or runs an older agent is left alone and says why; it is never read from the server instead."
            />
            {picked && (
              <div className="space-y-1">
                {kinds.map((k) => (
                  <OutpostState
                    key={k}
                    outpost={picked}
                    kind={k}
                    engine={engine}
                    named={kinds.length > 1}
                  />
                ))}
              </div>
            )}
          </div>
          <FormCheckbox
            label="Use the public address"
            checked={publicAddress && runsOn === "server"}
            onChange={setPublicAddress}
            disabled={runsOn !== "server"}
            hint={
              runsOn === "server"
                ? undefined
                : "Only when it runs on the server. An Outpost uses the private address."
            }
            info="For a machine with a private address and a static 1:1 NAT rule, such as a cloud VM: it is reached at the public address of that rule. Accept its SSH host key for the public address first. Turning it on needs a new authorisation."
          />

          <Field
            label="Scope"
            group
            info={[
              scan &&
                "Open ports: every IPAM address in a named prefix, of a named site, or of a named device or VM, and every address a monitoring policy on a named region, VRF, platform, device type or role would cover.",
              reads &&
                "Installed software: every device and VM that is named, sits at a named site, or has its primary address in a named prefix, and those a monitoring policy on a named region, VRF, platform, device type or role would cover.",
              "Exempt hosts, deny subnets and open maintenance events are always left out.",
            ]
              .filter(Boolean)
              .join(" ")}
          >
            <div className="space-y-3">
              <FormCombobox
                label="Use a monitoring policy's scope"
                value={null}
                onChange={(id) => {
                  const p = policies.data?.results.find((x) => x.id === id)
                  if (p) copyPolicy(p)
                }}
                noneLabel="Pick a policy"
                searchPlaceholder="Search policies…"
                options={(policies.data?.results ?? []).map((p) => ({
                  value: p.id,
                  label: policyScopeLabel(p),
                }))}
                info="Copies the policy's scope into this profile once. It is not a link: editing the policy later never changes what this profile scans, because a wider scope needs a new authorisation."
              />
              <FormCheckbox
                label="Everything in this tenant"
                checked={scopeGlobal}
                onChange={(v) =>
                  v ? setConfirmGlobal(true) : setScopeGlobal(false)
                }
                info="Every device, VM and address in the tenant. Never implied by an empty scope; saving asks once more."
              />
              <div className="space-y-1">
                <CatalogPicker
                  label="Sites"
                  noun="site"
                  path="sites"
                  excludeIds={ids("sites")}
                  onPickMany={add("sites")}
                />
                <Chips items={scope.sites} onRemove={remove("sites")} />
              </div>
              <div className="space-y-1">
                <PrefixPicker
                  label="Prefixes"
                  value={null}
                  onChange={() => undefined}
                  excludeIds={ids("prefixes")}
                  onPickMany={add("prefixes")}
                />
                <Chips items={scope.prefixes} onRemove={remove("prefixes")} />
              </div>
              <div className="space-y-1">
                <DevicePicker
                  label="Devices"
                  value={null}
                  onChange={() => undefined}
                  excludeIds={ids("devices")}
                  onPickMany={add("devices")}
                />
                <Chips items={scope.devices} onRemove={remove("devices")} />
              </div>
              <div className="space-y-1">
                <VMPicker
                  label="Virtual machines"
                  value={null}
                  onChange={() => undefined}
                  excludeIds={ids("virtual_machines")}
                  onPickMany={add("virtual_machines")}
                />
                <Chips
                  items={scope.virtual_machines}
                  onRemove={remove("virtual_machines")}
                />
              </div>
              {POLICY_KINDS.map((k) => (
                <div key={k.key} className="space-y-1">
                  <CatalogPicker
                    label={k.label}
                    noun={k.noun}
                    path={k.path}
                    excludeIds={ids(k.key)}
                    onPickMany={add(k.key)}
                  />
                  <Chips items={scope[k.key]} onRemove={remove(k.key)} />
                </div>
              ))}
              <div className="space-y-1">
                <DeviceTypePicker
                  label="Device types"
                  value={null}
                  onChange={() => undefined}
                  excludeIds={ids("device_types")}
                  onPickMany={add("device_types")}
                />
                <Chips
                  items={scope.device_types}
                  onRemove={remove("device_types")}
                />
              </div>
              {SCOPE_ERRORS.some((f) => fieldErrors[f]) && (
                <p className="text-xs text-destructive">
                  {SCOPE_ERRORS.map((f) => fieldErrors[f])
                    .filter(Boolean)
                    .join(" ")}
                </p>
              )}
            </div>
          </Field>

          <FormRow>
            <FormText
              label="Every"
              type="number"
              min={0}
              value={interval}
              onChange={setInterval}
              hint="hours"
              info="Hours between scheduled runs. 0 runs only when someone presses Run now."
              error={fieldErrors.interval_hours}
            />
            <FormFromTo
              kind="time"
              overnight
              fromLabel="Window from"
              toLabel="Window to"
              from={windowStart}
              to={windowEnd}
              onChange={(from, to) => {
                setWindowStart(from)
                setWindowEnd(to)
              }}
              fromError={fieldErrors.window_start}
              toError={fieldErrors.window_end}
              fromInfo="Runs start only inside this daily window, server time. Leave both empty for any time."
            />
          </FormRow>
          {scan && (
            <FormRow>
              <FormText
                label="Ports"
                value={ports}
                onChange={setPorts}
                placeholder="Default list"
                error={fieldErrors.ports}
                info="Ports and ranges, comma separated: 22, 80, 8000-8100. Empty scans the default list of about 40 common ports. At most 1,024."
              />
              <FormText
                label="Connects per second"
                type="number"
                min={1}
                max={profile?.rate_cap}
                value={rate}
                onChange={setRate}
                error={fieldErrors.connects_per_second}
                info="New TCP connections per second across the whole run. The deployment caps it."
              />
            </FormRow>
          )}
          {scan && (
            <FormRow>
              <FormSelect
                label="Engine"
                value={engine}
                onChange={(v) => setEngine(v === "nmap" ? "nmap" : "builtin")}
                options={ENGINE_OPTIONS.filter(
                  (o) => o.value === "builtin" || nmapOn || engine === "nmap"
                )}
                error={fieldErrors.scan_engine}
                info="Built-in needs nothing installed. nmap recognises more services and versions; it is offered once a tenant admin switches it on under Settings → Monitoring → Discovery."
              />
              {engine === "nmap" && (
                <FormSelect
                  label="Version probes"
                  value={intensity}
                  onChange={(v) => setIntensity(v ?? "2")}
                  options={INTENSITY_OPTIONS}
                  error={fieldErrors.nmap_version_intensity}
                  info="nmap --version-intensity: how many service probes it tries per port. Higher finds more and sends more."
                />
              )}
              {engine === "nmap" && (
                <FormSelect
                  label="Timing"
                  value={timing}
                  onChange={(v) => setTiming(v ?? "3")}
                  options={TIMING_OPTIONS}
                  error={fieldErrors.nmap_timing}
                  info="nmap's timing template. The connects-per-second cap applies as --max-rate either way."
                />
              )}
            </FormRow>
          )}
          <FormRow>
            <FormText
              label="Hosts at once"
              type="number"
              min={1}
              max={16}
              value={concurrency}
              onChange={setConcurrency}
              error={fieldErrors.max_concurrency}
            />
            {reads && (
              <FormText
                label="Per-host timeout"
                type="number"
                min={10}
                max={600}
                value={timeout}
                onChange={setTimeoutSecs}
                hint="seconds"
                error={fieldErrors.timeout_seconds}
              />
            )}
          </FormRow>

          {reads && (
            <FormCombobox
              label="Credential"
              value={sharedId}
              onChange={setSharedId}
              noneLabel="Host's own, then matching shared"
              options={[
                ...(shared.data ?? []),
                // Keep a pinned one the list does not carry (disabled since).
                ...(profile?.shared_credential &&
                !(shared.data ?? []).some(
                  (c) => c.value === profile.shared_credential!.id
                )
                  ? pinOptions([profile.shared_credential])
                  : []),
              ]}
              error={fieldErrors.shared_credential_id}
              info="Tried on every host after the host's own login, before the other shared logins."
            />
          )}
          <FormSelect
            label="Accept automatically"
            value={accept || TENANT}
            onChange={(v) =>
              setAccept(!v || v === TENANT ? "" : (v as AutoAccept))
            }
            options={[
              {
                value: TENANT,
                label: settings?.auto_accept
                  ? `As the tenant: ${AUTO_ACCEPT_LABELS[settings.auto_accept]}`
                  : "As the tenant",
              },
              ...AUTO_ACCEPT_OPTIONS,
            ]}
            hint={AUTO_ACCEPT_MEANS[accept || (settings?.auto_accept ?? "off")]}
            error={fieldErrors.auto_accept}
            info={`${AUTO_ACCEPT_INFO} It uses the rights of the user who authorised the profile. Accepting more needs a new authorisation.`}
          />
          {(accept || (settings?.auto_accept ?? "off")) !== "off" && (
            <FormSelect
              label="Map software to its product"
              value={map || TENANT}
              onChange={(v) => setMap(!v || v === TENANT ? "" : (v as AutoMap))}
              options={[
                {
                  value: TENANT,
                  label: settings?.auto_map
                    ? `As the tenant: ${AUTO_MAP_LABELS[settings.auto_map]}`
                    : "As the tenant",
                },
                ...AUTO_MAP_OPTIONS,
              ]}
              error={fieldErrors.auto_map}
              info={AUTO_MAP_INFO}
            />
          )}
          <FormCheckbox
            label="Follow neighbours"
            checked={follow}
            onChange={setFollow}
            info="Lets a person follow LLDP and CDP neighbours into the ranges named above, reading each unknown switch over SNMP. Never on a schedule, and from the server only. Turning it on needs a new authorisation."
          />
          <FormTextarea
            label="Authorisation"
            value={authorisation}
            onChange={setAuthorisation}
            error={fieldErrors.authorisation}
            placeholder={
              follow
                ? "Who approved reading these hosts and following their neighbours, and the reference"
                : "Who approved reading these hosts, and the reference"
            }
            info={
              scan
                ? "Required before the profile runs. Saving a statement records you and the time as the authoriser. Cleared by a change to: scope, what it does, ports, engine, a higher nmap intensity or timing, Runs on, Use the public address or Follow neighbours turned on, accepting more automatically."
                : "Required before the profile runs. Saving a statement records you and the time as the authoriser. Cleared by a change to: scope, what it does, Runs on, Use the public address or Follow neighbours turned on, accepting more automatically."
            }
          />
          {!!profile?.authorisation &&
            authorisation.trim() === profile.authorisation && (
              <FormCheckbox
                label="Authorise again with this statement"
                checked={again}
                onChange={setAgain}
                hint={
                  gains
                    ? "It does more than was authorised, so it doesn't run until you do."
                    : undefined
                }
              />
            )}
          <FormFooter
            onCancel={() => onOpenChange(false)}
            submitting={save.isPending}
            submitLabel={profile ? "Save" : "Create"}
          />
        </form>
      </DialogContent>
      <AlertDialog open={confirmGlobal} onOpenChange={setConfirmGlobal}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Everything in this tenant?</AlertDialogTitle>
            <AlertDialogDescription>
              {[
                scan && "Every IPAM address in the tenant is scanned.",
                reads && "Danbyte logs in to every device and VM.",
                "That includes ones added later.",
              ]
                .filter(Boolean)
                .join(" ")}{" "}
              Exempt hosts, deny subnets and maintenance still apply.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setScopeGlobal(true)
                setConfirmGlobal(false)
              }}
            >
              Scope to everything
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Dialog>
  )
}
