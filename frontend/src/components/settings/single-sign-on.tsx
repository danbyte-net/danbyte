import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { toast } from "sonner"
import { Check, KeyRound, Plus, Trash2 } from "lucide-react"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  IdentityProvider,
  IdentityProviderWritePayload,
  Paginated,
  RBACGroup,
  SsoGroupMapping,
  SsoProtocol,
  TenantPicker,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { SERVER_LOCKED, VERB_LOCKED, groupOption } from "@/lib/superuser-guard"
import { LockedFields } from "@/components/locked-fields"
import { SettingsCard } from "@/components/settings/settings-card"
import { useLocksLogins } from "@/components/settings/locks-logins"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Badge } from "@/components/ui/badge"
import { Spinner } from "@/components/ui/spinner"
import { DataTable, SortHeader } from "@/components/data-table"
import { RowActions } from "@/components/row-actions"
import { QueryError } from "@/components/query-error"
import { EmptyState } from "@/components/empty-state"
import { CopyButton } from "@/components/kv-card"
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
  Field,
  FormCheckbox,
  FormFooter,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
  FormCombobox,
} from "@/components/forms"

const PROTOCOL_OPTIONS: { value: SsoProtocol; label: string }[] = [
  { value: "oidc", label: "OpenID Connect (OIDC)" },
  { value: "saml", label: "SAML 2.0" },
]

function protocolLabel(p: SsoProtocol): string {
  return p === "saml" ? "SAML" : "OIDC"
}

/** A read-only URL row with a copy button - the values to register at the IdP. */
function ReadonlyUrl({
  label,
  hint,
  value,
}: {
  label: string
  hint?: string
  value: string
}) {
  return (
    <Field label={label} hint={hint}>
      <div className="flex items-center gap-2">
        <Input
          readOnly
          value={value}
          className="font-mono text-xs"
          onFocus={(e) => e.currentTarget.select()}
        />
        <CopyButton value={value} />
      </div>
    </Field>
  )
}

export function SingleSignOn() {
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<IdentityProvider | null>(null)
  const [deleting, setDeleting] = useState<IdentityProvider | null>(null)

  // Keep the tenant map handy so the list can name a provider's tenant scope.
  const tenantsQ = useQuery({
    queryKey: ["tenants-picker"],
    queryFn: () => apiAll<TenantPicker>("/api/tenants/?picker=1"),
    staleTime: 5 * 60_000,
  })
  const tenantName = useMemo(() => {
    const m = new Map<string, string>()
    for (const t of tenantsQ.data?.results ?? []) m.set(t.id, t.name)
    return m
  }, [tenantsQ.data])

  const list = useQuery({
    queryKey: ["identity-providers"],
    queryFn: () =>
      api<Paginated<IdentityProvider>>(
        "/api/identity-providers/?page_size=200"
      ),
  })
  const rows = list.data?.results ?? []

  const columns = useMemo<ColumnDef<IdentityProvider>[]>(
    () =>
      buildColumns({
        tenantName,
        onEdit: setEditing,
        onDelete: setDeleting,
      }),
    [tenantName]
  )

  return (
    <div className="max-w-5xl space-y-4">
      <SettingsCard
        title="Identity providers"
        layout="plain"
        footer={
          <Button
            writes="POST /api/identity-providers/"
            size="sm"
            variant="outline"
            onClick={() => setAdding(true)}
          >
            <Plus className="h-3.5 w-3.5" /> Add provider
          </Button>
        }
      >
        {list.isError ? (
          <QueryError error={list.error} />
        ) : list.isLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : rows.length === 0 ? (
          <EmptyState title="No identity providers yet." />
        ) : (
          <DataTable data={rows} columns={columns} flexColumn="name" />
        )}
      </SettingsCard>

      <HideLocalLoginCard hasEnabledProvider={rows.some((r) => r.enabled)} />

      <ProviderDialog
        provider={editing}
        open={adding || !!editing}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
      />
      <DeleteDialog
        provider={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </div>
  )
}

function buildColumns({
  tenantName,
  onEdit,
  onDelete,
}: {
  tenantName: Map<string, string>
  onEdit: (p: IdentityProvider) => void
  onDelete: (p: IdentityProvider) => void
}): ColumnDef<IdentityProvider>[] {
  return [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-2 font-medium">
          <KeyRound className="h-3.5 w-3.5 text-muted-foreground" />
          {row.original.name}
        </span>
      ),
    },
    {
      id: "protocol",
      accessorKey: "protocol",
      header: "Protocol",
      cell: ({ row }) => (
        <Badge variant="secondary">
          {protocolLabel(row.original.protocol)}
        </Badge>
      ),
    },
    {
      id: "enabled",
      accessorKey: "enabled",
      header: "Status",
      cell: ({ row }) =>
        row.original.enabled ? (
          <Badge variant="success">Enabled</Badge>
        ) : (
          <Badge variant="outline">Disabled</Badge>
        ),
    },
    {
      id: "tenant",
      header: "Tenant",
      cell: ({ row }) => {
        const t = row.original.tenant
        return t ? (
          <span className="text-xs">{tenantName.get(t) ?? "One tenant"}</span>
        ) : (
          <span className="text-xs text-muted-foreground">All tenants</span>
        )
      },
    },
    {
      id: "jit",
      accessorKey: "jit_provisioning",
      header: "Creates accounts",
      cell: ({ row }) => (
        <Badge variant="outline">
          {row.original.jit_provisioning ? "On" : "Off"}
        </Badge>
      ),
    },
    {
      id: "actions",
      enableHiding: false,
      cell: ({ row }) => (
        <RowActions
          onEdit={() => onEdit(row.original)}
          onDelete={() => onDelete(row.original)}
        />
      ),
    },
  ]
}

