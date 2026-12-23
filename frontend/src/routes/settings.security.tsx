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
        Only administrators can open this page.
      </p>
    )
  }
  return (
    <div className="space-y-6">
      <SettingsHeader title="Security" />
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
      description="Where Danbyte stores passwords, keys and other secrets."
      onSave={() =>
        switching && leftCount > 0 ? setConfirmOpen(true) : doSave()
      }
      dirty={dirty}
      saving={savingKey === "secrets"}
    >
      <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Change secret store?</AlertDialogTitle>
            <AlertDialogDescription>
              {leftBehind
                .map(([kind, n]) => `${n} in ${labelOf(kind)}`)
                .join(", ")}{" "}
              are not moved. Danbyte can read them only while the old store
              stays set up. To move them, run{" "}
              <span className="font-mono">manage.py migrate_secret_store</span>.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              writes="PUT /api/deployment/email/"
              onClick={doSave}
            >
              Change
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <FormSelect
        label="Store"
        value={provider || null}
        onChange={(v) => setProvider(v ?? "")}
        noneLabel="None"
        info={
          <>
            Without a store, features that need a password or key do not work.
            Changing the store does not move what is already saved.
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
                    ? "Leave empty to keep the saved value"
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
          Saved secrets:{" "}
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
            How to change the key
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
      title="Allowed internal addresses"
      description="Danbyte blocks connections to internal addresses that users enter, for example for webhooks or a mail server. Add the addresses you use."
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
    >
      <Field
        label="Allowed addresses"
        hint="One IP address or prefix per line, such as 10.0.0.0/24. Addresses in DANBYTE_SSRF_ALLOWLIST on the server are allowed too."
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
        Everyone who can add a webhook or import can then reach these addresses.
        Add single addresses where you can.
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
      title="Notification channels"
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
    >
      <SettingsRow
        label="Timeout"
        hint="Seconds to wait for an answer."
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
        label="HTTP proxy"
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
        `Signed out ${r.ended} session${r.ended === 1 ? "" : "s"}. You must sign in again.`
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
      description="When users are signed out of Danbyte."
      onSave={() =>
        save.mutate({
          key: "sessions",
          patch: { session_idle_timeout_minutes: parsed },
        })
      }
      dirty={dirty}
      saving={savingKey === "sessions"}
      footer={
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button size="sm" variant="destructive" disabled={endAll.isPending}>
              {endAll.isPending ? "Signing out…" : "Sign everyone out"}
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Sign everyone out?</AlertDialogTitle>
              <AlertDialogDescription>
                All users must sign in again, also you. API tokens keep working.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction
                writes="POST /api/deployment/end-all-sessions/"
                onClick={() => endAll.mutate()}
              >
                Sign everyone out
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      }
    >
      <FormText
        label="Sign out after (minutes without activity)"
        type="number"
        value={timeout}
        onChange={setTimeoutMins}
        hint="0 = never."
      />
    </SettingsCard>
  )
}

const TERMINAL_LIMITS = [
  ["ssh_terminal_per_person", "Terminals per user", ""],
  ["ssh_terminal_total", "Terminals in total", ""],
  ["ssh_terminal_idle_minutes", "Close after (minutes without input)", ""],
  ["ssh_terminal_max_minutes", "Longest time open (minutes)", ""],
  [
    "ssh_terminal_keep_minutes",
    "Wait after page reload (minutes)",
    "The terminal stays open this long if the page is closed or reloaded. 0 closes it at once.",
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
      title="SSH terminal"
      description="Open an SSH session to a device or VM from the browser."
      onSave={() => save.mutate({ key: "ssh_terminal", patch })}
      dirty={Object.keys(patch).length > 0}
      saving={savingKey === "ssh_terminal"}
    >
      <FormCheckbox
        label="Allow the SSH terminal"
        checked={enabled}
        onChange={setEnabled}
        hint="Users need the connect permission on the device or VM. Every session is in the change log. Off closes open terminals."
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
