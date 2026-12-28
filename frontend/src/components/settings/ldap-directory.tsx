import { useEffect, useMemo, useState } from "react"
import { Badge } from "@/components/ui/badge"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { toast } from "sonner"
import { Plug, Trash2 } from "lucide-react"

import {
  api,
  type LdapDirGroup,
  type LdapGroupMapping,
  type LdapGroupType,
  type LdapSettings,
  type RBACGroup,
  type TenantLdapSettings,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { IconTip } from "@/components/icon-tip"
import { InfoTip } from "@/components/ui/info-tip"
import { Spinner } from "@/components/ui/spinner"
import { Input } from "@/components/ui/input"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Field,
  FormSelect,
  FormCheckbox,
  FormCombobox,
  useFieldErrors,
} from "@/components/forms"
import { DataTable, SortHeader } from "@/components/data-table"
import { QueryError } from "@/components/query-error"
import { useLocksLogins } from "@/components/settings/locks-logins"
import { OwnSwitch } from "@/components/settings/levels"
import { SettingsCard } from "@/components/settings/settings-card"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { SERVER_LOCKED, VERB_LOCKED, groupOption } from "@/lib/superuser-guard"
import { LockedFields } from "@/components/locked-fields"

const GROUP_TYPES: { value: LdapGroupType; label: string }[] = [
  { value: "ad", label: "Active Directory, with nested groups" },
  { value: "group_of_names", label: "groupOfNames (OpenLDAP)" },
  { value: "posix", label: "POSIX groups" },
]

/** The API surface a directory page talks to - deployment or tenant. */
export interface LdapEndpoints {
  settings: string
  test: string
  testLogin: string
  browseGroups: string
  mappings: string
  /** react-query cache key prefix (keeps the two tiers separate). */
  cacheKey: string
}

export const DEPLOYMENT_LDAP: LdapEndpoints = {
  settings: "/api/deployment/ldap/",
  test: "/api/deployment/ldap/test/",
  testLogin: "/api/deployment/ldap/test-login/",
  browseGroups: "/api/deployment/ldap/groups/",
  mappings: "/api/ldap-group-mappings/",
  cacheKey: "deployment-ldap",
}

export const TENANT_LDAP: LdapEndpoints = {
  settings: "/api/tenant-settings/ldap/",
  test: "/api/tenant-settings/ldap/test/",
  testLogin: "/api/tenant-settings/ldap/test-login/",
  browseGroups: "/api/tenant-settings/ldap/groups/",
  mappings: "/api/tenant-ldap-group-mappings/",
  cacheKey: "tenant-ldap",
}

type AnyLdap = LdapSettings & Partial<TenantLdapSettings>

/** The full directory admin surface - connection form, dry-run login, group
 * mappings - parameterized by endpoints so the deployment page and the
 * per-tenant override page render the exact same UI. `tenantMode` adds the
 * override toggle + login-domain routing fields. */
