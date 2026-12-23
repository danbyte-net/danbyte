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
      <p className="text-sm text-muted-foreground">
        Only tenant administrators can open this page.
      </p>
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
      <SettingsHeader title="Tenant policy" />

      <SettingsCard
        title="First-time setup"
        description="Your current settings are kept."
        layout="flush"
        footer={
          <Button type="button" variant="outline" onClick={openSetupWizard}>
            <Rocket className="h-3.5 w-3.5" /> Run setup again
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
        description="Colors for the use of space, power and ports."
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
      >
        <div className="grid gap-4 sm:max-w-md sm:grid-cols-2">
          <FormText
            label="Amber above"
            hint="%"
            info="On racks, floor plans and the Capacity tab of a site."
            type="number"
            min={1}
            max={99}
            value={String(form.capacity_warn_pct)}
            onChange={(v) => set("capacity_warn_pct", v === "" ? 0 : Number(v))}
          />
          <FormText
            label="Red above"
            hint="%"
            info="Must be higher than amber."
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
        description="When support or warranty shows as Expiring."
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
      >
        <div className="grid gap-4 sm:max-w-md sm:grid-cols-2">
          <FormText
            label="Warn before the end"
            hint="days"
            info="Notification channels get a message then too."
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
        description="Which other file types users can upload as documents."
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
      >
        <div className="grid gap-4 sm:max-w-md">
          <FormText
            label="Extra file types"
            info={`Separate with commas. Always allowed: ${(server?.document_builtin_extensions ?? []).join(", ")}. Never allowed: programs, scripts, HTML and SVG.`}
            placeholder="dwg, bin"
            mono
            value={extText}
            onChange={setExtText}
          />
        </div>
      </SettingsCard>

      <SettingsCard
        title="Saved device configs"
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
      >
        <div className="grid gap-4 sm:max-w-md sm:grid-cols-2">
          <FormText
            label="Delete after"
            hint="days"
            info="Empty keeps all. The newest version of a device is never deleted."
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
            label="Versions per device"
            hint="versions"
            info="Older versions are deleted. Empty keeps all."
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
