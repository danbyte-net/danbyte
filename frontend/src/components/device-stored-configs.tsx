import { useMemo, useState } from "react"
import {
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { Pencil, Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DeviceConfigVersion, DeviceConfigVersionDiff } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import {
  Field,
  FormFooter,
  FormSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { TimeCell } from "@/components/cells/time-ago"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { CodeEditor } from "@/components/code-editor"
import { MarkedConfig } from "@/components/compliance/config-marks"
import { DiffLine } from "@/components/device-drift-panel"
import {
  FileViewer,
  LanguagePicker,
  pickHighlight,
} from "@/components/file-viewer"
import type { Highlight } from "@/components/file-viewer"
import { PersonLink } from "@/components/user-avatar"

type View = "current" | "history" | "diff"

/** File types the upload offers first; any UTF-8 text file is accepted. */
const CONFIG_ACCEPT =
  ".cfg,.conf,.config,.lcf,.lcs,.rsc,.txt,.text,.log,.json,.yaml,.yml,.xml,.ini,.set,.junos,.ios,.eos,.backup,text/plain"

const SOURCE: Record<DeviceConfigVersion["source"], string> = {
  upload: "Upload",
  manual: "Manual",
}

function sizeLabel(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function versionLabel(v: DeviceConfigVersion): string {
  const when = v.created_at.slice(0, 16).replace("T", " ")
  return v.created_by_name ? `${when} · ${v.created_by_name}` : when
}

const baseOf = (deviceId: string) => `/api/devices/${deviceId}/stored-configs/`

/** The stored versions of a device, newest first, without their text. */
export const storedConfigs = (deviceId: string) =>
  queryOptions({
    queryKey: ["stored-configs", deviceId],
    queryFn: () =>
      api<{ results: DeviceConfigVersion[]; count: number }>(baseOf(deviceId)),
  })

/** Configs people store on the device themselves: pasted or uploaded,
 * every save a version. Needs view config on devices to see; adding also
 * needs change. The server enforces both. */
export function DeviceStoredConfigs({
  deviceId,
  deviceName,
  none = false,
  hint = "",
}: {
  deviceId: string
  deviceName: string
  /** The device has no configuration from anywhere: this is the one line that
   * says so. */
  none?: boolean
  /** Said after it. */
  hint?: string
}) {
  const { canDo } = useMe()
  if (!canDo("device", "view_config")) return null
  return (
    <StoredConfigs
      deviceId={deviceId}
      deviceName={deviceName}
      canAdd={canDo("device", "change")}
      none={none}
      hint={hint}
    />
  )
}

function StoredConfigs({
  deviceId,
  deviceName,
  canAdd,
  none,
  hint,
}: {
  deviceId: string
  deviceName: string
  canAdd: boolean
  none: boolean
  hint: string
}) {
  const base = baseOf(deviceId)
  const versions = useQuery(storedConfigs(deviceId))
  const [view, setView] = useState<View>("current")
  // "new" opens an empty editor; a version opens it on that text, and
  // saving stores the edit as the next version.
  const [adding, setAdding] = useState<false | "new" | DeviceConfigVersion>(
    false
  )
  const [viewing, setViewing] = useState<DeviceConfigVersion | null>(null)
  const [pair, setPair] = useState<{ from: string | null; to: string | null }>({
    from: null,
    to: null,
  })
  const rows = versions.data?.results ?? []
  const latest = rows.at(0)

  return (
    <Section
      title={none && !latest ? "Configuration" : "Stored config"}
      count={rows.length || undefined}
      description={
        !versions.data || latest
          ? undefined
          : none
            ? `No configuration yet. ${hint}`
            : "No stored config yet."
      }
      actions={
        canAdd && (
          <Button
            writes="POST /api/devices/{}/stored-configs/"
            size="sm"
            variant="outline"
            onClick={() => setAdding("new")}
          >
            <Plus className="h-3.5 w-3.5" /> Add config
          </Button>
        )
      }
    >
      {versions.isLoading ? (
        <Loading />
      ) : versions.isError ? (
        <QueryError error={versions.error} />
      ) : !latest ? null : (
        <div className="space-y-3">
          <SegmentedTabs<View>
            value={view}
            onValueChange={(v) => {
              setView(v)
              setViewing(null)
            }}
            items={[
              { value: "current", label: "Current" },
              { value: "history", label: "History" },
              { value: "diff", label: "Diff" },
            ]}
          />
          {view === "current" && (
            <VersionText
              deviceId={deviceId}
              newest
              base={base}
              version={latest}
              deviceName={deviceName}
              onEdit={canAdd ? () => setAdding(latest) : undefined}
            />
          )}
          {view === "history" &&
            (viewing ? (
              <VersionText
                deviceId={deviceId}
                newest={viewing.id === latest.id}
                base={base}
                version={viewing}
                deviceName={deviceName}
                onBack={() => setViewing(null)}
                onEdit={canAdd ? () => setAdding(viewing) : undefined}
              />
            ) : (
              <History
                rows={rows}
                onView={setViewing}
                onDiff={(id) => {
                  setPair({ from: id, to: latest.id })
                  setView("diff")
                }}
              />
            ))}
          {view === "diff" && (
            <DiffPane
              base={base}
              versions={rows}
              pair={pair}
              onPair={setPair}
            />
          )}
        </div>
      )}
      {adding && (
        <AddConfigDialog
          base={base}
          deviceId={deviceId}
          from={adding === "new" ? null : adding}
          onClose={() => setAdding(false)}
          onSaved={() => {
            setAdding(false)
            setView("current")
            setViewing(null)
          }}
        />
      )}
    </Section>
  )
}

function VersionText({
  deviceId,
  newest,
  base,
  version,
  deviceName,
  onBack,
  onEdit,
}: {
  deviceId: string
  newest: boolean
  base: string
  version: DeviceConfigVersion
  deviceName: string
  onBack?: () => void
  /** Open this version's text in the editor; saving stores the next version. */
  onEdit?: () => void
}) {
  const q = useQuery({
    queryKey: ["stored-config", base, version.id],
    queryFn: () => api<DeviceConfigVersion>(`${base}${version.id}/`),
    staleTime: Infinity,
  })
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const name =
    version.file_name || `${deviceName.replace(/[^\w.-]+/g, "_")}.cfg`
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted-foreground">
        {onBack && (
          <Button size="sm" variant="ghost" onClick={onBack}>
            Back
          </Button>
        )}
        <TimeCell iso={version.created_at} />
        {version.created_by_name && (
          <PersonLink
            name={version.created_by_name}
            username={version.created_by_name}
          />
        )}
        <Badge variant="secondary">{SOURCE[version.source]}</Badge>
        {version.note && <span className="truncate">{version.note}</span>}
      </div>
      <MarkedConfig
        type="device"
        id={deviceId}
        textId={q.data?.text_id}
        newest={newest}
        source="stored"
      >
        {(marked) => (
          <FileViewer
            {...marked}
            text={q.data?.config ?? ""}
            filename={name}
            label="Stored config"
            storageKey="stored-config"
            pickLanguage
            actions={
              onEdit && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={onEdit}
                >
                  <Pencil className="size-3.5" />
                  Edit
                </Button>
              )
            }
          />
        )}
      </MarkedConfig>
    </div>
  )
}

function History({
  rows,
  onView,
  onDiff,
}: {
  rows: DeviceConfigVersion[]
  onView: (v: DeviceConfigVersion) => void
  onDiff: (id: string) => void
}) {
  const columns: SimpleColumn<DeviceConfigVersion>[] = [
    {
      id: "when",
      header: "When",
      cell: (v) => <TimeCell iso={v.created_at} />,
    },
    {
      id: "who",
      header: "By",
      cell: (v) =>
        v.created_by_name ? (
          <PersonLink name={v.created_by_name} username={v.created_by_name} />
        ) : (
          "-"
        ),
    },
    {
      id: "source",
      header: "Source",
      cell: (v) => <Badge variant="secondary">{SOURCE[v.source]}</Badge>,
    },
    {
      id: "note",
      header: "Note",
      flex: true,
      cell: (v) => (
        <span className="text-muted-foreground">
          {v.note || v.file_name || "-"}
        </span>
      ),
    },
    {
      id: "size",
      header: "Size",
      align: "right",
      cell: (v) => <span className="tabular-nums">{sizeLabel(v.size)}</span>,
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (v, i) => (
        <span className="inline-flex gap-2">
          <Button size="sm" variant="outline" onClick={() => onView(v)}>
            View
          </Button>
          {i !== 0 && (
            <Button size="sm" variant="outline" onClick={() => onDiff(v.id)}>
              Diff to latest
            </Button>
          )}
        </span>
      ),
    },
  ]
  return <SimpleTable columns={columns} data={rows} getRowKey={(v) => v.id} />
}

function DiffPane({
  base,
  versions,
  pair,
  onPair,
}: {
  base: string
  versions: DeviceConfigVersion[]
  pair: { from: string | null; to: string | null }
  onPair: (p: { from: string | null; to: string | null }) => void
}) {
  const options = versions.map((v) => ({
    value: v.id,
    label: versionLabel(v),
  }))
  // Default: the previous version against the newest.
  const from = pair.from ?? versions.at(1)?.id ?? null
  const to = pair.to ?? versions.at(0)?.id ?? null
  const q = useQuery({
    queryKey: ["stored-config-diff", base, from, to],
    queryFn: () =>
      api<DeviceConfigVersionDiff>(`${base}diff/?from=${from}&to=${to}`),
    enabled: !!from && !!to && from !== to,
    staleTime: Infinity,
  })
  if (versions.length < 2)
    return (
      <EmptyState title="Nothing to compare yet.">
        Diffs need two stored versions.
      </EmptyState>
    )
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <FormSelect
          label="From"
          value={from}
          onChange={(v) => onPair({ from: v, to })}
          options={options}
        />
        <FormSelect
          label="To"
          value={to}
          onChange={(v) => onPair({ from, to: v })}
          options={options}
        />
      </div>
      {from === to ? (
        <p className="text-sm text-muted-foreground">
          Pick two different versions.
        </p>
      ) : q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : q.data?.too_large ? (
        <EmptyState title="Too large to compare">
          Download both versions and diff them locally.
        </EmptyState>
      ) : q.data && !q.data.diff ? (
        <p className="text-sm text-muted-foreground">No differences.</p>
      ) : q.data ? (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <Badge variant="success">+{q.data.added}</Badge>
            <Badge variant="destructive">-{q.data.removed}</Badge>
          </div>
          <pre
            tabIndex={0}
            className="max-h-[32rem] overflow-auto rounded-md bg-muted/40 p-3 font-mono text-[12px] leading-relaxed"
          >
            {q.data.diff.split("\n").map((line, i) => (
              <DiffLine key={i} line={line} />
            ))}
          </pre>
        </div>
      ) : null}
    </div>
  )
}