export function LdapDirectory({
  endpoints,
  tenantMode = false,
}: {
  endpoints: LdapEndpoints
  tenantMode?: boolean
}) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: [endpoints.cacheKey],
    queryFn: () => api<AnyLdap>(endpoints.settings),
  })

  const [form, setForm] = useState<AnyLdap | null>(null)
  const [password, setPassword] = useState("")
  useEffect(() => {
    if (q.data) setForm(q.data)
  }, [q.data])

  // Only what was changed is sent, so nobody else's change is put back.
  const changed = Object.fromEntries(
    Object.entries(form ?? {}).filter(
      ([k, v]) =>
        JSON.stringify(v) !== JSON.stringify(q.data?.[k as keyof AnyLdap])
    )
  )
  const dirty = Object.keys(changed).length > 0 || !!password

  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const save = useMutation({
    mutationFn: () =>
      api<AnyLdap>(endpoints.settings, {
        method: "PUT",
        body: JSON.stringify({
          ...changed,
          ...(password ? { ldap_bind_password: password } : {}),
        }),
      }),
    onSuccess: (data) => {
      setForm(data)
      setPassword("")
      reset()
      qc.setQueryData([endpoints.cacheKey], data)
      toast.success("Saved")
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  const locks = useLocksLogins(tenantMode ? "tenant" : "deployment")

  const test = useMutation({
    mutationFn: () => api<{ ok: boolean }>(endpoints.test, { method: "POST" }),
    onSuccess: () => toast.success("Connected"),
    onError: (err) => apiErrorToast(err),
  })

  if (q.isError) return <QueryError error={q.error} />
  if (!form) return <p className="text-sm text-muted-foreground">Loading…</p>

  const locked = !!form.server_locked
  const set = <K extends keyof AnyLdap>(k: K, v: AnyLdap[K]) =>
    setForm({ ...form, [k]: v })

  return (
    <div className="max-w-2xl space-y-4">
      {locks.dialog}
      {/* The page title already says Directory and carries the scope switch,
          so each card names its group rather than the page. */}
      <SettingsCard
        title="LDAP server"
        locked={tenantMode && !form.override_ldap}
        bar={
          tenantMode && (
            <OwnSwitch
              level="tenant"
              label="This tenant has its own LDAP server"
              off="Off uses the LDAP server for all tenants, if there is one."
              own={!!form.override_ldap}
              onChange={(v) => set("override_ldap", v)}
            />
          )
        }
        description={
          tenantMode
            ? "The LDAP server of this tenant. Its users get access to this tenant only."
            : "Users sign in with their LDAP or Active Directory password. The Danbyte account is created at the first sign-in. Local accounts keep working."
        }
        footer={
          <>
            <Button
              aria-label="Save Connection"
              onClick={() => void locks.ask(form, () => save.mutate())}
              disabled={!dirty || save.isPending || locks.checking}
            >
              {save.isPending && <Spinner className="size-4" />}
              Save
            </Button>
            <Button
              variant="outline"
              onClick={() => test.mutate()}
              disabled={test.isPending}
            >
              {test.isPending ? (
                <Spinner className="size-4" />
              ) : (
                <Plug className="size-4" />
              )}
              Test connection
            </Button>
          </>
        }
      >
        <label className="flex cursor-pointer items-start gap-2 rounded-md border border-border bg-card p-3 text-sm">
          <Checkbox
            checked={form.ldap_enabled}
            onCheckedChange={(v) => set("ldap_enabled", !!v)}
            className="mt-0.5"
          />
          <span className="flex flex-col">
            <span className="font-medium">Allow sign-in with LDAP</span>
          </span>
        </label>

        <div className="grid gap-4">
          <LockedFields
            locked={locked}
            why={SERVER_LOCKED}
            className="grid gap-4"
          >
            <Field
              label="Server"
              error={fieldErrors.ldap_server_uri}
              hint="ldaps:// is encrypted. ldap:// is not, unless you use StartTLS."
            >
              <Input
                placeholder="ldaps://dc01.acme.local"
                value={form.ldap_server_uri}
                onChange={(e) => set("ldap_server_uri", e.target.value)}
                className="font-mono"
              />
            </Field>
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              <label className="flex cursor-pointer items-center gap-2 text-xs">
                <Checkbox
                  checked={form.ldap_start_tls}
                  onCheckedChange={(v) => set("ldap_start_tls", !!v)}
                />
                Use StartTLS
              </label>
              <label className="flex cursor-pointer items-center gap-2 text-xs">
                <Checkbox
                  checked={form.ldap_ignore_cert}
                  onCheckedChange={(v) => set("ldap_ignore_cert", !!v)}
                />
                Do not check the TLS certificate{" "}
                <InfoTip>
                  For test systems only. Someone on the network could read the
                  passwords.
                </InfoTip>
              </label>
            </div>
          </LockedFields>

          {tenantMode && (
            <Field
              label="Domains"
              hint="Separate with commas. A user who signs in as name@corp.com is checked on this server only, and gets that full username."
            >
              <Input
                placeholder="corp.com, acme.com"
                value={(form.ldap_login_domains ?? []).join(", ")}
                onChange={(e) =>
                  set(
                    "ldap_login_domains",
                    e.target.value
                      .split(",")
                      .map((d) => d.trim())
                      .filter(Boolean)
                  )
                }
                className="font-mono"
              />
            </Field>
          )}

          <Field
            label="Account (DN)"
            hint="The account Danbyte uses to search for users."
          >
            <Input
              placeholder="CN=danbyte,OU=Service,DC=acme,DC=local"
              value={form.ldap_bind_dn}
              onChange={(e) => set("ldap_bind_dn", e.target.value)}
              className="font-mono"
            />
          </Field>
          <Field
            label="Password of the account"
            error={fieldErrors.ldap_bind_password}
            hint={
              form.bind_password_set
                ? "Leave empty to keep the saved value"
                : undefined
            }
          >
            <Input
              type="password"
              autoComplete="new-password"
              placeholder={form.bind_password_set ? "••••••••" : ""}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>

          <LockedFields locked={locked} className="grid gap-4">
            <Field
              label="Where to search for users"
              error={fieldErrors.ldap_user_search_base}
            >
              <Input
                placeholder="OU=Users,DC=acme,DC=local"
                value={form.ldap_user_search_base}
                onChange={(e) => set("ldap_user_search_base", e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field
              label="Filter for users"
              hint="%(user)s is the name the user types."
              error={fieldErrors.ldap_user_search_filter}
            >
              <Input
                value={form.ldap_user_search_filter}
                onChange={(e) => set("ldap_user_search_filter", e.target.value)}
                className="font-mono"
              />
            </Field>
          </LockedFields>

          <div className="grid grid-cols-3 gap-3">
            <Field label="First name attribute">
              <Input
                value={form.ldap_attr_first_name}
                onChange={(e) => set("ldap_attr_first_name", e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field label="Last name attribute">
              <Input
                value={form.ldap_attr_last_name}
                onChange={(e) => set("ldap_attr_last_name", e.target.value)}
                className="font-mono"
              />
            </Field>
            <Field label="Email attribute">
              <Input
                value={form.ldap_attr_email}
                onChange={(e) => set("ldap_attr_email", e.target.value)}
                className="font-mono"
              />
            </Field>
          </div>

          <LockedFields locked={locked} className="grid gap-4">
            <Field
              label="Where to search for groups"
              error={fieldErrors.ldap_group_search_base}
            >
              <Input
                placeholder="OU=Groups,DC=acme,DC=local"
                value={form.ldap_group_search_base}
                onChange={(e) => set("ldap_group_search_base", e.target.value)}
                className="font-mono"
              />
            </Field>
            <FormSelect
              label="Group type"
              value={form.ldap_group_type}
              onChange={(v) =>
                set("ldap_group_type", (v as LdapGroupType) ?? "ad")
              }
              options={GROUP_TYPES}
              error={fieldErrors.ldap_group_type}
            />
          </LockedFields>
          <Field
            label="Only members of"
            hint="Optional. DN of a group. Only its members can sign in."
          >
            <Input
              placeholder="CN=Danbyte Users,…"
              value={form.ldap_require_group}
              onChange={(e) => set("ldap_require_group", e.target.value)}
              className="font-mono"
            />
          </Field>
        </div>
      </SettingsCard>

      <TestLogin endpoints={endpoints} />

      <GroupMappings endpoints={endpoints} tenantMode={tenantMode} />
    </div>
  )
}

// ─── Dry-run a directory login (issue #152) ─────────────────────────────────
function TestLogin({ endpoints }: { endpoints: LdapEndpoints }) {
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [result, setResult] = useState<{
    ok: boolean
    error?: string
    username?: string
    groups?: string[]
    trace?: string[]
  } | null>(null)

  const run = useMutation({
    mutationFn: () =>
      api<{
        ok: boolean
        error?: string
        username?: string
        groups?: string[]
        trace?: string[]
      }>(endpoints.testLogin, {
        method: "POST",
        body: JSON.stringify({ username, password }),
      }),
    onSuccess: (data) => {
      setResult(data)
      if (data.ok) toast.success(`Signed in as ${data.username}`)
    },
    onError: (err) => apiErrorToast(err),
  })

  return (
    <SettingsCard
      title="Test sign-in"
      description="Shows every step of a sign-in with LDAP. Nothing is saved."
    >
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Username">
          <Input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="jdoe"
            className="font-mono"
            autoComplete="off"
          />
        </Field>
        <Field label="Password">
          <Input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="new-password"
          />
        </Field>
        <Button
          variant="outline"
          onClick={() => run.mutate()}
          disabled={run.isPending || !username || !password}
        >
          {run.isPending ? (
            <Spinner className="size-4" />
          ) : (
            <Plug className="size-4" />
          )}
          Test sign-in
        </Button>
      </div>
      {result && (
        <div className="space-y-2 rounded-lg border border-border bg-card p-3">
          {result.ok ? (
            <p className="text-sm text-emerald-600 dark:text-emerald-400">
              Signed in as <span className="font-mono">{result.username}</span>
              {result.groups && result.groups.length > 0 ? (
                <>Danbyte groups: {result.groups.join(", ")}</>
              ) : (
                <>No Danbyte group. Check the group mappings below.</>
              )}
            </p>
          ) : (
            <p className="text-sm text-destructive">{result.error}</p>
          )}
          {result.trace && result.trace.length > 0 && (
            <pre
              tabIndex={0}
              className="max-h-64 overflow-auto rounded-md bg-muted/40 p-2 font-mono text-[11px] leading-relaxed whitespace-pre-wrap"
            >
              {result.trace.join("\n")}
            </pre>
          )}
        </div>
      )}
    </SettingsCard>
  )
}

// ─── Directory group → Danbyte group mappings ───────────────────────────────
function GroupMappings({
  endpoints,
  tenantMode,
}: {
  endpoints: LdapEndpoints
  tenantMode: boolean
}) {
  const qc = useQueryClient()
  const [dn, setDn] = useState("")
  const [cn, setCn] = useState("")
  const [groupId, setGroupId] = useState<string | null>(null)
  const [grantsSuperuser, setGrantsSuperuser] = useState(false)
  const { canGrantSuperuser } = useMe()
  const [browsed, setBrowsed] = useState<LdapDirGroup[] | null>(null)

  const mappingsKey = [endpoints.cacheKey, "mappings"]
  const mappings = useQuery({
    queryKey: mappingsKey,
    queryFn: () => apiAll<LdapGroupMapping>(endpoints.mappings),
  })
  const groups = useQuery({
    queryKey: ["groups"],
    queryFn: () => apiAll<RBACGroup>("/api/groups/"),
  })

  const browse = useMutation({
    mutationFn: () => api<{ groups: LdapDirGroup[] }>(endpoints.browseGroups),
    onSuccess: (r) => {
      setBrowsed(r.groups)
      if (!r.groups.length)
        toast.message("No groups found under the search base")
    },
    onError: (err) => apiErrorToast(err),
  })

  const add = useMutation({
    mutationFn: () =>
      api<LdapGroupMapping>(endpoints.mappings, {
        method: "POST",
        body: JSON.stringify({
          ldap_group_dn: dn.trim(),
          ldap_group_cn: cn.trim(),
          group_id: Number(groupId),
          ...(tenantMode ? {} : { grants_superuser: grantsSuperuser }),
        }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: mappingsKey })
      setDn("")
      setCn("")
      setGroupId(null)
      setGrantsSuperuser(false)
      toast.success("Mapping added")
    },
    onError: (err) => apiErrorToast(err),
  })

  const del = useMutation({
    mutationFn: (id: number) =>
      api<void>(`${endpoints.mappings}${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: mappingsKey })
      toast.success("Mapping removed")
    },
    onError: (err) => apiErrorToast(err),
  })

  const groupOptions = (groups.data?.results ?? []).map((g) => ({
    ...groupOption(g, canGrantSuperuser),
    value: String(g.id),
  }))
  const rows = mappings.data?.results ?? []

  const columns = useMemo<ColumnDef<LdapGroupMapping>[]>(
    () => [
      {
        id: "directoryGroup",
        accessorFn: (m) => m.ldap_group_cn || m.ldap_group_dn,
        header: ({ column }) => (
          <SortHeader column={column} label="LDAP group" />
        ),
        cell: ({ row }) => {
          const m = row.original
          return (
            <div>
              <div className="font-medium">{m.ldap_group_cn || "-"}</div>
              <div className="font-mono text-[11px] text-muted-foreground">
                {m.ldap_group_dn}
              </div>
            </div>
          )
        },
      },
      {
        id: "group",
        accessorKey: "group_name",
        header: ({ column }) => (
          <SortHeader column={column} label="Danbyte group" />
        ),
        cell: ({ row }) => (
          <span className="inline-flex items-center gap-1.5">
            {row.original.group_name}
            {row.original.grants_superuser && (
              <Badge variant="warning" className="text-[10px]">
                superuser
              </Badge>
            )}
          </span>
        ),
      },
      {
        id: "actions",
        enableSorting: false,
        enableHiding: false,
        header: () => null,
        cell: ({ row }) => (
          <div className="text-right">
            <IconTip label="Delete">
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7 text-muted-foreground hover:text-destructive"
                onClick={() => del.mutate(row.original.id)}
                disabled={del.isPending}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </IconTip>
          </div>
        ),
      },
    ],
    [del]
  )

  return (
    <SettingsCard
      title="LDAP groups"
      description={
        <>
          Members of the LDAP group get the Danbyte group at each sign-in.
          Groups without a mapping give no access.
          {tenantMode && " Only groups with permissions for this tenant alone."}
        </>
      }
    >
      <DataTable
        data={rows}
        total={mappings.data?.count}
        columns={columns}
        tableId={`${endpoints.cacheKey}-mappings`}
        autoColumns={false}
        flexColumn="directoryGroup"
        enableExport={false}
      />

      {/* Add a mapping */}
      <div className="grid gap-3 rounded-lg border border-border bg-card p-3">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium">Add a mapping</span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => browse.mutate()}
            disabled={browse.isPending}
          >
            {browse.isPending && <Spinner className="size-4" />} Choose from
            LDAP
          </Button>
        </div>

        {browsed && browsed.length > 0 && (
          <div className="flex max-h-32 flex-wrap gap-1.5 overflow-auto">
            {browsed.map((g) => (
              <button
                key={g.dn}
                type="button"
                title={g.dn}
                onClick={() => {
                  setDn(g.dn)
                  setCn(g.cn)
                }}
                className="rounded-sm bg-muted px-1.5 py-0.5 text-[11px] hover:bg-muted/70"
              >
                {g.cn || g.dn}
              </button>
            ))}
          </div>
        )}

        <Field label="LDAP group (DN)">
          <Input
            placeholder="CN=Network Admins,OU=Groups,DC=acme,DC=local"
            value={dn}
            onChange={(e) => setDn(e.target.value)}
            className="font-mono"
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Name">
            <Input value={cn} onChange={(e) => setCn(e.target.value)} />
          </Field>
          <FormCombobox
            label="Danbyte group"
            required
            value={groupId}
            onChange={setGroupId}
            options={groupOptions}
            placeholder="Pick a group"
            searchPlaceholder="Search groups…"
            emptyText="No groups."
          />
        </div>
        {!tenantMode && (
          <FormCheckbox
            label="Make members superusers"
            checked={grantsSuperuser}
            onChange={setGrantsSuperuser}
            disabled={!canGrantSuperuser}
            hint={
              canGrantSuperuser
                ? "At sign-in. Stays until you turn it off on the user."
                : VERB_LOCKED
            }
          />
        )}
        <div>
          <Button
            onClick={() => add.mutate()}
            disabled={add.isPending || !dn.trim() || !groupId}
          >
            Add mapping
          </Button>
        </div>
      </div>
    </SettingsCard>
  )
}
