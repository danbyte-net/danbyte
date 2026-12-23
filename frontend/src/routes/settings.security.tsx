import { createFileRoute } from "@tanstack/react-router"
import { useEffect, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"

import { api, type SecretStoreField, type SecretStoreProvider } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { docsUrl } from "@/lib/docs"
import { useMe } from "@/lib/use-me"
import { Field, FormCheckbox, FormSelect, FormText } from "@/components/forms"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog"
import { ChatModelCard } from "@/components/settings/chat-model-card"
import {
  SettingsCard,
  SettingsGrid,
  SettingsRow,
  SettingsHeader,
} from "@/components/settings/settings-card"
import { OpenTerminals } from "@/components/open-terminals"
import { PersonalLoginsRules } from "@/components/settings/personal-logins-rules"
import { ProveSettingCard } from "@/components/settings/prove-setting-card"
import { TokenSecretsCard } from "@/components/settings/token-secrets-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"

export const Route = createFileRoute("/settings/security")({
  component: SecurityPage,
})

function SecurityPage() {
  const { canManageDeployment, isLoading } = useMe()
  if (isLoading)
    return <p className="text-sm text-muted-foreground">Loading…</p>
  if (!canManageDeployment) {
    return (
      <p className="text-sm text-muted-foreground">
        You need the <span className="font-mono">users.manage</span> permission
        to manage deployment security settings.
      </p>
    )
  }
  return (
    <div className="space-y-6">
      <SettingsHeader title="Security">
        Where private keys live, and which internal hosts the server may reach.
      </SettingsHeader>
      <SettingsGrid>
        <SessionsCard />
        <SecretStoreCard />
        <OutboundCard />
        <DeliveryCard />
        <SshTerminalCard />
        <ProveSettingCard />
        <PersonalLoginsRules />
        <TokenSecretsCard />
        <ChatModelCard />
      </SettingsGrid>
    </div>
  )
}

type FieldValue = string | boolean

function fieldDefault(f: SecretStoreField): FieldValue {
  if (f.type === "checkbox") return f.default === true
  if (f.type === "password") return ""
  return typeof f.default === "string" ? f.default : ""
}

function storedValue(
  data: Record<string, unknown>,
  f: SecretStoreField
): FieldValue {
  if (f.type === "password") return ""
  const v = data[f.name]
  if (f.type === "checkbox") return typeof v === "boolean" ? v : fieldDefault(f)
  return typeof v === "string" ? v : String(fieldDefault(f))
}

function SecretStoreCard() {
  const { data, save, savingKey, fieldErrors } = useDeploymentSettings()
  const providers = useQuery({
    queryKey: ["secret-store-providers"],
    queryFn: () =>
      api<{
        providers: SecretStoreProvider[]
        monitoring_keys?: number
        secret_counts?: Record<string, number>
      }>("/api/deployment/secret-stores/"),
    staleTime: 60_000,
  })
  const [provider, setProvider] = useState("")
  const [values, setValues] = useState<Record<string, FieldValue>>({})
  const [confirmOpen, setConfirmOpen] = useState(false)

  const list = providers.data?.providers ?? []
  const keyCount = providers.data?.monitoring_keys
  const counts = Object.entries(providers.data?.secret_counts ?? {}).filter(
    ([, n]) => n > 0
  )
  const labelOf = (kind: string) =>
    list.find((p) => p.kind === kind)?.label ?? (kind || "Unknown")
  const selected = list.find((p) => p.kind === provider)
  const stored = (data ?? {}) as unknown as Record<string, unknown>

  useEffect(() => {
    if (!data) return
    setProvider(data.secrets_provider ?? "")
    const next: Record<string, FieldValue> = {}
    for (const p of list)
      for (const f of p.fields) next[f.name] = storedValue(stored, f)
    setValues(next)
    // `stored` is derived from `data`; `list` changes only on first load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, list.length])

  if (!data) return null

  const fields = selected?.fields ?? []
  const patch: Record<string, unknown> = { secrets_provider: provider }
  let dirty = provider !== (data.secrets_provider ?? "")
  for (const f of fields) {
    const v = values[f.name] ?? fieldDefault(f)
    if (f.type === "password") {
      if (v) {
        patch[f.name] = v
        dirty = true
      }
      continue
    }
    patch[f.name] = f.type === "text" && typeof v === "string" ? v.trim() : v
    if (v !== storedValue(stored, f)) dirty = true
  }

  const setValue = (name: string, v: FieldValue) =>
    setValues((prev) => ({ ...prev, [name]: v }))

  const switching = provider !== data.secrets_provider
  // Secrets that stay behind in another store when this switch is saved.
  const leftBehind = counts.filter(([kind]) => kind !== provider)
  const leftCount = leftBehind.reduce((sum, [, n]) => sum + n, 0)
  const doSave = () => save.mutate({ key: "secrets", patch })

  return (
    <SettingsCard
      title="Secret store"
      description="Where Danbyte keeps the secrets it manages: device and shared credentials, PSKs and keys, CSR and ACME private keys."
      onSave={() =>
        switching && leftCount > 0 ? setConfirmOpen(true) : doSave()
      }
      dirty={dirty}
      saving={savingKey === "secrets"}
      saveLabel="Save secret store"
    >
      <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Switch secret store?</AlertDialogTitle>
            <AlertDialogDescription>
              {leftBehind
                .map(([kind, n]) => `${n} in ${labelOf(kind)}`)
                .join(", ")}{" "}
              stay where they are. They remain readable while that store stays
              configured. Move them with{" "}
              <span className="font-mono">manage.py migrate_secret_store</span>.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              writes="PUT /api/deployment/email/"
              onClick={doSave}
            >
              Switch
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <FormSelect
        label="Provider"
        value={provider || null}
        onChange={(v) => setProvider(v ?? "")}
        noneLabel="Disabled"
        info={
          <>
            Where Danbyte keeps credentials, PSKs and private keys.
            Deployment-wide on purpose - it decides where the
            organisation&apos;s secrets live. <b>Disabled</b> turns every
            feature that needs one off. Switching moves nothing: each secret is
            read from the store it was written to while that store stays
            configured.
            {list.map((p) => (
              <span key={p.kind}>
                <br />
                <b>{p.label}</b>: {p.description}
              </span>
            ))}
          </>
        }
        options={list.map((p) => ({ value: p.kind, label: p.label }))}
      />
      {selected && fields.length > 0 && (
        <div className="space-y-3 rounded-md border border-border p-3">
          {fields.map((f) => {
            const v = values[f.name] ?? fieldDefault(f)
            if (f.type === "checkbox") {
              return (
                <FormCheckbox
                  key={f.name}
                  label={f.label}
                  checked={v === true}
                  onChange={(c) => setValue(f.name, c)}
                  hint={f.hint}
                />
              )
            }
            const isSet = f.set_flag ? stored[f.set_flag] === true : false
            return (
              <FormText
                key={f.name}
                label={f.label}
                value={typeof v === "string" ? v : ""}
                onChange={(t) => setValue(f.name, t)}
                type={f.type === "password" ? "password" : undefined}
                error={fieldErrors[f.name]}
                hint={
                  f.type === "password" && isSet
                    ? "set - blank keeps current"
                    : f.warn_http &&
                        typeof v === "string" &&
                        v.trim().toLowerCase().startsWith("http://")
                      ? f.warn_http
                      : f.hint
                }
                placeholder={
                  f.type === "password" && isSet ? "••••••" : f.placeholder
                }
              />
            )
          })}
        </div>
      )}
      {counts.length > 0 && (
        <p className="text-[11px] text-muted-foreground">
          Secrets:{" "}
          {counts.map(([kind, n]) => `${labelOf(kind)} ${n}`).join(" · ")}
        </p>
      )}
      {keyCount !== undefined && (
        <p className="text-[11px] text-muted-foreground">
          {keyCount === 1
            ? "1 encryption key configured"
            : `${keyCount} encryption keys configured`}{" "}
          ·{" "}
          <a
            className="link"
            href={docsUrl("reference/settings/#rotating-the-monitoring-key")}
            target="_blank"
            rel="noreferrer"
          >
            Docs
          </a>
        </p>
      )}
    </SettingsCard>
  )
}

function OutboundCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [list, setList] = useState("")

  useEffect(() => {
    if (data) setList((data.ssrf_allowlist ?? []).join("\n"))
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Outbound connections"
      description="Internal hosts the server may reach despite the SSRF guard - e.g. an internal NetBox for the importer, or an internal SMTP relay."
      onSave={() =>
        save.mutate({
          key: "ssrf",
          patch: {
            ssrf_allowlist: list
              .split("\n")
              .map((s) => s.trim())
              .filter(Boolean),
          },
        })
      }
      dirty={list !== (data.ssrf_allowlist ?? []).join("\n")}
      saving={savingKey === "ssrf"}
      saveLabel="Save allowlist"
    >
      <Field
        label="Allowed addresses / CIDRs"
        hint="One per line, e.g. 10.0.0.100 or 10.0.0.0/24. Merged with DANBYTE_SSRF_ALLOWLIST."
      >
        <textarea
          value={list}
          onChange={(e) => setList(e.target.value)}
          rows={4}
          spellCheck={false}
          placeholder={"10.0.0.100\n192.168.10.0/24"}
          className="w-full rounded-md border border-input bg-transparent p-2 font-mono text-[12px] leading-relaxed outline-none focus-visible:ring-1 focus-visible:ring-ring"
        />
      </Field>
      <p className="text-[11px] text-muted-foreground">
        The guard stops tenant-supplied URLs (NetBox imports, webhooks, SMTP
        relays) from reaching loopback, cloud-metadata, and private ranges.
        Entries here punch specific holes - keep it as narrow as possible.
      </p>
    </SettingsCard>
  )
}

/** Moved here from the Email page (#51): these apply to every transport -
 * Slack, Teams, Discord, PagerDuty, webhooks and mail alike - so filing them
 * under email was misleading, and it was the reason that page could not save
 * per card. The address links start with is on the Email page, beside the
 * mails that lack a button without it. */
function DeliveryCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [timeout, setWebhookTimeout] = useState("0")
  const [proxy, setProxy] = useState("")

  useEffect(() => {
    if (data) {
      setWebhookTimeout(String(data.webhook_timeout))
      setProxy(data.outbound_proxy)
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Outbound delivery"
      description="For Slack, Teams, Discord, PagerDuty and webhooks. Email does not use these settings."
      layout="rows"
      onSave={() =>
        save.mutate({
          key: "delivery",
          patch: {
            webhook_timeout: Number(timeout) || 0,
            outbound_proxy: proxy.trim(),
          },
        })
      }
      dirty={
        timeout !== String(data.webhook_timeout) ||
        proxy !== data.outbound_proxy
      }
      saving={savingKey === "delivery"}
      saveLabel="Save delivery"
    >
      <SettingsRow
        label="Webhook timeout"
        hint="Seconds to wait for an outbound call."
        htmlFor="delivery-timeout"
      >
        <Input
          id="delivery-timeout"
          type="number"
          value={timeout}
          onChange={(e) => setWebhookTimeout(e.target.value)}
          className="max-w-28 font-mono text-[13px]"
        />
      </SettingsRow>
      <SettingsRow
        label="Outbound proxy"
        hint="Empty connects directly."
        htmlFor="delivery-proxy"
      >
        <Input
          id="delivery-proxy"
          value={proxy}
          onChange={(e) => setProxy(e.target.value)}
          placeholder="http://proxy:3128"
          className="font-mono text-[13px]"
        />
      </SettingsRow>
    </SettingsCard>
  )
}

function SessionsCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [timeout, setTimeoutMins] = useState("0")

  useEffect(() => {
    if (data) setTimeoutMins(String(data.session_idle_timeout_minutes ?? 0))
  }, [data])

  const endAll = useMutation({
    mutationFn: () =>
      api<{ ended: number }>("/api/deployment/end-all-sessions/", {
        method: "POST",
      }),
    onSuccess: (r) => {
      toast.success(
        `Signed out ${r.ended} session${r.ended === 1 ? "" : "s"} - you'll be asked to sign in again.`
      )
      // The caller's own session is gone now; bounce to a clean login.
      setTimeout(() => {
        window.location.href = "/login"
      }, 1200)
    },
    onError: (e) => apiErrorToast(e),
  })

  if (!data) return null
  const parsed = Math.max(0, Math.floor(Number(timeout) || 0))
  const dirty = parsed !== (data.session_idle_timeout_minutes ?? 0)
  return (
    <SettingsCard
      title="Sessions"
      description="Idle sign-out and an emergency switch to end every active session."
      onSave={() =>
        save.mutate({
          key: "sessions",
          patch: { session_idle_timeout_minutes: parsed },
        })
      }
      dirty={dirty}
      saving={savingKey === "sessions"}
      saveLabel="Save session settings"
      footer={
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button size="sm" variant="destructive" disabled={endAll.isPending}>
              {endAll.isPending ? "Ending…" : "End all sessions"}
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>End all sessions?</AlertDialogTitle>
              <AlertDialogDescription>
                Every signed-in user - including you - will be logged out and
                must sign in again. API tokens keep working. Use this after a
                suspected compromise or a permissions change.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction
                writes="POST /api/deployment/end-all-sessions/"
                onClick={() => endAll.mutate()}
              >
                End all sessions
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      }
    >
      <FormText
        label="Idle timeout (minutes)"
        type="number"
        value={timeout}
        onChange={setTimeoutMins}
        hint="Sign a user out after this many minutes without activity. Each request resets the timer. 0 = no idle timeout."
      />
    </SettingsCard>
  )
}

const TERMINAL_LIMITS = [
  ["ssh_terminal_per_person", "Open sessions per person", ""],
  ["ssh_terminal_total", "Open sessions in all", ""],
  ["ssh_terminal_idle_minutes", "End without input after (minutes)", ""],
  ["ssh_terminal_max_minutes", "Longest session (minutes)", ""],
  [
    "ssh_terminal_keep_minutes",
    "Keep after a reload (minutes)",
    "How long a session waits for its page to come back. 0 ends it with the page.",
  ],
] as const

function SshTerminalCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [enabled, setEnabled] = useState(false)
  const [limits, setLimits] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!data) return
    setEnabled(data.ssh_terminal_enabled)
    setLimits(
      Object.fromEntries(TERMINAL_LIMITS.map(([k]) => [k, String(data[k])]))
    )
  }, [data])

  if (!data) return null
  const changed = Object.fromEntries(
    TERMINAL_LIMITS.filter(
      ([k]) => k in limits && limits[k] !== String(data[k])
    ).map(([k]) => [k, Number(limits[k])])
  )
  const patch = {
    ...changed,
    ...(enabled !== data.ssh_terminal_enabled && {
      ssh_terminal_enabled: enabled,
    }),
  }
  return (
    <SettingsCard
      title="In-browser SSH terminal"
      description="Let operators open a device shell from the browser, brokered by Danbyte."
      onSave={() => save.mutate({ key: "ssh_terminal", patch })}
      dirty={Object.keys(patch).length > 0}
      saving={savingKey === "ssh_terminal"}
      saveLabel="Save terminal setting"
    >
      <FormCheckbox
        label="Enable the in-browser SSH terminal"
        checked={enabled}
        onChange={setEnabled}
        hint="Off by default. When on, a user with the 'connect' permission on devices or virtual machines can open an SSH session to one through Danbyte. Each session verifies the host's SSH host key, uses a stored credential without exposing it, and is audited. Switching it off ends open sessions."
      />
      {enabled && (
        <div className="grid gap-3 sm:grid-cols-2">
          {TERMINAL_LIMITS.map(([k, label, hint]) => (
            <FormText
              key={k}
              label={label}
              type="number"
              value={limits[k] ?? ""}
              onChange={(v) => setLimits((l) => ({ ...l, [k]: v }))}
              hint={hint || undefined}
            />
          ))}
        </div>
      )}
      <p className="text-[11px] text-muted-foreground">
        A high-trust capability: it bridges the browser to a device shell. Grant
        the <span className="font-mono">connect</span> verb narrowly, and record
        each host&apos;s SSH host key so sessions can be verified.
      </p>
      {data.ssh_terminal_enabled && (
        <OpenTerminals
          heading={(title, table) => (
            <div className="space-y-2">
              <h3 className="text-sm font-medium">{title}</h3>
              {table}
            </div>
          )}
        />
      )}
    </SettingsCard>
  )
}
