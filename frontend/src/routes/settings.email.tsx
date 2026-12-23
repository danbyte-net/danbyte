import { useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { Field, FormCombobox } from "@/components/forms"
import { Loading } from "@/components/loading"
import { AddressCard, LinksMissing } from "@/components/settings/address-card"
import { EmailPreviewFrame } from "@/components/settings/email-preview-frame"
import { useTenantSettings } from "@/components/settings/levels"
import { MailServerCard } from "@/components/settings/mail-server-card"
import {
  SettingsCard,
  SettingsGrid,
  SettingsHeader,
} from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export const Route = createFileRoute("/settings/email")({
  component: EmailPage,
})

/** The mail server at every level that can have its own, Danbyte's address, and
 * the mails themselves. */
function EmailPage() {
  const { isLoading } = useMe()
  const held = useSettingsScopes()
  if (isLoading) return <Loading />
  if (!held.deployment && !held.tenant && !held.site)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  return (
    <div className="space-y-4">
      <SettingsHeader title="Email" />
      {!held.deployment && <AddressMissing />}
      <SettingsGrid>
        <MailServerCard />
        {held.deployment && <AddressCard />}
      </SettingsGrid>
      {/* Full width: the mail itself is 600px wide and wants the room. */}
      {held.deployment && <TemplatesCard />}
    </div>
  )
}

/** For those who can't set Danbyte's address: that links are missing. */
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
        `Sent ${r.sent?.length ?? 0} preview email${
          (r.sent?.length ?? 0) === 1 ? "" : "s"
        } to ${r.to}`
      ),
    onError: (err) => apiErrorToast(err),
  })

  return (
    <SettingsCard
      title="Templates"
      description="Every email Danbyte sends, rendered with example data exactly as a recipient sees it. Send one to yourself to check it in a real mail client."
      layout="plain"
    >
      <div className="grid gap-3">
        {list.length > 0 && current && (
          <div className="max-w-md">
            <FormCombobox
              label="Mail"
              value={current}
              onChange={setKey}
              options={list.map((t) => ({
                value: t.key,
                label: `${t.group}: ${t.label}`,
              }))}
              searchPlaceholder="Search mails…"
              emptyText="No mail found."
            />
          </div>
        )}
        {current && <EmailPreviewFrame key={current} template={current} />}
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Recipient" className="min-w-64 flex-1">
            <Input
              type="email"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              placeholder="you@acme.com (defaults to your account email)"
              className="font-mono text-[13px]"
            />
          </Field>
          <Button
            type="button"
            variant="secondary"
            onClick={() => current && send.mutate(current)}
            disabled={send.isPending || !enabled || !current}
          >
            {send.isPending ? "Sending…" : "Send this one"}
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
          Subjects are prefixed with{" "}
          <span className="font-mono">[Preview]</span>. Uses the relay for the
          scope you are in.
        </p>
      </div>
    </SettingsCard>
  )
}
