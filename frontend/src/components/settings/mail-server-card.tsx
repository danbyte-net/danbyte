import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { SiteOption, SiteSettingsPayload } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { FormCombobox } from "@/components/forms"
import { LevelCard, useMirrored } from "@/components/settings/levels"
import type { Level, LevelStore } from "@/components/settings/levels"
import { SmtpFields } from "@/components/settings/smtp-fields"
import type { SmtpValues } from "@/components/settings/smtp-fields"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

type Smtp = SmtpValues & Record<string, unknown>

const SENT: readonly (keyof SmtpValues)[] = [
  "email_enabled",
  "smtp_host",
  "smtp_port",
  "smtp_security",
  "smtp_username",
  "email_from",
]
/** Read to say that a password is saved; never sent. */
const READ = [...SENT, "smtp_password_set"] as const

/** The sites whose mail server this person may set, and the one picked. */
function useSiteStore() {
  const { me } = useMe()
  const held = useSettingsScopes()
  const qc = useQueryClient()
  const allowed = me.settings_sites ?? []
  const all = useQuery({
    queryKey: ["sites-picker"],
    queryFn: () => apiAll<SiteOption>("/api/sites/?picker=1"),
    staleTime: 10 * 60_000,
    enabled: held.site,
  })
  const sites = (all.data?.results ?? []).filter(
    (s) => allowed === "all" || allowed.includes(s.id)
  )
  const [picked, setPicked] = useState<string | null>(null)
  const site = sites.find((s) => s.id === picked) ?? sites.at(0)
  const url = `/api/sites/${site?.id}/settings/`
  const q = useQuery({
    queryKey: ["site-settings", site?.id],
    queryFn: () => api<SiteSettingsPayload>(url),
    enabled: !!site,
  })
  const read = (from: object) =>
    Object.fromEntries(
      READ.map((k) => [k, (from as Record<string, unknown>)[k]])
    ) as Smtp
  const store: LevelStore<Smtp> = {
    data: q.data && read(q.data),
    error: all.error ?? q.error,
    own: q.data?.override_email,
    defaults: q.data && {
      ...read(q.data.parent_defaults),
      smtp_password_set: false,
    },
    save: async (patch, own) => {
      const data = await api<SiteSettingsPayload>(url, {
        method: "PUT",
        body: JSON.stringify({
          ...patch,
          ...(own === undefined ? {} : { override_email: own }),
        }),
      })
      qc.setQueryData(["site-settings", site?.id], data)
    },
  }
  return { site, sites, pick: setPicked, store }
}

const TEST: Record<Exclude<Level, "site">, string> = {
  deployment: "/api/deployment/email/test/",
  tenant: "/api/tenant-settings/email/test/",
}

/** The mail server of the installation, a tenant or a site, and a test of it. */
export function MailServerCard() {
  const mirrored = useMirrored<Smtp>("override_email", READ)
  const { site, sites, pick, store } = useSiteStore()
  const held = useSettingsScopes()
  // Nobody has a site level without a site.
  const stores = {
    ...mirrored,
    tenant: {
      ...mirrored.tenant,
      // Whether the installation has a password says nothing here.
      defaults: mirrored.tenant.defaults && {
        ...mirrored.tenant.defaults,
        smtp_password_set: false,
      },
    },
    ...(site || (held.site && !held.tenant) ? { site: store } : {}),
  }
  return (
    <LevelCard<Smtp>
      title="Mail server"
      group="email"
      stores={stores}
      secret="smtp_password"
      site={{
        id: site?.id,
        name: site?.name,
        picker: sites.length > 1 && (
          <FormCombobox
            label="Site"
            labelHidden
            className="w-64"
            value={site?.id ?? null}
            onChange={pick}
            options={sites.map((s) => ({ value: s.id, label: s.name }))}
            searchPlaceholder="Search sites…"
            emptyText="No sites."
          />
        ),
      }}
      footer={(f) => (
        <TestMail
          key={f.level}
          endpoint={
            f.level === "site"
              ? `/api/sites/${site?.id}/settings/email/test/`
              : TEST[f.level]
          }
          blocked={
            f.dirty
              ? "Save first."
              : f.value.email_enabled
                ? undefined
                : "Email is off."
          }
        />
      )}
    >
      {(f) => (
        <SmtpFields
          value={f.value}
          onChange={f.set}
          password={f.secret}
          onPasswordChange={f.setSecret}
          passwordError={f.errors.smtp_password}
        />
      )}
    </LevelCard>
  )
}

/** Sends a mail through the server of this level. */
function TestMail({
  endpoint,
  blocked,
}: {
  endpoint: string
  /** Why it can't be sent now. */
  blocked?: string
}) {
  const { me } = useMe()
  const [to, setTo] = useState("")
  const test = useMutation({
    mutationFn: () =>
      api<{ ok: boolean; to?: string }>(endpoint, {
        method: "POST",
        body: JSON.stringify({ to: to || undefined }),
      }),
    onSuccess: (r) => toast.success(`Test email sent to ${r.to}`),
    onError: (err) => apiErrorToast(err),
  })
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <Input
        type="email"
        value={to}
        onChange={(e) => setTo(e.target.value)}
        placeholder={me.email || "name@example.com"}
        aria-label="Send test to"
        className="h-8 w-52 text-[13px]"
      />
      <Button
        type="button"
        size="sm"
        variant="outline"
        onClick={() => test.mutate()}
        disabled={test.isPending || !!blocked}
      >
        {test.isPending ? "Sending…" : "Send test"}
      </Button>
      {blocked && (
        <span className="text-[11px] text-muted-foreground">{blocked}</span>
      )}
    </div>
  )
}
