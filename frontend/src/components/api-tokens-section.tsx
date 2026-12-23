import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { Check, Copy, KeyRound } from "lucide-react"

import { api } from "@/lib/api"
import type {
  ApiToken,
  ApiTokenCreated,
  TenantPicker,
  WriteMode,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Badge } from "@/components/ui/badge"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { Field, FormCheckbox, FormCombobox } from "@/components/forms"
import { Switch } from "@/components/ui/switch"
import { proven } from "@/lib/prove"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import {
  WriteModeBadge,
  WriteModeChoice,
  lowestMode,
} from "@/components/write-mode"
import { RowActions } from "@/components/row-actions"
import { timeAgo } from "@/components/cells/time-ago"
import { SettingsCard } from "@/components/settings/settings-card"
import { apiErrorToast } from "@/lib/api-toast"

export function ApiTokensSection() {
  const qc = useQueryClient()
  const [name, setName] = useState("")
  const [tenantId, setTenantId] = useState<string | null>(null)
  const [picked, setPicked] = useState<WriteMode>("full")
  const [created, setCreated] = useState<ApiTokenCreated | null>(null)
  const [copied, setCopied] = useState(false)

  const tokens = useQuery({
    queryKey: ["api-tokens"],
    queryFn: () => apiAll<ApiToken>("/api/api-tokens/"),
  })
  const tenants = useQuery({
    queryKey: ["tenants", "picker"],
    queryFn: () => apiAll<TenantPicker>("/api/tenants/?picker=1"),
    staleTime: 10 * 60_000,
  })

  const modes = useQuery({
    queryKey: ["api-tokens", "modes"],
    queryFn: () =>
      api<Partial<Record<string, WriteMode>>>("/api/api-tokens/modes/"),
  })
  const most = (tenantId && modes.data?.[tenantId]) || "full"
  const mode = lowestMode(picked, most)

  // Where the person may let a token read stored secrets.
  const secretTenants = useQuery({
    queryKey: ["api-tokens", "secret-tenants"],
    queryFn: () =>
      api<{ tenants: string[] }>("/api/api-tokens/secret-tenants/"),
  })
  const maySecrets = (id: string | null) =>
    !!id && !!secretTenants.data?.tenants.includes(id)
  const [secrets, setSecrets] = useState(false)
  const withSecrets = secrets && mode === "full" && maySecrets(tenantId)

  const create = useMutation({
    mutationFn: () =>
      proven(() =>
        api<ApiTokenCreated>("/api/api-tokens/", {
          method: "POST",
          body: JSON.stringify({
            name: name.trim(),
            tenant_id: tenantId,
            scope: mode,
            reads_secrets: withSecrets,
          }),
        })
      ),
    onSuccess: (t) => {
      setCreated(t)
      setName("")
      setSecrets(false)
      setCopied(false)
      qc.invalidateQueries({ queryKey: ["api-tokens"] })
    },
    onError: (err) => apiErrorToast(err),
  })

  const revoke = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/api-tokens/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["api-tokens"] })
      toast.success("Token revoked")
    },
    onError: (err) => apiErrorToast(err),
  })

  const allow = useMutation({
    mutationFn: ({ id, on }: { id: string; on: boolean }) =>
      proven(() =>
        api<ApiToken>(`/api/api-tokens/${id}/stored-secrets/`, {
          method: "POST",
          body: JSON.stringify({ allow: on }),
        })
      ),
    onSuccess: (t) => {
      void qc.invalidateQueries({ queryKey: ["api-tokens"] })
      toast.success(
        t.reads_secrets
          ? `${t.name} may read stored secrets`
          : `${t.name} can't read stored secrets any more`
      )
    },
    onError: (err) => apiErrorToast(err),
  })

  const rows = tokens.data?.results ?? []

  const columns: SimpleColumn<ApiToken>[] = [
    {
      id: "name",
      header: "Name",
      flex: true,
      cell: (t) => (
        <span className="flex min-w-0 items-center gap-1.5 font-medium">
          <KeyRound className="size-3.5 shrink-0 text-muted-foreground" />
          <span className="grid min-w-0">
            <span className="truncate">{t.name}</span>
            <span className="font-mono text-[11px] font-normal text-muted-foreground">
              {t.prefix}…
            </span>
          </span>
          {t.is_expired && (
            <Badge variant="secondary" className="text-[10px]">
              expired
            </Badge>
          )}
        </span>
      ),
    },
    {
      id: "tenant",
      header: "Tenant",
      cell: (t) => <span className="text-xs">{t.tenant.name}</span>,
    },
    {
      id: "scope",
      header: "Access",
      cell: (t) =>
        t.mode === t.scope ? (
          <WriteModeBadge mode={t.mode} />
        ) : (
          <Tooltip>
            <TooltipTrigger asChild>
              <span>
                <WriteModeBadge mode={t.mode} />
              </span>
            </TooltipTrigger>
            <TooltipContent>This tenant allows no more</TooltipContent>
          </Tooltip>
        ),
    },
    {
      id: "secrets",
      header: "Reads secrets",
      cell: (t) => {
        const box = (
          <Switch
            writes="POST /api/api-tokens/{}/stored-secrets/"
            checked={t.reads_secrets}
            disabled={
              allow.isPending ||
              (!t.reads_secrets &&
                (t.scope !== "full" || !maySecrets(t.tenant.id)))
            }
            aria-label={`${t.name} may read stored secrets`}
            onCheckedChange={(on) => allow.mutate({ id: t.id, on })}
          />
        )
        return t.reads_secrets && !t.secrets_now ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <span>{box}</span>
            </TooltipTrigger>
            <TooltipContent>Not allowed here at the moment</TooltipContent>
          </Tooltip>
        ) : (
          box
        )
      },
    },
    {
      id: "last_used",
      header: "Last used",
      cell: (t) => (
        <span className="text-xs text-muted-foreground">
          {t.last_used_at ? timeAgo(t.last_used_at) : "never"}
        </span>
      ),
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (t) => (
        <RowActions
          removes="DELETE /api/api-tokens/{}/"
          deleteLabel="Revoke"
          // Guard in the handler rather than disabling the button: one
          // in-flight revoke shouldn't make the row's action jump.
          onDelete={() => !revoke.isPending && revoke.mutate(t.id)}
        />
      ),
    },
  ]

  return (
    <SettingsCard
      title="API tokens"
      description={
        <>
          Long-lived keys for non-interactive callers (Ansible / AWX, scripts).
          A token acts as you, scoped to one tenant, and is shown only once. Use
          the header{" "}
          <span className="font-mono">Authorization: Token &lt;key&gt;</span>.
        </>
      }
    >
      {created && (
        <div className="min-w-0 rounded-md border border-emerald-300 bg-emerald-50 p-3 dark:border-emerald-900 dark:bg-emerald-950/40">
          <p className="text-xs font-medium text-emerald-800 dark:text-emerald-200">
            Copy your new token now - it won't be shown again.
          </p>
          <div className="mt-2 flex items-center gap-2">
            <code className="min-w-0 flex-1 truncate rounded bg-background px-2 py-1.5 font-mono text-xs">
              {created.key}
            </code>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                navigator.clipboard.writeText(created.key)
                setCopied(true)
              }}
            >
              {copied ? (
                <Check className="size-4" />
              ) : (
                <Copy className="size-4" />
              )}
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
        </div>
      )}

      <SimpleTable
        columns={columns}
        data={rows}
        getRowKey={(t) => t.id}
        empty="No tokens yet."
      />

      <div className="grid gap-3 rounded-lg border border-border p-3">
        <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
          <Field label="Name">
            <Input
              placeholder="awx-runner"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <FormCombobox
            label="Tenant"
            value={tenantId}
            onChange={setTenantId}
            options={(tenants.data?.results ?? []).map((t) => ({
              value: t.id,
              label: t.name,
            }))}
            placeholder="Pick a tenant"
            searchPlaceholder="Search tenants…"
            emptyText="No tenants."
          />
          <Button
            writes="POST /api/api-tokens/"
            onClick={() => create.mutate()}
            disabled={!name.trim() || !tenantId || create.isPending}
          >
            {create.isPending ? "Creating..." : "Create token"}
          </Button>
        </div>
        <WriteModeChoice
          label="What it may do"
          value={mode}
          onChange={setPicked}
          most={most}
        />
        {mode === "full" && maySecrets(tenantId) && (
          <FormCheckbox
            label="May read stored secrets"
            checked={secrets}
            onChange={setSecrets}
            hint="The passwords and keys you may reveal, for a push tool. Never your own logins. Each read is recorded with the token's name."
          />
        )}
      </div>
    </SettingsCard>
  )
}
