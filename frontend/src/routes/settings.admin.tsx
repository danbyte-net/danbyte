import { useEffect, useRef, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  api,
  type DeploymentSettings,
  type OuiImportRun,
  type OuiStatus,
} from "@/lib/api"
import { timeAgo } from "@/components/cells/time-ago"
import { useMe } from "@/lib/use-me"
import type { PortLabelSource } from "@/lib/api"
import { FormColor } from "@/components/forms/color"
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
} from "@/components/ui/alert-dialog"
import {
  Field,
  FormCheckbox,
  FormCombobox,
  FormSelect,
} from "@/components/forms"
import {
  SettingsCard,
  SettingsGrid,
  SettingsHeader,
} from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { EolSettingsCard } from "@/components/settings/eol-settings-card"
import { VulnerabilitySettingsCard } from "@/components/settings/vulnerability-settings-card"
import { apiErrorToast } from "@/lib/api-toast"
import { useTimezoneOptions } from "@/lib/use-timezones"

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

export const Route = createFileRoute("/settings/admin")({
  component: AdminPage,
})

function AdminPage() {
  const { canManageDeployment: canManage, isLoading } = useMe()
  if (isLoading) {
    return <p className="text-sm text-muted-foreground">Loading…</p>
  }
  if (!canManage) {
    return (
      <p className="text-sm text-muted-foreground">
        You need the <span className="font-mono">users.manage</span> permission
        to manage deployment settings.
      </p>
    )
  }
  return (
    <div className="space-y-6">
      <SettingsHeader title="General">
        Core identity, formats, and IDs for this whole install. Each card saves
        on its own - the button only writes the fields above it.
      </SettingsHeader>
      <SettingsGrid>
        <IdentityCard />
        <DateTimeCard />
        <HumanIdsCard />
        <FaceplatesCard />
        <MacVendorsCard />
        <EolSettingsCard />
        <VulnerabilitySettingsCard />
      </SettingsGrid>
    </div>
  )
}

function IdentityCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [name, setName] = useState<string | null>(null)
  const [days, setDays] = useState<string | null>(null)
  const [accessDays, setAccessDays] = useState<string | null>(null)

  useEffect(() => {
    if (data) {
      setName(data.deployment_name)
      setDays(String(data.changelog_retention_days))
      setAccessDays(String(data.access_log_retention_days))
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Identity"
      description="What this install calls itself, and how long it keeps history."
      onSave={() =>
        save.mutate({
          key: "identity",
          patch: {
            deployment_name: name ?? "",
            changelog_retention_days: Math.max(0, Number(days) || 0),
            access_log_retention_days: Math.max(0, Number(accessDays) || 0),
          },
        })
      }
      dirty={
        name !== data.deployment_name ||
        days !== String(data.changelog_retention_days) ||
        accessDays !== String(data.access_log_retention_days)
      }
      saving={savingKey === "identity"}
      saveLabel="Save identity"
    >
      <Field
        label="Deployment name"
        hint={
          "The app name - shown in the sidebar header, the browser tab title, " +
          'and the login page. Blank = "Danbyte".'
        }
      >
        <Input
          value={name ?? ""}
          onChange={(e) => setName(e.target.value)}
          placeholder="Danbyte"
        />
      </Field>
      <Field
        label="Change log retention (days)"
        hint="Change-log entries older than this are pruned daily. 0 = keep forever."
      >
        <Input
          type="number"
          min={0}
          value={days ?? ""}
          onChange={(e) => setDays(e.target.value)}
          className="w-40"
        />
      </Field>
      <Field
        label="Access log retention (days)"
        info="Change-log entries about users, groups, permissions and API tokens. Never kept shorter than the others. 0 = keep forever."
      >
        <Input
          type="number"
          min={0}
          value={accessDays ?? ""}
          onChange={(e) => setAccessDays(e.target.value)}
          className="w-40"
        />
      </Field>
      <FaviconField faviconUrl={data.favicon_url} />
      <LogoField logoUrl={data.login_logo_url} />
    </SettingsCard>
  )
}

function DateTimeCard() {
  const timezoneOptions = useTimezoneOptions()
  const { data, save, savingKey } = useDeploymentSettings()
  const [dateFormat, setDateFormat] = useState<string>("YYYY-MM-DD")
  const [timeStyle, setTimeStyle] = useState<string>("24h")
  const [displayTz, setDisplayTz] = useState("")

  useEffect(() => {
    if (data) {
      setDateFormat(data.date_format)
      setTimeStyle(data.time_style)
      setDisplayTz(data.display_timezone)
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Date & time"
      description="Default date format, clock, and timezone for the whole install. Tenants can override under Settings → This tenant; users under Preferences."
      onSave={() =>
        save.mutate({
          key: "datetime",
          patch: {
            date_format: dateFormat as DeploymentSettings["date_format"],
            time_style: timeStyle as DeploymentSettings["time_style"],
            display_timezone: displayTz,
          },
        })
      }
      dirty={
        dateFormat !== data.date_format ||
        timeStyle !== data.time_style ||
        displayTz !== data.display_timezone
      }
      saving={savingKey === "datetime"}
      saveLabel="Save date & time"
    >
      <FormSelect
        label="Date format"
        value={dateFormat}
        onChange={(v) => v && setDateFormat(v)}
        options={DATE_FORMAT_OPTIONS}
      />
      <FormSelect
        label="Clock"
        value={timeStyle}
        onChange={(v) => v && setTimeStyle(v)}
        options={TIME_STYLE_OPTIONS}
      />
      <FormCombobox
        label="Timezone"
        hint="IANA timezone times render in. Server default = the backend's TIME_ZONE (UTC unless configured)."
        value={displayTz || null}
        onChange={(v) => setDisplayTz(v ?? "")}
        noneLabel="Server default"
        placeholder="Server default"
        searchPlaceholder="Search timezones…"
        options={timezoneOptions}
      />
    </SettingsCard>
  )
}

function HumanIdsCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [humanIds, setHumanIds] = useState(true)

  useEffect(() => {
    if (data) setHumanIds(data.human_ids_enabled)
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Human-readable IDs"
      description={
        <>
          Show a short per-tenant number (e.g. <span className="num">#27</span>)
          alongside each object's ID - handy when migrating from a tool whose
          integer IDs are printed on physical labels. Numbers are assigned per
          tenant, so each tenant counts from 1 independently.
        </>
      }
      onSave={() =>
        save.mutate({ key: "ids", patch: { human_ids_enabled: humanIds } })
      }
      dirty={humanIds !== data.human_ids_enabled}
      saving={savingKey === "ids"}
      saveLabel="Save IDs"
    >
      <FormCheckbox
        label="Show human-readable object numbers"
        checked={humanIds}
        onChange={setHumanIds}
        hint="Turning this off hides the numbers in the UI; it does not delete them."
      />
    </SettingsCard>
  )
}

const PORT_LABEL_SOURCES = [
  { value: "interface", label: "Port label" },
  { value: "cable", label: "Cable label" },
  { value: "peer_device", label: "Far-end device" },
  { value: "peer_port", label: "Far-end port label" },
]

function FaceplatesCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [lit, setLit] = useState(false)
  const [groupLabels, setGroupLabels] = useState(false)
  const [portLabels, setPortLabels] = useState<PortLabelSource>("")
  const [portLabelColor, setPortLabelColor] = useState("#ffffff")

  useEffect(() => {
    if (data) {
      setLit(data.faceplate_mark_connected_lit)
      setGroupLabels(data.faceplate_group_labels)
      setPortLabels(data.faceplate_port_labels)
      setPortLabelColor(data.faceplate_port_label_color || "#ffffff")
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Faceplates"
      description="How the drawn faceplates and photo panels colour their ports."
      onSave={() =>
        save.mutate({
          key: "faceplates",
          patch: {
            faceplate_mark_connected_lit: lit,
            faceplate_group_labels: groupLabels,
            faceplate_port_labels: portLabels,
            faceplate_port_label_color: portLabelColor,
          },
        })
      }
      dirty={
        lit !== data.faceplate_mark_connected_lit ||
        groupLabels !== data.faceplate_group_labels ||
        portLabels !== data.faceplate_port_labels ||
        portLabelColor !== (data.faceplate_port_label_color || "#ffffff")
      }
      saving={savingKey === "faceplates"}
      saveLabel="Save faceplates"
    >
      <FormCheckbox
        label="Light up ports marked connected"
        checked={lit}
        onChange={setLit}
        hint="A port with an undocumented cable draws like a cabled one."
      />
      <FormCheckbox
        label="Show interface prefixes on rendered faceplates"
        checked={groupLabels}
        onChange={setGroupLabels}
        hint="The Ethernet1/ label in front of each port group. Off keeps dense panels inside their card."
      />
      <div className="grid gap-3 @md:grid-cols-2">
        <FormSelect
          label="Port labels"
          value={portLabels === "" ? null : portLabels}
          onChange={(v) => setPortLabels((v ?? "") as PortLabelSource)}
          noneLabel="Off"
          options={PORT_LABEL_SOURCES}
          hint="Printed inside each port marker on drawn faceplates, photo panels and the 3D room. Five characters or fewer read best. A device can force it on or off; a port can opt out."
        />
        <FormColor
          label="Label colour"
          value={portLabelColor}
          onChange={(v) => setPortLabelColor(v || "#ffffff")}
          allowEmpty={false}
        />
      </div>
    </SettingsCard>
  )
}

const OUI_VIA_BROWSER_KEY = "danbyte-oui-import-via-browser"

function MacVendorsCard() {
  const qc = useQueryClient()
  const { data: deployment } = useDeploymentSettings()
  const fileRef = useRef<HTMLInputElement | null>(null)
  const [url, setUrl] = useState("")
  // Air-gapped server, connected operator: the browser downloads the CSV and
  // posts it, the server never reaches out. Remembered per browser; defaults
  // to on when the install is marked airgapped.
  const [viaBrowser, setViaBrowserState] = useState<boolean | null>(() => {
    try {
      const v = localStorage.getItem(OUI_VIA_BROWSER_KEY)
      return v === null ? null : v === "1"
    } catch {
      return null
    }
  })
  const fetchInBrowser = viaBrowser ?? !!deployment?.disable_update_check
  const setViaBrowser = (v: boolean) => {
    setViaBrowserState(v)
    try {
      localStorage.setItem(OUI_VIA_BROWSER_KEY, v ? "1" : "0")
    } catch {
      /* private mode etc. - the tick still works for this session */
    }
  }
  const [downloading, setDownloading] = useState(false)
  const status = useQuery({
    queryKey: ["oui-status"],
    queryFn: () => api<OuiStatus>("/api/oui/status/"),
    refetchInterval: (q) => {
      const s = q.state.data?.last_import?.status
      return s === "queued" || s === "running" ? 1500 : false
    },
  })
  const start = useMutation({
    mutationFn: (body: FormData | { url: string }) =>
      api<OuiImportRun>("/api/oui/import/", {
        method: "POST",
        body: body instanceof FormData ? body : JSON.stringify(body),
      }),
    onSuccess: () => {
      setUrl("")
      qc.invalidateQueries({ queryKey: ["oui-status"] })
      qc.invalidateQueries({ queryKey: ["macs"] })
    },
    onError: (e) => apiErrorToast(e, "Import failed to start"),
  })

  const fetchUrl = async () => {
    const target = url.trim()
    if (!fetchInBrowser) {
      start.mutate({ url: target })
      return
    }
    setDownloading(true)
    try {
      const res = await fetch(target)
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const blob = await res.blob()
      const fd = new FormData()
      fd.append("file", new File([blob], "oui.csv", { type: "text/csv" }))
      start.mutate(fd)
    } catch {
      toast.error(
        "The browser couldn't download that URL (blocked by the source or CORS). Download the file and use Upload CSV."
      )
    } finally {
      setDownloading(false)
    }
  }

  const last = status.data?.last_import ?? null
  const running = last?.status === "queued" || last?.status === "running"
  const p = last?.progress ?? {}

  return (
    <SettingsCard
      title="MAC vendors"
      description="The IEEE OUI registry that turns a MAC prefix into a vendor. Load it from a CSV (maclookup.app or the IEEE oui.csv) - it is not bundled, and air-gapped installs upload the file."
    >
      <p className="text-sm">
        <span className="num font-medium">{status.data?.prefixes ?? 0}</span>{" "}
        prefixes loaded
        {last && (
          <span className="text-muted-foreground">
            {" "}
            · last import {timeAgo(last.created_at)} · {last.status}
            {running && p.total ? ` (${p.done ?? 0} / ${p.total})` : ""}
            {last.status === "success" &&
              ` (${p.created ?? 0} new, ${p.updated ?? 0} changed, ${p.removed ?? 0} removed)`}
          </span>
        )}
      </p>
      {last?.status === "failed" && last.error && (
        <p className="text-sm text-destructive">{last.error}</p>
      )}
      <input
        ref={fileRef}
        type="file"
        accept=".csv,text/csv"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) {
            const fd = new FormData()
            fd.append("file", f)
            start.mutate(fd)
          }
          e.target.value = ""
        }}
      />
      <div className="grid gap-3 sm:grid-cols-[1fr_auto_auto] sm:items-end">
        <Field label="Fetch from URL">
          <Input
            placeholder="https://maclookup.app/downloads/csv-database/get-db"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            disabled={running}
          />
        </Field>
        <Button
          writes="POST /api/oui/import/"
          variant="outline"
          disabled={!url.trim() || running || start.isPending || downloading}
          onClick={() => void fetchUrl()}
        >
          {downloading ? "Downloading..." : "Fetch"}
        </Button>
        <Button
          writes="POST /api/oui/import/"
          variant="outline"
          disabled={running || start.isPending}
          onClick={() => fileRef.current?.click()}
        >
          Upload CSV
        </Button>
      </div>
      <FormCheckbox
        label="Fetch through the browser"
        checked={fetchInBrowser}
        onChange={setViaBrowser}
        hint="Your browser downloads the CSV and posts it, so the server never needs internet. On by default for an airgapped install."
      />
    </SettingsCard>
  )
}

// Same file-not-field pattern as the favicon, for the login-page logo.
function LogoField({ logoUrl }: { logoUrl: string | null }) {
  const qc = useQueryClient()
  const inputRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState<null | "upload" | "reset">(null)
  const [confirming, setConfirming] = useState(false)

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["deployment-email"] })
    qc.invalidateQueries({ queryKey: ["me"] })
  }

  const upload = async (file: File) => {
    setBusy("upload")
    try {
      const body = new FormData()
      body.append("logo", file)
      await api("/api/deployment/logo/", { method: "POST", body })
      refresh()
      toast.success("Logo updated")
    } catch (e) {
      apiErrorToast(e)
    } finally {
      setBusy(null)
    }
  }

  const reset = async () => {
    setBusy("reset")
    try {
      await api("/api/deployment/logo/", { method: "DELETE" })
      refresh()
      setConfirming(false)
      toast.success("Logo reset to the Danbyte default")
    } catch (e) {
      apiErrorToast(e)
    } finally {
      setBusy(null)
    }
  }

  return (
    <Field
      label="Login-page logo"
      hint="Shown above the sign-in form. A wide transparent PNG works best; max 2 MB. Blank = the Danbyte logo."
    >
      <div className="flex items-center gap-3">
        <img
          src={logoUrl || "/branding/logo-full.png"}
          alt=""
          className="h-8 max-w-48 rounded border border-border bg-background object-contain px-1.5 py-1"
        />
        <input
          ref={inputRef}
          type="file"
          accept="image/png,image/jpeg,image/gif,image/webp"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) void upload(f)
            e.target.value = ""
          }}
        />
        <Button
          writes="POST /api/deployment/favicon/"
          variant="outline"
          size="sm"
          disabled={busy !== null}
          onClick={() => inputRef.current?.click()}
        >
          {busy === "upload" ? "Uploading…" : "Upload…"}
        </Button>
        {logoUrl && (
          <Button
            writes="DELETE /api/deployment/favicon/"
            variant="ghost"
            size="sm"
            disabled={busy !== null}
            onClick={() => setConfirming(true)}
          >
            {busy === "reset" ? "Resetting…" : "Reset to default"}
          </Button>
        )}
      </div>
      <ResetBrandingDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Reset the login-page logo?"
        description="This removes the uploaded logo and restores the bundled Danbyte one. You can upload it again."
        pending={busy === "reset"}
        onConfirm={() => void reset()}
      />
    </Field>
  )
}