// ─── Create / edit ──────────────────────────────────────────────────────────
function ProviderDialog({
  provider,
  open,
  onOpenChange,
}: {
  provider: IdentityProvider | null
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const isEdit = !!provider
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()

  const [name, setName] = useState("")
  const [slug, setSlug] = useState("")
  const [protocol, setProtocol] = useState<SsoProtocol>("oidc")
  const [enabled, setEnabled] = useState(true)
  const [tenant, setTenant] = useState<string | null>(null)
  const [defaultTenant, setDefaultTenant] = useState<string | null>(null)
  const [defaultGroup, setDefaultGroup] = useState<number | null>(null)
  const [oidcIssuer, setOidcIssuer] = useState("")
  const [oidcClientId, setOidcClientId] = useState("")
  const [oidcScopes, setOidcScopes] = useState("openid email profile")
  const [samlEntityId, setSamlEntityId] = useState("")
  const [samlSsoUrl, setSamlSsoUrl] = useState("")
  const [samlX509, setSamlX509] = useState("")
  const [samlMetadataUrl, setSamlMetadataUrl] = useState("")
  const [claimEmail, setClaimEmail] = useState("")
  const [claimUsername, setClaimUsername] = useState("")
  const [claimFirstName, setClaimFirstName] = useState("")
  const [claimLastName, setClaimLastName] = useState("")
  const [claimGroups, setClaimGroups] = useState("")
  const [jit, setJit] = useState(true)
  const [clientSecret, setClientSecret] = useState("")

  // Reseed on open (edit → prefill, add → blanks/defaults).
  useEffect(() => {
    if (!open) return
    setName(provider?.name ?? "")
    setSlug(provider?.slug ?? "")
    setProtocol(provider?.protocol ?? "oidc")
    setEnabled(provider?.enabled ?? true)
    setTenant(provider?.tenant ?? null)
    setDefaultTenant(provider?.default_tenant ?? null)
    setDefaultGroup(provider?.default_group ?? null)
    setOidcIssuer(provider?.oidc_issuer ?? "")
    setOidcClientId(provider?.oidc_client_id ?? "")
    setOidcScopes(provider?.oidc_scopes ?? "openid email profile")
    setSamlEntityId(provider?.saml_idp_entity_id ?? "")
    setSamlSsoUrl(provider?.saml_idp_sso_url ?? "")
    setSamlX509(provider?.saml_idp_x509 ?? "")
    setSamlMetadataUrl(provider?.saml_idp_metadata_url ?? "")
    setClaimEmail(provider?.claim_email ?? "")
    setClaimUsername(provider?.claim_username ?? "")
    setClaimFirstName(provider?.claim_first_name ?? "")
    setClaimLastName(provider?.claim_last_name ?? "")
    setClaimGroups(provider?.claim_groups ?? "")
    setJit(provider?.jit_provisioning ?? true)
    setClientSecret("")
    reset()
  }, [open, provider, reset])

  const tenantsQ = useQuery({
    queryKey: ["tenants-picker"],
    queryFn: () => apiAll<TenantPicker>("/api/tenants/?picker=1"),
    enabled: open,
    staleTime: 5 * 60_000,
  })
  const tenantOptions = (tenantsQ.data?.results ?? []).map((t) => ({
    value: t.id,
    label: t.name,
  }))
  const groupsQ = useQuery({
    queryKey: ["groups"],
    queryFn: () => apiAll<RBACGroup>("/api/groups/"),
    enabled: open,
    staleTime: 5 * 60_000,
  })
  const { canGrantSuperuser } = useMe()
  const had = provider?.default_group ? [provider.default_group] : []
  const groupOptions = (groupsQ.data?.results ?? []).map((g) => ({
    ...groupOption(g, canGrantSuperuser, had),
    value: String(g.id),
  }))
  const locked = !!provider?.server_locked

  const values = (): IdentityProviderWritePayload => ({
    name: name.trim(),
    slug: slug.trim(),
    protocol,
    enabled,
    tenant,
    default_tenant: defaultTenant,
    default_group: defaultGroup,
    oidc_issuer: oidcIssuer.trim(),
    oidc_client_id: oidcClientId.trim(),
    oidc_scopes: oidcScopes.trim(),
    saml_idp_entity_id: samlEntityId.trim(),
    saml_idp_sso_url: samlSsoUrl.trim(),
    saml_idp_x509: samlX509.trim(),
    saml_idp_metadata_url: samlMetadataUrl.trim(),
    claim_email: claimEmail.trim(),
    claim_username: claimUsername.trim(),
    claim_first_name: claimFirstName.trim(),
    claim_last_name: claimLastName.trim(),
    claim_groups: claimGroups.trim(),
    jit_provisioning: jit,
  })
  const locks = useLocksLogins("provider", provider?.id)
  const mutation = useMutation({
    mutationFn: () => {
      const payload = values()
      // Only send the secret when the admin actually typed one - a blank field
      // on edit means "keep the stored secret".
      if (clientSecret) payload.client_secret = clientSecret
      if (isEdit)
        return api<IdentityProvider>(
          `/api/identity-providers/${provider.id}/`,
          { method: "PATCH", body: JSON.stringify(payload) }
        )
      return api<IdentityProvider>("/api/identity-providers/", {
        method: "POST",
        body: JSON.stringify(payload),
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["identity-providers"] })
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onOpenChange(false)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="3xl">
        {locks.dialog}
        <DialogHeader>
          <DialogTitle>
            {isEdit ? `Edit ${provider.name}` : "Add identity provider"}
          </DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (isEdit) void locks.ask(values(), () => mutation.mutate())
            else mutation.mutate()
          }}
          className="grid gap-4"
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <FormText
              label="Name"
              required
              autoFocus={!isEdit}
              value={name}
              onChange={setName}
              placeholder="Entra ID"
              error={fieldErrors.name}
            />
            <FormText
              label="Slug"
              required
              mono
              value={slug}
              onChange={setSlug}
              placeholder="entra"
              hint="Part of the callback URL. If you change it, also change it at the identity provider."
              error={fieldErrors.slug}
            />
          </div>

          <LockedFields
            locked={locked}
            why={SERVER_LOCKED}
            className="grid gap-4 sm:grid-cols-2"
          >
            <FormSelect
              label="Protocol"
              value={protocol}
              onChange={(v) => setProtocol((v ?? "oidc") as SsoProtocol)}
              options={PROTOCOL_OPTIONS}
              error={fieldErrors.protocol}
            />
            <FormCombobox
              label="Tenant"
              value={tenant}
              onChange={setTenant}
              options={tenantOptions}
              noneLabel="All tenants"
              placeholder="All tenants"
              error={fieldErrors.tenant}
              searchPlaceholder="Search tenants…"
              emptyText="No tenants."
            />
          </LockedFields>

          {protocol === "oidc" ? (
            <div className="grid gap-4 rounded-lg border border-border bg-card p-3">
              <span className="text-xs font-medium">OpenID Connect</span>
              <FormText
                label="Issuer URL"
                mono
                value={oidcIssuer}
                disabled={locked}
                onChange={setOidcIssuer}
                placeholder="https://login.microsoftonline.com/<tenant>/v2.0"
                hint="The address before /.well-known/openid-configuration"
                error={fieldErrors.oidc_issuer}
              />
              <div className="grid gap-4 sm:grid-cols-2">
                <FormText
                  label="Client ID"
                  mono
                  value={oidcClientId}
                  onChange={setOidcClientId}
                  error={fieldErrors.oidc_client_id}
                />
                <FormText
                  label="Scopes"
                  mono
                  value={oidcScopes}
                  onChange={setOidcScopes}
                  placeholder="openid email profile"
                  error={fieldErrors.oidc_scopes}
                />
              </div>
              <Field
                label="Client secret"
                hint={
                  isEdit && provider.client_secret_set
                    ? "Leave empty to keep the saved value"
                    : "You can't see it again after saving."
                }
                error={fieldErrors.client_secret}
              >
                <Input
                  type="password"
                  autoComplete="new-password"
                  placeholder={
                    provider?.client_secret_set ? "••••••••" : "Client secret"
                  }
                  value={clientSecret}
                  onChange={(e) => setClientSecret(e.target.value)}
                />
                {provider?.client_secret_set && (
                  <span className="inline-flex items-center gap-1 text-[11px] text-emerald-600 dark:text-emerald-400">
                    <Check className="h-3 w-3" /> Saved
                  </span>
                )}
              </Field>
            </div>
          ) : (
            <div className="grid gap-4 rounded-lg border border-border bg-card p-3">
              <span className="text-xs font-medium">SAML 2.0</span>
              <FormText
                label="Metadata URL of the identity provider"
                mono
                value={samlMetadataUrl}
                disabled={locked}
                onChange={setSamlMetadataUrl}
                placeholder="https://login.microsoftonline.com/<tenant>/federationmetadata/2007-06/federationmetadata.xml?appid=<app-id>"
                error={fieldErrors.saml_idp_metadata_url}
                hint="Danbyte fills in the entity ID, SSO URL and certificate from here, and updates them when the certificate changes. Without internet access, leave it empty and fill in the three fields."
              />
              <FormText
                label="Entity ID of the identity provider"
                mono
                value={samlEntityId}
                disabled={locked}
                onChange={setSamlEntityId}
                error={fieldErrors.saml_idp_entity_id}
              />
              <FormText
                label="SSO URL of the identity provider"
                mono
                value={samlSsoUrl}
                disabled={locked}
                onChange={setSamlSsoUrl}
                error={fieldErrors.saml_idp_sso_url}
              />
              <FormTextarea
                label="X.509 certificate of the identity provider"
                rows={4}
                value={samlX509}
                disabled={locked}
                onChange={setSamlX509}
                placeholder="-----BEGIN CERTIFICATE-----"
                error={fieldErrors.saml_idp_x509}
              />
            </div>
          )}

          {/* Read-only URLs to register at the IdP - differ by protocol. */}
          {isEdit && protocol === "oidc" && provider.callback_url && (
            <ReadonlyUrl
              label="Callback URL"
              hint="Enter this as the redirect URI at your identity provider."
              value={provider.callback_url}
            />
          )}
          {isEdit && protocol === "saml" && (
            <div className="grid gap-3 rounded-lg border border-border bg-muted/30 p-3">
              <span className="text-xs font-medium">
                Enter these at your identity provider
              </span>
              <p className="text-xs text-muted-foreground">
                In Entra ID:{" "}
                <span className="font-medium">Basic SAML Configuration</span>.
              </p>
              <ReadonlyUrl
                label="Identifier (Entity ID)"
                value={provider.sp_entity_id}
              />
              <ReadonlyUrl label="Reply URL (ACS)" value={provider.acs_url} />
              <ReadonlyUrl
                label="Sign on URL"
                hint="Needed for the sign-in button in Entra ID."
                value={provider.login_url}
              />
              <ReadonlyUrl
                label="SP metadata URL"
                hint="Optional. Some identity providers read all values from here."
                value={provider.metadata_url}
              />
            </div>
          )}

          <div className="grid gap-4 rounded-lg border border-border bg-card p-3">
            <span className="text-xs font-medium">Claims</span>
            <div className="grid gap-4 sm:grid-cols-2">
              <FormText
                label="Email claim"
                mono
                value={claimEmail}
                onChange={setClaimEmail}
                placeholder="email"
                error={fieldErrors.claim_email}
              />
              <FormText
                label="Username claim"
                mono
                value={claimUsername}
                onChange={setClaimUsername}
                placeholder="preferred_username"
                error={fieldErrors.claim_username}
              />
              <FormText
                label="First name claim"
                mono
                value={claimFirstName}
                onChange={setClaimFirstName}
                placeholder="given_name"
                error={fieldErrors.claim_first_name}
              />
              <FormText
                label="Last name claim"
                mono
                value={claimLastName}
                onChange={setClaimLastName}
                placeholder="family_name"
                error={fieldErrors.claim_last_name}
              />
            </div>
            <FormText
              label="Groups claim"
              mono
              value={claimGroups}
              disabled={locked}
              onChange={setClaimGroups}
              placeholder="groups"
              hint="Save first, then add group mappings below."
              error={fieldErrors.claim_groups}
            />
          </div>

          <FormCombobox
            label="Default tenant"
            value={defaultTenant}
            onChange={setDefaultTenant}
            options={tenantOptions}
            noneLabel="None"
            hint="For new accounts without a tenant."
            error={fieldErrors.default_tenant}
            searchPlaceholder="Search tenants…"
            emptyText="No tenants."
          />

          <FormCombobox
            label="Default group"
            value={defaultGroup != null ? String(defaultGroup) : null}
            onChange={(v) => setDefaultGroup(v ? Number(v) : null)}
            options={groupOptions}
            noneLabel="None"
            hint="Every user who signs in with this provider gets this group."
            error={fieldErrors.default_group}
            searchPlaceholder="Search groups…"
            emptyText="No groups."
          />

          <FormCheckbox
            label="Create accounts at first sign-in"
            hint="Off: only users who already have an account can sign in."
            checked={jit}
            onChange={setJit}
          />
          <FormCheckbox
            label="Enabled"
            hint="Shows the button on the sign-in page."
            checked={enabled}
            onChange={setEnabled}
          />

          <FormFooter
            writes="POST /api/identity-providers/"
            onCancel={() => onOpenChange(false)}
            submitting={mutation.isPending}
            submitLabel={isEdit ? "Save changes" : "Create provider"}
          />
        </form>

        {isEdit && <GroupMappings provider={provider} />}
      </DialogContent>
    </Dialog>
  )
}

// ─── IdP group → Danbyte group mappings (edit mode) ─────────────────────────
function GroupMappings({ provider }: { provider: IdentityProvider }) {
  const qc = useQueryClient()
  const [idpGroup, setIdpGroup] = useState("")
  const [groupId, setGroupId] = useState<string | null>(null)
  const [grantsSuperuser, setGrantsSuperuser] = useState(false)

  const mappingsKey = ["sso-group-mappings", provider.id]
  const mappings = useQuery({
    queryKey: mappingsKey,
    queryFn: () =>
      apiAll<SsoGroupMapping>(
        `/api/sso-group-mappings/?provider=${provider.id}`
      ),
  })
  const groups = useQuery({
    queryKey: ["groups"],
    queryFn: () => apiAll<RBACGroup>("/api/groups/"),
    staleTime: 5 * 60_000,
  })

  const add = useMutation({
    mutationFn: () =>
      api<SsoGroupMapping>("/api/sso-group-mappings/", {
        method: "POST",
        body: JSON.stringify({
          provider: provider.id,
          idp_group: idpGroup.trim(),
          group: Number(groupId),
          grants_superuser: grantsSuperuser,
        }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: mappingsKey })
      setIdpGroup("")
      setGroupId(null)
      setGrantsSuperuser(false)
      toast.success("Mapping added")
    },
    onError: (err) => apiErrorToast(err),
  })

  const del = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/sso-group-mappings/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: mappingsKey })
      toast.success("Mapping removed")
    },
    onError: (err) => apiErrorToast(err),
  })

  const { canGrantSuperuser } = useMe()
  const groupOptions = (groups.data?.results ?? []).map((g) => ({
    ...groupOption(g, canGrantSuperuser),
    value: String(g.id),
  }))
  const rows = mappings.data?.results ?? []

  return (
    <SettingsCard
      title="Single sign-on groups"
      description="Users in a group at the identity provider get a group in Danbyte. Groups without a mapping give no access."
      layout="plain"
    >
      {mappings.isError ? (
        <QueryError error={mappings.error} />
      ) : rows.length === 0 ? (
        <p className="text-xs text-muted-foreground">No mappings yet.</p>
      ) : (
        <ul className="divide-y divide-border rounded-md border border-border">
          {rows.map((m) => (
            <li
              key={m.id}
              className="flex items-center gap-2 px-3 py-2 text-sm"
            >
              <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-muted-foreground">
                {m.idp_group}
              </span>
              <span className="text-muted-foreground">→</span>
              <span className="min-w-0 flex-1 truncate">
                {m.group_name}
                {m.grants_superuser && (
                  <Badge variant="destructive" className="ml-2">
                    superuser
                  </Badge>
                )}
              </span>
              <Button
                writes="DELETE /api/sso-group-mappings/{}/"
                variant="ghost"
                size="icon"
                className="h-7 w-7 shrink-0 text-muted-foreground hover:text-destructive"
                title="Remove mapping"
                onClick={() => del.mutate(m.id)}
                disabled={del.isPending}
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span className="sr-only">Remove mapping</span>
              </Button>
            </li>
          ))}
        </ul>
      )}

      <div className="grid gap-3 rounded-lg border border-border bg-card p-3">
        <span className="text-xs font-medium">Add a mapping</span>
        <Field
          label="Group at the identity provider"
          hint="In Entra ID: the object ID of the group"
        >
          <Input
            placeholder="Network Admins"
            value={idpGroup}
            onChange={(e) => setIdpGroup(e.target.value)}
            className="font-mono"
          />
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
        {!provider.tenant && (
          <FormCheckbox
            label="Make members superusers"
            hint={
              canGrantSuperuser
                ? "Stays until you turn it off on the user."
                : VERB_LOCKED
            }
            disabled={!canGrantSuperuser}
            checked={grantsSuperuser}
            onChange={setGrantsSuperuser}
          />
        )}
        <div>
          <Button
            writes="POST /api/sso-group-mappings/"
            type="button"
            onClick={() => add.mutate()}
            disabled={add.isPending || !idpGroup.trim() || !groupId}
          >
            {add.isPending && <Spinner className="size-4" />}
            Add mapping
          </Button>
        </div>
      </div>
    </SettingsCard>
  )
}

