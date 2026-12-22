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
import {
  FormCheckbox,
  FormCombobox,
  FormSelect,
  FormText,
} from "@/components/forms"
import {
  SettingsCard,
  SettingsHeader,
} from "@/components/settings/settings-card"
import { QueryError } from "@/components/query-error"
import { WriteModeCard } from "@/components/settings/write-mode-card"
import { ReportCoverCard } from "@/components/settings/report-cover-card"
import { VulnerabilityPolicyCard } from "@/components/vulnerabilities/policy-card"
import { Loading } from "@/components/loading"
import { apiErrorToast } from "@/lib/api-toast"
import { useTimezoneOptions } from "@/lib/use-timezones"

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

const DEVICE_FIELDS: { key: string; label: string; hint: string }[] = [
  { key: "comments", label: "Comments", hint: "Long-form notes on a device" },
  {
    key: "location",
    label: "Location",
    hint: "Link a device to a sub-site Location",
  },
  {
    key: "cluster",
    label: "Cluster",
    hint: "Link a device to its virtualization cluster",
  },
  { key: "airflow", label: "Airflow", hint: "Chassis airflow direction" },
  {
    key: "cooling_method",
    label: "Cooling method",
    hint: "A device's own cooling, over its type's",
  },
  { key: "latitude", label: "Latitude", hint: "GPS coordinates (for maps)" },
  { key: "longitude", label: "Longitude", hint: "GPS coordinates (for maps)" },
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
  const timezoneOptions = useTimezoneOptions()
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

      <SettingsCard
        title="UI policy"
        description="Optional device fields and human-readable object numbers."
        inherit={{
          overridden: form.override_ui,
          onChange: (v) => set("override_ui", v),
          summary: (
            <span>
              Human IDs {dep.human_ids_enabled ? "on" : "off"} · visible device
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
        saveLabel="Save UI policy"
      >
        <div className="space-y-4">
          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={form.human_ids_enabled}
              onCheckedChange={(v) => set("human_ids_enabled", !!v)}
            />
            Human-readable object numbers (numid)
          </label>
          <div>
            <p className="mb-2 text-xs font-medium text-muted-foreground">
              Optional device fields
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
        description="How dates and times render here - each person can still pick their own under Preferences."
        inherit={{
          overridden: form.override_datetime,
          onChange: (v) => set("override_datetime", v),
          summary: (
            <span>
              Dates {dep.date_format} ·{" "}
              {dep.time_style === "12h" ? "12-hour" : "24-hour"} clock ·{" "}
              {dep.display_timezone}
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
          })
        }
        dirty={
          !!server &&
          (form.override_datetime !== server.override_datetime ||
            form.date_format !== server.date_format ||
            form.time_style !== server.time_style ||
            form.display_timezone !== server.display_timezone)
        }
        saving={save.isPending}
        saveLabel="Save date & time"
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
          <FormCombobox
            label="Timezone"
            hint="IANA timezone times render in. Server default = the backend's TIME_ZONE."
            value={form.display_timezone || null}
            onChange={(v) => set("display_timezone", v ?? "")}
            noneLabel="Server default"
            placeholder="Server default"
            searchPlaceholder="Search timezones…"
            options={timezoneOptions}
          />
        </div>
      </SettingsCard>

      <SettingsCard
        title="Change sets"
        description="Changes prepared together and merged in one step."
        onSave={() =>
          save.mutate({
            change_sets_need_approval: form.change_sets_need_approval ?? false,
          })
        }
        dirty={
          !!server &&
          (form.change_sets_need_approval ?? false) !==
            (server.change_sets_need_approval ?? false)
        }
        saving={save.isPending}
        saveLabel="Save change sets"
      >
        <FormCheckbox
          label="A second person must approve"
          checked={form.change_sets_need_approval ?? false}
          onChange={(v) => set("change_sets_need_approval", v)}
          info="Nobody approves a set they changed something in. Give the approve action on change sets to the people who should review."
        />
      </SettingsCard>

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