// The favicon is a file, not a JSON field, so it saves the moment you pick one
// (its own multipart endpoint) rather than riding the Identity card's Save.
function FaviconField({ faviconUrl }: { faviconUrl: string | null }) {
  const qc = useQueryClient()
  const inputRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState<null | "upload" | "reset">(null)
  const [confirming, setConfirming] = useState(false)

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["deployment-email"] })
    qc.invalidateQueries({ queryKey: ["me"] }) // live-swaps the tab icon
  }

  const upload = async (file: File) => {
    setBusy("upload")
    try {
      const body = new FormData()
      body.append("favicon", file)
      await api("/api/deployment/favicon/", { method: "POST", body })
      refresh()
      toast.success("Favicon updated")
    } catch (e) {
      apiErrorToast(e)
    } finally {
      setBusy(null)
    }
  }

  const reset = async () => {
    setBusy("reset")
    try {
      await api("/api/deployment/favicon/", { method: "DELETE" })
      refresh()
      setConfirming(false)
      toast.success("Favicon reset to the Danbyte default")
    } catch (e) {
      apiErrorToast(e)
    } finally {
      setBusy(null)
    }
  }

  return (
    <Field
      label="Browser-tab icon"
      hint="Shown in the browser tab and bookmarks. A small square PNG or ICO works best; max 1 MB. Blank = the Danbyte icon."
    >
      <div className="flex items-center gap-3">
        <img
          src={faviconUrl || "/favicon-32.png"}
          alt=""
          className="size-8 rounded border border-border bg-background object-contain p-0.5"
        />
        <input
          ref={inputRef}
          type="file"
          accept="image/png,image/x-icon,image/vnd.microsoft.icon,image/jpeg,image/gif,image/webp"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) void upload(f)
            e.target.value = ""
          }}
        />
        <Button
          writes="POST /api/deployment/logo/"
          variant="outline"
          size="sm"
          disabled={busy !== null}
          onClick={() => inputRef.current?.click()}
        >
          {busy === "upload" ? "Uploading…" : "Upload…"}
        </Button>
        {faviconUrl && (
          <Button
            writes="DELETE /api/deployment/logo/"
            variant="ghost"
            size="sm"
            disabled={busy !== null}
            onClick={() => setConfirming(true)}
          >
            {busy === "reset" ? "Resetting…" : "Reset to default"}
          </Button>
        )}
      </div>
      <ResetBrandingDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="Reset the browser-tab icon?"
        description="This removes the uploaded icon and restores the bundled Danbyte one. You can upload it again."
        pending={busy === "reset"}
        onConfirm={() => void reset()}
      />
    </Field>
  )
}

/**
 * Confirm before dropping an uploaded branding image. Reverting is recoverable
 * - the deployment falls back to the bundled Danbyte artwork - so the copy says
 * that rather than warning about a permanent loss.
 */
function ResetBrandingDialog({
  open,
  onOpenChange,
  title,
  description,
  pending,
  onConfirm,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description: string
  pending: boolean
  onConfirm: () => void
}) {
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={pending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={pending}
            onClick={(e) => {
              e.preventDefault()
              onConfirm()
            }}
          >
            {pending ? "Resetting…" : "Reset"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
