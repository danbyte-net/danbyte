import { useEffect, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { TenantSettings } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { useUrlEnum } from "@/lib/use-url-state"
import { openingScope } from "@/lib/settings-catalog"
import { FormCheckbox } from "@/components/forms"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import {
  PeoplePagesField,
  PeopleVisibilityField,
  peopleVisibilityLabel,
} from "@/components/settings/people-visibility"
import { SeparationDeploymentCards } from "@/components/settings/separation-deployment"
import {
  SettingsCard,
  SettingsGrid,
  SettingsHeader,
} from "@/components/settings/settings-card"

export const Route = createFileRoute("/settings/separation")({
  component: SeparationPage,
})

const SCOPES = ["deployment", "tenant"] as const
type Scope = (typeof SCOPES)[number]

/** Site separation and delegation, at both scopes (#51).
 *
 * Kept as its own page rather than folded into tenant policy: it governs a
 * security boundary, and something easy to change by accident should be
 * somewhere you went on purpose. */
function SeparationPage() {
  const { canManage, canManageDeployment, isLoading } = useMe()
  const allowed = SCOPES.filter((s) =>
    s === "deployment" ? canManageDeployment : canManage
  )
  const [scope, setScope] = useUrlEnum<Scope>(
    "scope",
    openingScope("separation", allowed) ?? "tenant",
    SCOPES
  )

  if (isLoading)
    return <p className="text-sm text-muted-foreground">Loading…</p>
  if (allowed.length === 0)
    return (
      <p className="text-sm text-muted-foreground">
        Only tenant administrators can open this page.
      </p>
    )

  const active = allowed.includes(scope) ? scope : allowed[0]

  return (
    <div className="space-y-4">
      <SettingsHeader title="Separation">
        What users with access to only some sites can see and do.
      </SettingsHeader>

      {allowed.length > 1 && (
        <SegmentedTabs
          items={[
            { value: "deployment", label: "All tenants" },
            { value: "tenant", label: "This tenant" },
          ]}
          value={active}
          onValueChange={setScope}
          className="mb-4"
        />
      )}

      {active === "deployment" ? (
        <SeparationDeploymentCards />
      ) : (
        <TenantSeparation />
      )}
    </div>
  )
}

/** The tenant's own override of each group.
 *
 * These two cards used to live on the tenant General page under one
 * page-wide save; each owns its save now, so turning separation on cannot
 * quietly write a UI-policy edit made ten minutes earlier. */
function TenantSeparation() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["tenant-settings"],
    queryFn: () => api<TenantSettings>("/api/tenant-settings/"),
  })
  const [form, setForm] = useState<TenantSettings | null>(null)

  useEffect(() => {
    if (q.data) setForm(q.data)
  }, [q.data])

  const save = useMutation({
    mutationFn: (patch: Partial<TenantSettings>) =>
      api<TenantSettings>("/api/tenant-settings/", {
        method: "PUT",
        body: JSON.stringify(patch),
      }),
    onSuccess: (data) => {
      setForm(data)
      qc.setQueryData(["tenant-settings"], data)
      void qc.invalidateQueries({ queryKey: ["me"] })
      toast.success("Saved")
    },
    onError: (err) => apiErrorToast(err),
  })

  if (q.isError) return <QueryError error={q.error} />
  if (!form || !q.data)
    return <p className="text-sm text-muted-foreground">Loading…</p>

  const dep = form.deployment_defaults
  const server = q.data
  const set = <TKey extends keyof TenantSettings>(
    k: TKey,
    v: TenantSettings[TKey]
  ) => setForm({ ...form, [k]: v })

  return (
    <SettingsGrid>
      <SettingsCard
        title="Site separation"
        inherit={{
          overridden: form.override_separation,
          onChange: (v) => set("override_separation", v),
          summary: (
            <span>
              Only own sites in forms{" "}
              {dep.enhanced_site_separation ? "on" : "off"}, settings per site{" "}
              {dep.allow_site_settings ? "on" : "off"}, names:{" "}
              {peopleVisibilityLabel(dep.people_visibility)}, user pages{" "}
              {dep.people_pages ? "on" : "off"}
            </span>
          ),
        }}
        onSave={() =>
          save.mutate({
            override_separation: form.override_separation,
            enhanced_site_separation: form.enhanced_site_separation,
            allow_site_settings: form.allow_site_settings,
            people_visibility: form.people_visibility,
            people_pages: form.people_pages,
          })
        }
        dirty={
          form.override_separation !== server.override_separation ||
          form.enhanced_site_separation !== server.enhanced_site_separation ||
          form.allow_site_settings !== server.allow_site_settings ||
          form.people_visibility !== server.people_visibility ||
          form.people_pages !== server.people_pages
        }
        saving={save.isPending}
      >
        <FormCheckbox
          label="Offer users only their own sites in forms"
          checked={form.enhanced_site_separation}
          onChange={(v) => set("enhanced_site_separation", v)}
          hint="For users who can change only some sites. New objects get their site. What they can see does not change."
        />
        <FormCheckbox
          label="Site administrators can change settings of their site"
          checked={form.allow_site_settings}
          onChange={(v) => set("allow_site_settings", v)}
          hint="Site administrators are users who can edit the site or have the site settings permission. They can set the mail server of the site."
        />
        <PeopleVisibilityField
          value={form.people_visibility}
          onChange={(v) => set("people_visibility", v)}
        />
        <PeoplePagesField
          value={form.people_pages}
          onChange={(v) => set("people_pages", v)}
        />
      </SettingsCard>

      <SettingsCard
        title="Site access"
        inherit={{
          overridden: form.override_sharing,
          onChange: (v) => set("override_sharing", v),
          summary: (
            <span>
              Site administrators can give read access:{" "}
              {dep.allow_site_editor_delegation ? "on" : "off"}
            </span>
          ),
        }}
        onSave={() =>
          save.mutate({
            override_sharing: form.override_sharing,
            allow_site_editor_delegation: form.allow_site_editor_delegation,
          })
        }
        dirty={
          form.override_sharing !== server.override_sharing ||
          form.allow_site_editor_delegation !==
            server.allow_site_editor_delegation
        }
        saving={save.isPending}
      >
        <FormCheckbox
          label="Site administrators can give others read access to their site"
          checked={form.allow_site_editor_delegation}
          onChange={(v) => set("allow_site_editor_delegation", v)}
          hint="Only read access, and only to sites they can edit themselves."
        />
      </SettingsCard>

      <SettingsCard
        title="Deliveries"
        onSave={() =>
          save.mutate({ sites_may_send: form.sites_may_send ?? true })
        }
        dirty={
          (form.sites_may_send ?? true) !== (server.sites_may_send ?? true)
        }
        saving={save.isPending}
      >
        <FormCheckbox
          label="Every site can send to every other site"
          checked={form.sites_may_send ?? true}
          onChange={(v) => set("sites_may_send", v)}
          info="Off: the sender must also be allowed to change devices at the site that receives them."
        />
      </SettingsCard>
    </SettingsGrid>
  )
}
