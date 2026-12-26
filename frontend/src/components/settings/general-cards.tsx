import { useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api, type OuiImportRun, type OuiStatus } from "@/lib/api"
import { timeAgo } from "@/components/cells/time-ago"
import type { DeploymentSettings, PortLabelSource } from "@/lib/api"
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
import { Field, FormCheckbox, FormSelect } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"
import { apiErrorToast } from "@/lib/api-toast"

export function IdentityCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [name, setName] = useState<string | null>(null)

  useEffect(() => {
    if (data) {
      setName(data.deployment_name)
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Identity"
      onSave={() =>
        save.mutate({
          key: "identity",
          patch: {
            deployment_name: name ?? "",
          },
        })
      }
      dirty={name !== data.deployment_name}
      saving={savingKey === "identity"}
    >
      <Field
        label="Name"
        hint={
          "Shown in the sidebar, the browser tab and on the sign-in page. " +
          'Empty uses "Danbyte".'
        }
      >
        <Input
          value={name ?? ""}
          onChange={(e) => setName(e.target.value)}
          placeholder="Danbyte"
        />
      </Field>
      <FaviconField faviconUrl={data.favicon_url} />
      <LogoField logoUrl={data.login_logo_url} />
    </SettingsCard>
  )
}

const LOOK_KEYS = [
  "default_theme",
  "default_menu_style",
  "default_menu_spacing",
] as const
type Look = Pick<DeploymentSettings, (typeof LOOK_KEYS)[number]>

/** How Danbyte looks to a user who picked nothing in Preferences. */
export function DefaultLookCard() {
  const qc = useQueryClient()
  const { data, save, savingKey } = useDeploymentSettings()
  const [draft, setDraft] = useState<Partial<Look>>({})
  if (!data) return null
  const value: Look = { ...data, ...draft }
  const set = (key: keyof Look) => (v: string | null) =>
    v && setDraft((d) => ({ ...d, [key]: v }))
  return (
    <SettingsCard
      title="Default look"
      description="For users who have not picked their own in Preferences."
      onSave={() =>
        save.mutate(
          { key: "look", patch: draft },
          {
            onSuccess: () => {
              setDraft({})
              void qc.invalidateQueries({ queryKey: ["user-prefs"] })
            },
          }
        )
      }
      dirty={LOOK_KEYS.some((k) => value[k] !== data[k])}
      saving={savingKey === "look"}
    >
      <FormSelect
        label="Theme"
        value={value.default_theme}
        onChange={set("default_theme")}
        options={[
          { value: "system", label: "System" },
          { value: "light", label: "Light" },
          { value: "dark", label: "Dark" },
        ]}
      />
      <FormSelect
        label="Menu style"
        value={value.default_menu_style}
        onChange={set("default_menu_style")}
        options={[
          { value: "standard", label: "Standard" },
          { value: "side", label: "Side panel" },
        ]}
      />
      <FormSelect
        label="Menu spacing"
        value={value.default_menu_spacing}
        onChange={set("default_menu_spacing")}
        options={[
          { value: "comfortable", label: "Normal" },
          { value: "compact", label: "Compact" },
        ]}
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

export function FaceplatesCard() {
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
      description="How ports look on drawn front and rear panels and on photos."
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
    >
      <FormCheckbox
        label="Show ports marked as connected like cabled ports"
        checked={lit}
        onChange={setLit}
        hint="For ports that are in use but have no cable in Danbyte."
      />
      <FormCheckbox
        label="Show the interface prefix"
        checked={groupLabels}
        onChange={setGroupLabels}
        hint="The text before each port group, such as Ethernet1/. Long prefixes can make the panel wider than its card."
      />
      <div className="grid gap-3 @md:grid-cols-2">
        <FormSelect
          label="Port labels"
          value={portLabels === "" ? null : portLabels}
          onChange={(v) => setPortLabels((v ?? "") as PortLabelSource)}
          noneLabel="Off"
          options={PORT_LABEL_SOURCES}
          hint="Shown inside each port, also in the 3D room. Up to 5 characters fit well. A device or a port can have its own choice."
        />
        <FormColor
          label="Label color"
          value={portLabelColor}
          onChange={(v) => setPortLabelColor(v || "#ffffff")}
          allowEmpty={false}
        />
      </div>
    </SettingsCard>
  )
}

const OUI_VIA_BROWSER_KEY = "danbyte-oui-import-via-browser"

export function MacVendorsCard() {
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
    onError: (e) => apiErrorToast(e, "Could not start the import"),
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
        "Your browser could not download this file. Download it yourself and use Upload CSV."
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
      description="Shows the vendor of a MAC address. Import the IEEE list as a CSV file, for example from maclookup.app."
    >
      <p className="text-sm">
        <span className="num font-medium">{status.data?.prefixes ?? 0}</span>{" "}
        vendor prefixes loaded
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
        <Field label="Download from URL">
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
          {downloading ? "Downloading…" : "Download"}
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
        label="Download with my browser"
        checked={fetchInBrowser}
        onChange={setViaBrowser}
        hint="For a server without internet access. On by default when update checks are off."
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
      toast.success("Logo saved")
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
      toast.success("Logo reset")
    } catch (e) {
      apiErrorToast(e)
    } finally {
      setBusy(null)
    }
  }

  return (
    <Field
      label="Logo on the sign-in page"
      hint="Wide PNG with transparent background, at most 2 MB."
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
        title="Reset the sign-in page logo?"
        description="Your logo is deleted and the Danbyte logo is shown."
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
      toast.success("Icon saved")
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
      toast.success("Icon reset")
    } catch (e) {
      apiErrorToast(e)
    } finally {
      setBusy(null)
    }
  }

  return (
    <Field
      label="Browser tab icon"
      hint="Small square PNG or ICO, at most 1 MB."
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
        title="Reset the browser tab icon?"
        description="Your icon is deleted and the Danbyte icon is shown."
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
