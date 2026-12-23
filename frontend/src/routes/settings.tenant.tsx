import { useEffect, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { Rocket } from "lucide-react"

import { api, type TenantSettings } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { openSetupWizard } from "@/components/setup/setup-wizard"
import { Checkbox } from "@/components/ui/checkbox"
import { FormSelect, FormText } from "@/components/forms"
import {
  SettingsCard,
  SettingsHeader,
} from "@/components/settings/settings-card"
import { QueryError } from "@/components/query-error"
import { ApprovalRulesCard } from "@/components/change-sets/approval-rules"
import { WriteModeCard } from "@/components/settings/write-mode-card"
import { ZoneChoice } from "@/components/settings/zone-choice"
import { ReportCoverCard } from "@/components/settings/report-cover-card"
import { VulnerabilityPolicyCard } from "@/components/vulnerabilities/policy-card"
import { Loading } from "@/components/loading"
import { apiErrorToast } from "@/lib/api-toast"

export const Route = createFileRoute("/settings/tenant")({
  component: TenantGeneralPage,
})

const DATE_FORMAT_OPTIONS = [
  { value: "YYYY-MM-DD", label: "2026-01-31 (ISO)" },
  { value: "DD.MM.YYYY", label: "31.01.2026" },
  { value: "DD/MM/YYYY", label: "31/01/2026" },
  { value: "MM/DD/YYYY", label: "01/31/2026" },
  { value: "DD MMM YYYY", label: "31 Jan 2026" },
]

const TIME_STYLE_OPTIONS = [
  { value: "24h", label: "24-hour (14:30)" },
  { value: "12h", label: "12-hour (2:30 PM)" },
]

const DEVICE_FIELDS: { key: string; label: string; hint?: string }[] = [
  { key: "comments", label: "Comments" },
  {
    key: "location",
    label: "Location",
    hint: "Location inside the site",
  },
  {
    key: "cluster",
    label: "Cluster",
    hint: "Cluster the device belongs to",
  },
  {
    key: "airflow",
    label: "Airflow",
    hint: "Front to back, back to front, and so on",
  },
  {
    key: "cooling_method",
    label: "Cooling method",
    hint: "If it differs from the device type",
  },
  { key: "latitude", label: "Latitude", hint: "For the site map" },
  { key: "longitude", label: "Longitude", hint: "For the site map" },
]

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

  const dep = form.deployment_defaults
  const set = <K extends keyof TenantSettings>(
    key: K,
    value: TenantSettings[K]
  ) => setForm((f) => (f ? { ...f, [key]: value } : f))

  const fieldOn = (key: string) =>
    form.device_field_visibility[key] ??
    dep.device_field_visibility[key] ??
    false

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

      <SettingsCard
        title="Fields and numbers"
        description="Which device fields and object numbers users see."
        inherit={{
          overridden: form.override_ui,
          onChange: (v) => set("override_ui", v),
          summary: (
            <span>
              Object numbers {dep.human_ids_enabled ? "on" : "off"}, device
              fields:{" "}
              {DEVICE_FIELDS.filter((f) => dep.device_field_visibility[f.key])
                .map((f) => f.label)
                .join(", ") || "none"}
            </span>
          ),
        }}
        layout="plain"
        onSave={() =>
          save.mutate({
            override_ui: form.override_ui,
            device_field_visibility: form.device_field_visibility,
            human_ids_enabled: form.human_ids_enabled,
          })
        }
        dirty={
          !!server &&
          (form.override_ui !== server.override_ui ||
            form.human_ids_enabled !== server.human_ids_enabled ||
            JSON.stringify(form.device_field_visibility) !==
              JSON.stringify(server.device_field_visibility))
        }
        saving={save.isPending}
      >
        <div className="space-y-4">
          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={form.human_ids_enabled}
              onCheckedChange={(v) => set("human_ids_enabled", !!v)}
            />
            Show object numbers
          </label>
          <div>
            <p className="mb-2 text-xs font-medium text-muted-foreground">
              Device fields
            </p>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {DEVICE_FIELDS.map((f) => (
                <label key={f.key} className="flex items-start gap-2 text-sm">
                  <Checkbox
                    className="mt-0.5"
                    checked={fieldOn(f.key)}
                    onCheckedChange={(v) =>
                      set("device_field_visibility", {
                        ...form.device_field_visibility,
                        [f.key]: !!v,
                      })
                    }
                  />
                  <span>
                    {f.label}
                    <span className="block text-[11px] text-muted-foreground">
                      {f.hint}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          </div>
        </div>
      </SettingsCard>

      <SettingsCard
        title="Date & time"
        description="How dates and times are shown. Users can choose their own."
        inherit={{
          overridden: form.override_datetime,
          onChange: (v) => set("override_datetime", v),
          summary: (
            <span>
              Dates {dep.date_format} ·{" "}
              {dep.time_style === "12h" ? "12-hour" : "24-hour"} clock ·{" "}
              {dep.one_timezone
                ? `${dep.display_timezone} for everyone`
                : "time zone of each user"}
            </span>
          ),
        }}
        layout="plain"
        onSave={() =>
          save.mutate({
            override_datetime: form.override_datetime,
            date_format: form.date_format,
            time_style: form.time_style,
            display_timezone: form.display_timezone,
            one_timezone: form.one_timezone,
          })
        }
        dirty={
          !!server &&
          (form.override_datetime !== server.override_datetime ||
            form.date_format !== server.date_format ||
            form.time_style !== server.time_style ||
            form.one_timezone !== server.one_timezone ||
            form.display_timezone !== server.display_timezone)
        }
        saving={save.isPending}
      >
        <div className="grid gap-4 sm:max-w-md">
          <FormSelect
            label="Date format"
            value={form.date_format}
            onChange={(v) =>
              v && set("date_format", v as TenantSettings["date_format"])
            }
            options={DATE_FORMAT_OPTIONS}
          />
          <FormSelect
            label="Clock"
            value={form.time_style}
            onChange={(v) =>
              v && set("time_style", v as TenantSettings["time_style"])
            }
            options={TIME_STYLE_OPTIONS}
          />
          <ZoneChoice
            value={form}
            onChange={(patch) => setForm({ ...form, ...patch })}
          />
        </div>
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
