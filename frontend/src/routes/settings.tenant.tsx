import { useEffect, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { Rocket } from "lucide-react"

import { api, type TenantSettings } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { openSetupWizard } from "@/components/setup/setup-wizard"
import { FormText } from "@/components/forms"
import {
  SettingsCard,
  SettingsHeader,
} from "@/components/settings/settings-card"
import { QueryError } from "@/components/query-error"
import { ApprovalRulesCard } from "@/components/change-sets/approval-rules"
import { WriteModeCard } from "@/components/settings/write-mode-card"
import { ReportCoverCard } from "@/components/settings/report-cover-card"
import { VulnerabilityPolicyCard } from "@/components/vulnerabilities/policy-card"
import { Loading } from "@/components/loading"
import { apiErrorToast } from "@/lib/api-toast"

export const Route = createFileRoute("/settings/tenant")({
  component: TenantGeneralPage,
})

/** "DWG, .bin" → ["bin", "dwg"], the shape the server stores. */
function parseExtensions(text: string): string[] {
  const out = text
    .split(",")
    .map((e) => e.trim().replace(/^\./, "").toLowerCase())
    .filter(Boolean)
  return [...new Set(out)].sort()
}

function TenantGeneralPage() {
  const { canManage, isLoading } = useMe()
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["tenant-settings"],
    queryFn: () => api<TenantSettings>("/api/tenant-settings/"),
    enabled: canManage,
  })

  const [form, setForm] = useState<TenantSettings | null>(null)
  const [extText, setExtText] = useState("")
  useEffect(() => {
    if (q.data) {
      setForm(q.data)
      setExtText((q.data.document_extra_extensions ?? []).join(", "))
    }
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
      // human-ids / share flags flow through /api/me/ and the device form.
      qc.invalidateQueries({ queryKey: ["me"] })
      qc.invalidateQueries({ queryKey: ["device-field-visibility"] })
      toast.success("Saved")
    },
    onError: (err) => apiErrorToast(err),
  })

  if (isLoading) return <Loading />
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">Tenant admin required.</p>
    )
  if (q.isError) return <QueryError error={q.error} />
  if (!form) return <Loading />

  const set = <K extends keyof TenantSettings>(
    key: K,
    value: TenantSettings[K]
  ) => setForm((f) => (f ? { ...f, [key]: value } : f))

  const server = q.data
  return (
    <div className="max-w-5xl space-y-4">
      <SettingsHeader title="Tenant policy">
        Rules for this tenant. A card left on its deployment default follows
        whatever a deployment admin sets.
      </SettingsHeader>

      <SettingsCard
        title="First-time setup"
        description="Run the setup wizard again with this tenant's current choices."
        layout="plain"
        footer={
          <Button type="button" variant="outline" onClick={openSetupWizard}>
            <Rocket className="h-3.5 w-3.5" /> Re-run setup
          </Button>
        }
      >
        <></>
      </SettingsCard>

      <ApprovalRulesCard
        fields={form.change_set_fields}
        saving={save.isPending}
        onSaveFields={(patch) => save.mutate(patch)}
      />

      <WriteModeCard
        form={form}
        server={server}
        onChange={set}
        onSave={(patch) => save.mutate(patch)}
        saving={save.isPending}
      />

      <SettingsCard
        title="Rack capacity"
        description="Where space, power and port fill turns amber and red."
        layout="plain"
        onSave={() =>
          save.mutate(
            {
              capacity_warn_pct: Number(form.capacity_warn_pct),
              capacity_critical_pct: Number(form.capacity_critical_pct),
            },
            // The levels reach every rack surface through /api/me/.
            { onSuccess: () => qc.invalidateQueries({ queryKey: ["me"] }) }
          )
        }
        dirty={
          !!server &&
          (Number(form.capacity_warn_pct) !== server.capacity_warn_pct ||
            Number(form.capacity_critical_pct) !== server.capacity_critical_pct)
        }
        saving={save.isPending}
        saveLabel="Save rack capacity"
      >
        <div className="grid gap-4 sm:max-w-md sm:grid-cols-2">
          <FormText
            label="Warning level"
            hint="%"
            info="Racks, the rack page, floor plans and the site Capacity tab colour a figure amber above this share."
            type="number"
            min={1}
            max={99}
            value={String(form.capacity_warn_pct)}
            onChange={(v) => set("capacity_warn_pct", v === "" ? 0 : Number(v))}
          />
          <FormText
            label="Critical level"
            hint="%"
            info="Red above this share. Must be above the warning level."
            type="number"
            min={2}
            max={100}
            value={String(form.capacity_critical_pct)}
            onChange={(v) =>
              set("capacity_critical_pct", v === "" ? 0 : Number(v))
            }
          />
        </div>
      </SettingsCard>

      <SettingsCard
        title="Support coverage"
        description="When a device's support or warranty reads as Expiring."
        layout="plain"
        onSave={() =>
          save.mutate({
            coverage_warning_days: Number(form.coverage_warning_days),
          })
        }
        dirty={
          !!server &&
          Number(form.coverage_warning_days) !== server.coverage_warning_days
        }
        saving={save.isPending}
        saveLabel="Save support coverage"
      >
        <div className="grid gap-4 sm:max-w-md sm:grid-cols-2">
          <FormText
            label="Warning window"
            hint="days"
            info="Coverage that ends within this many days reads as Expiring, and its contracts are announced to their channels."
            type="number"
            min={1}
            max={730}
            value={String(form.coverage_warning_days ?? "")}
            onChange={(v) =>
              set("coverage_warning_days", v === "" ? 0 : Number(v))
            }
          />
        </div>
      </SettingsCard>

      <SettingsCard
        title="Document file types"
        description="File types documents may have besides the built-in ones."
        layout="plain"
        onSave={() =>
          save.mutate({ document_extra_extensions: parseExtensions(extText) })
        }
        dirty={
          !!server &&
          parseExtensions(extText).join(",") !==
            (server.document_extra_extensions ?? []).join(",")
        }
        saving={save.isPending}
        saveLabel="Save file types"
      >
        <div className="grid gap-4 sm:max-w-md">
          <FormText
            label="Extra extensions"
            info={`Comma-separated. Built in: ${(server?.document_builtin_extensions ?? []).join(", ")}. Executables, scripts, HTML and SVG are never allowed.`}
            placeholder="dwg, bin"
            mono
            value={extText}
            onChange={setExtText}
          />
        </div>
      </SettingsCard>

      <SettingsCard
        title="Stored configs"
        description="How long stored device config versions are kept."
        layout="plain"
        onSave={() =>
          save.mutate({
            config_retention_days: form.config_retention_days || null,
            config_retention_versions: form.config_retention_versions || null,
          })
        }
        dirty={
          !!server &&
          ((form.config_retention_days || null) !==
            server.config_retention_days ||
            (form.config_retention_versions || null) !==
              server.config_retention_versions)
        }
        saving={save.isPending}
        saveLabel="Save retention"
      >
        <div className="grid gap-4 sm:max-w-md sm:grid-cols-2">
          <FormText
            label="Keep for"
            hint="days"
            info="Versions older than this are deleted each night. Empty keeps them all. A device's newest version is always kept."
            type="number"
            min={1}
            max={36500}
            placeholder="Forever"
            value={String(form.config_retention_days ?? "")}
            onChange={(v) =>
              set("config_retention_days", v === "" ? null : Number(v))
            }
          />
          <FormText
            label="Keep at most"
            hint="versions"
            info="Per device, the newest first. Empty keeps them all."
            type="number"
            min={1}
            max={10000}
            placeholder="All"
            value={String(form.config_retention_versions ?? "")}
            onChange={(v) =>
              set("config_retention_versions", v === "" ? null : Number(v))
            }
          />
        </div>
      </SettingsCard>

      <VulnerabilityPolicyCard />

      {server && <ReportCoverCard settings={server} />}
    </div>
  )
}