type Mode = "paste" | "upload"

function AddConfigDialog({
  base,
  deviceId,
  from,
  onClose,
  onSaved,
}: {
  base: string
  deviceId: string
  /** The version to edit: its text is loaded into the editor. */
  from: DeviceConfigVersion | null
  onClose: () => void
  onSaved: () => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const [mode, setMode] = useState<Mode>("paste")
  const [text, setText] = useState("")
  const source = useQuery({
    queryKey: ["stored-config", base, from?.id],
    queryFn: () => api<DeviceConfigVersion>(`${base}${from!.id}/`),
    enabled: !!from,
    staleTime: Infinity,
  })
  const [loaded, setLoaded] = useState(false)
  if (from && !loaded && source.data?.config !== undefined) {
    setLoaded(true)
    setText(source.data.config)
  }
  const [file, setFile] = useState<File | null>(null)
  const [note, setNote] = useState("")
  const [language, setLanguage] = useState<Highlight | "auto">("auto")
  const detected = useMemo(
    () => pickHighlight({ text, fallback: "netconf" }),
    [text]
  )

  const save = useMutation({
    mutationFn: () => {
      if (mode === "upload" && file) {
        const fd = new FormData()
        fd.append("file", file)
        if (note.trim()) fd.append("note", note.trim())
        return api<DeviceConfigVersion & { unchanged?: boolean }>(base, {
          method: "POST",
          body: fd,
        })
      }
      return api<DeviceConfigVersion & { unchanged?: boolean }>(base, {
        method: "POST",
        body: JSON.stringify({ config: text, note: note.trim() }),
      })
    },
    onSuccess: (saved) => {
      if (saved?.unchanged) {
        toast.info("Same as the current version - nothing stored")
        onSaved()
        return
      }
      void qc.invalidateQueries({ queryKey: ["stored-configs", deviceId] })
      void qc.invalidateQueries({
        queryKey: ["device-config-state", deviceId],
      })
      void qc.invalidateQueries({
        queryKey: ["device-config-history", deviceId],
      })
      toast.success("Config stored")
      onSaved()
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const canSubmit = mode === "upload" ? !!file : text.trim().length > 0

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size="6xl">
        <DialogHeader>
          <DialogTitle>{from ? "Edit config" : "Add config"}</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (canSubmit) save.mutate()
          }}
          className="grid min-w-0 gap-4"
        >
          {!from && (
            <SegmentedTabs<Mode>
              value={mode}
              onValueChange={setMode}
              items={[
                { value: "paste", label: "Paste" },
                { value: "upload", label: "Upload" },
              ]}
            />
          )}
          {from && !loaded ? (
            source.isError ? (
              <QueryError error={source.error} />
            ) : (
              <Loading />
            )
          ) : mode === "paste" ? (
            <Field label="Config" error={fieldErrors.config}>
              <div className="space-y-2">
                <LanguagePicker
                  value={language}
                  detected={detected}
                  onChange={setLanguage}
                />
                <CodeEditor
                  value={text}
                  onChange={setText}
                  language={language === "auto" ? detected : language}
                  height="min(60vh, 40rem)"
                  placeholder="Paste the running config"
                />
              </div>
            </Field>
          ) : (
            <Field label="File" error={fieldErrors.config}>
              <div className="grid gap-1.5">
                <input
                  type="file"
                  accept={CONFIG_ACCEPT}
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  className="block w-full text-xs text-muted-foreground file:mr-3 file:rounded-md file:border file:border-border file:bg-muted file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-foreground hover:file:bg-muted/70"
                />
                {file && (
                  <p className="truncate font-mono text-[11px] text-muted-foreground">
                    {file.name} · {sizeLabel(file.size)}
                  </p>
                )}
              </div>
            </Field>
          )}
          <FormText
            label="Note"
            value={note}
            onChange={setNote}
            error={fieldErrors.note}
          />
          <FormFooter
            writes="POST /api/devices/{}/stored-configs/"
            onCancel={onClose}
            submitting={save.isPending}
            submitLabel="Save"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