// ─── Delete ─────────────────────────────────────────────────────────────────
function DeleteDialog({
  provider,
  onOpenChange,
}: {
  provider: IdentityProvider | null
  onOpenChange: (o: boolean) => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () =>
      api<void>(`/api/identity-providers/${provider!.id}/`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      toast.success(`Deleted ${provider!.name}`)
      qc.invalidateQueries({ queryKey: ["identity-providers"] })
      onOpenChange(false)
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <AlertDialog open={!!provider} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {provider?.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            Users can't sign in with this provider any more. Their accounts
            stay.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            writes="DELETE /api/identity-providers/{}/"
            className="text-destructive-foreground bg-destructive hover:bg-destructive/90"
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

/** Hide the username/password form on the login page (#119).

 * De-emphasis, not lockout: the SSO buttons lead, a "sign in with a local
 * account" link reveals the form, and the API keeps accepting local and LDAP
 * credentials - the break-glass when the IdP is down. */
function HideLocalLoginCard({
  hasEnabledProvider,
}: {
  hasEnabledProvider: boolean
}) {
  const { data, save, savingKey } = useDeploymentSettings()
  const [hide, setHide] = useState(false)

  useEffect(() => {
    if (data) setHide(data.hide_local_login ?? false)
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Local sign-in"
      description="Username and password on the sign-in page."
      onSave={() =>
        save.mutate({
          key: "hide_local_login",
          patch: { hide_local_login: hide },
        })
      }
      dirty={hide !== (data.hide_local_login ?? false)}
      saving={savingKey === "hide_local_login"}
    >
      <FormCheckbox
        label="Hide username and password on the sign-in page"
        checked={hide}
        onChange={setHide}
        hint="A link still shows the fields. Local and LDAP accounts can still sign in."
      />
      {!hasEnabledProvider && hide && (
        <p className="text-[11px] text-amber-600 dark:text-amber-300">
          The fields stay visible until an identity provider is on.
        </p>
      )}
    </SettingsCard>
  )
}
