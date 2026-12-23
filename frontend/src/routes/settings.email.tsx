import { useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Field, FormCombobox } from "@/components/forms"
import { LinksMissing } from "@/components/settings/address-card"
import { EmailPreviewFrame } from "@/components/settings/email-preview-frame"
import { useTenantSettings } from "@/components/settings/levels"
import { EmailDigestCard } from "@/components/settings/monitoring-deployment"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import { MailServerCard } from "@/components/settings/mail-server-card"
import { SettingsCard, SettingsGrid } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export const Route = createFileRoute("/settings/email")({
  component: EmailPage,
})

function EmailPage() {
  const held = useSettingsScopes()
  return (
    <SettingsPage
      page="email"
      tabs={[
        {
          value: "delivery",
          label: "Delivery",
          cards: (
            <>
              {!held.deployment && <AddressMissing />}
              <SettingsGrid>
                <MailServerCard />
                <Shown card="email.digest">
                  <EmailDigestCard />
                </Shown>
              </SettingsGrid>
            </>
          ),
        },
        { value: "preview", label: "Preview", cards: <TemplatesCard /> },
      ]}
    />
  )
}

/** For those who can't set the address of Danbyte: that links are missing. */
function AddressMissing() {
  const held = useSettingsScopes()
  const q = useTenantSettings(held.tenant)
  return <LinksMissing linksTo={q.data?.deployment_defaults.links_to} />
}

function TemplatesCard() {
  const enabled = !!useDeploymentSettings().data?.email_enabled
  const [to, setTo] = useState("")
  const [key, setKey] = useState<string | null>(null)

  const templates = useQuery({
    queryKey: ["email-templates"],
    queryFn: () =>
      api<{ templates: { key: string; label: string; group: string }[] }>(
        "/api/deployment/email/templates/"
      ),
  })
  const list = templates.data?.templates ?? []
  const current = key ?? list[0]?.key ?? null

  const send = useMutation({
    mutationFn: (template: string) =>
      api<{ ok: boolean; to?: string; sent?: string[] }>(
        "/api/deployment/email/preview/",
        {
          method: "POST",
          body: JSON.stringify({ to: to || undefined, template }),
        }
      ),
    onSuccess: (r) =>
      toast.success(
        `Sent ${r.sent?.length ?? 0} example email${(r.sent?.length ?? 0) === 1 ? "" : "s"} to ${r.to}`
      ),
    onError: (err) => apiErrorToast(err),
  })

  return (
    <SettingsCard
      title="Email preview"
      description="Every email Danbyte sends, with example data."
      layout="plain"
    >
      <div className="grid gap-3">
        {list.length > 0 && current && (
          <div className="max-w-md">
            <FormCombobox
              label="Email"
              value={current}
              onChange={setKey}
              options={list.map((t) => ({
                value: t.key,
                label: `${t.group}: ${t.label}`,
              }))}
              searchPlaceholder="Search emails…"
              emptyText="No emails."
            />
          </div>
        )}
        {current && <EmailPreviewFrame key={current} template={current} />}
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Send to" className="min-w-64 flex-1">
            <Input
              type="email"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              placeholder="you@acme.com"
              className="font-mono text-[13px]"
            />
          </Field>
          <Button
            type="button"
            variant="secondary"
            onClick={() => current && send.mutate(current)}
            disabled={send.isPending || !enabled || !current}
          >
            {send.isPending ? "Sending…" : "Send this email"}
          </Button>
          <Button
            type="button"
            variant="ghost"
            onClick={() => send.mutate("all")}
            disabled={send.isPending || !enabled}
          >
            {`Send all ${list.length}`}
          </Button>
        </div>
        <p className="text-[11px] text-muted-foreground">
          The subject starts with <span className="font-mono">[Preview]</span>.
        </p>
      </div>
    </SettingsCard>
  )
}
