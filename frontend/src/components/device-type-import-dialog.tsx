import { useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CheckCircle2, XCircle } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"
import { FormCheckbox } from "@/components/forms"
import { apiErrorToast } from "@/lib/api-toast"
import { fetchLibraryDocs } from "@/lib/github-library"

const VIA_BROWSER_KEY = "danbyte-devicetype-import-via-browser"
function loadViaBrowser(): boolean {
  try {
    return localStorage.getItem(VIA_BROWSER_KEY) === "1"
  } catch {
    return false
  }
}

interface ImportResult {
  ok: boolean
  name: string
  id: string | null
  created: Record<string, number>
  skipped: string[]
  error: string | null
}

interface ImportRun {
  id: string
  status: "queued" | "running" | "success" | "failed"
  progress: { done?: number; total?: number; created?: number; failed?: number }
  failures: { name: string; error: string }[]
  error: string
}

/** A lone github.com folder URL - /tree/ or an extension-less /blob/ path
 * (people paste either) - routed to the background importer. */
const FOLDER_RE =
  /^https:\/\/github\.com\/[^/]+\/[^/]+\/(?:tree|blob)\/[^/]+(?:\/(.*))?$/
function folderUrlOf(items: string[]): string | null {
  if (items.length !== 1) return null
  const url = items[0].trim()
  const m = FOLDER_RE.exec(url)
  if (!m) return null
  const last = (m[1] ?? "").replace(/\/$/, "").split("/").pop() ?? ""
  return last.includes(".") ? null : url // has an extension → a file, not a folder
}

export type LibraryKind = "device-type" | "module-type" | "rack-type"

// One dialog, one backend, for the library's three folders. A file is
// imported as whatever it is; the kind only sets the words and the example.
const KIND: Record<
  LibraryKind,
  { one: string; many: string; repo: string; folder: string; stack: boolean }
> = {
  "device-type": {
    one: "device type",
    many: "device types",
    repo: "danbyte-net/device-library",
    folder: "device-types/Cisco",
    stack: true,
  },
  "module-type": {
    one: "module type",
    many: "module types",
    repo: "danbyte-net/device-library",
    folder: "module-types/Cisco",
    stack: false,
  },
  "rack-type": {
    one: "rack type",
    many: "rack types",
    repo: "danbyte-net/device-library",
    folder: "rack-types/APC",
    stack: false,
  },
}

/**
 * Import device types from the community device type library's files, by link
 * or by hand (Browse library is the list to pick them from). Accepts
 * pasted YAML, pasted GitHub URLs (one per line; blob links auto-convert to
 * raw), or uploaded .yaml files. The optional stack tick rewrites the leading
 * slot digit to Danbyte's `{position}` token: the files name one member's
 * ports.
 */
export function DeviceTypeImportDialog({
  open,
  onOpenChange,
  kind = "device-type",
  onZip,
  zipPending = false,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Takes a .zip of types to pick from (Browse library); without it the
   * dialog reads .yaml files only. */
  onZip?: (file: File) => void
  zipPending?: boolean
  /** Which library folder the dialog is for - words and example only. */
  kind?: LibraryKind
}) {
  const spec = KIND[kind]
  const qc = useQueryClient()
  const refresh = () => {
    for (const key of [
      "device-types",
      "device-types-picker",
      "module-types",
      "rack-types",
      "manufacturers",
    ])
      void qc.invalidateQueries({ queryKey: [key] })
  }
  const [text, setText] = useState("")
  const [files, setFiles] = useState<{ name: string; content: string }[]>([])
  const [stack, setStack] = useState(false)
  // Air-gapped server, connected operator: the browser downloads the YAML
  // and posts the text - the server never talks to GitHub. Remembered per
  // browser, since an air-gapped install needs it every time.
  const [viaBrowser, setViaBrowserState] = useState(loadViaBrowser)
  const setViaBrowser = (v: boolean) => {
    setViaBrowserState(v)
    try {
      localStorage.setItem(VIA_BROWSER_KEY, v ? "1" : "0")
    } catch {
      /* private mode etc. - the tick still works for this session */
    }
  }
  const [fetching, setFetching] = useState<{
    done: number
    total: number
  } | null>(null)
  const [results, setResults] = useState<ImportResult[] | null>(null)
  const [runId, setRunId] = useState<string | null>(null)
  const bgDone = useRef(false)
  const fileRef = useRef<HTMLInputElement | null>(null)

  const reset = () => {
    setText("")
    setFiles([])
    setResults(null)
    setRunId(null)
    bgDone.current = false
    if (fileRef.current) fileRef.current.value = ""
  }

  // Background run polling - for a whole-folder import that's too big to fetch
  // synchronously. Stops when the run reaches a terminal state.
  const runQ = useQuery({
    queryKey: ["dt-import-run", runId],
    queryFn: () => api<ImportRun>(`/api/device-types/import-runs/${runId}/`),
    enabled: !!runId,
    refetchInterval: (q) => {
      const s = q.state.data?.status
      return s === "success" || s === "failed" ? false : 1500
    },
  })
  const bg = runQ.data
  if (
    bg &&
    !bgDone.current &&
    (bg.status === "success" || bg.status === "failed")
  ) {
    bgDone.current = true
    if (bg.status === "success") {
      refresh()
      const p = bg.progress
      toast.success(
        `Imported ${p.created ?? 0} ${p.created === 1 ? spec.one : spec.many}` +
          (p.failed ? ` · ${p.failed} failed` : "")
      )
    } else {
      toast.error(bg.error || "Import failed.")
    }
  }

  const startBg = useMutation({
    mutationFn: (url: string) =>
      api<ImportRun>("/api/device-types/import-folder/", {
        method: "POST",
        body: JSON.stringify({ url, stack_positions: stack }),
      }),
    onSuccess: (run) => {
      bgDone.current = false
      setRunId(run.id)
    },
    onError: (err) => apiErrorToast(err),
  })

  const buildItems = (): string[] => {
    const items = files.map((f) => f.content)
    const t = text.trim()
    if (t) {
      const lines = t
        .split("\n")
        .map((l) => l.trim())
        .filter(Boolean)
      // A block of URLs = one item per line; anything else = one YAML doc.
      if (lines.every((l) => l.startsWith("http"))) items.push(...lines)
      else items.push(t)
    }
    return items
  }

  const run = useMutation({
    mutationFn: async () => {
      let items = buildItems()
      let fetchFailures: ImportResult[] = []
      if (viaBrowser) {
        // Links get resolved and downloaded here; YAML and files pass through.
        const urls = items.filter((i) => i.startsWith("http"))
        const rest = items.filter((i) => !i.startsWith("http"))
        const report = await fetchLibraryDocs(urls, (done, total) =>
          setFetching({ done, total })
        )
        setFetching(null)
        items = [...rest, ...report.docs.map((d) => d.content)]
        fetchFailures = report.failures.map((f) => ({
          name: f.url.split("/").pop() ?? f.url,
          id: null,
          ok: false,
          error: `Browser fetch failed: ${f.error}`,
          created: {},
          skipped: [],
        }))
        if (items.length === 0) return { results: fetchFailures }
      }
      const data = await api<{ results: ImportResult[] }>(
        "/api/device-types/import-yaml/",
        {
          method: "POST",
          body: JSON.stringify({ items, stack_positions: stack }),
        }
      )
      return { results: [...fetchFailures, ...data.results] }
    },
    onSuccess: (data) => {
      setResults(data.results)
      const ok = data.results.filter((r) => r.ok).length
      if (ok) {
        refresh()
        toast.success(
          `Imported ${ok} ${ok === 1 ? spec.one : spec.many}` +
            (ok < data.results.length
              ? ` · ${data.results.length - ok} failed`
              : "")
        )
      } else {
        toast.error("Nothing imported - see the report below.")
      }
    },
    onError: (err) => apiErrorToast(err),
  })

  const onFiles = async (list: FileList | null) => {
    if (!list) return
    const zip = Array.from(list).find((f) => /\.zip$/i.test(f.name))
    if (zip && onZip) {
      if (fileRef.current) fileRef.current.value = ""
      onZip(zip)
      return
    }
    const read = await Promise.all(
      Array.from(list).map(async (f) => ({
        name: f.name,
        content: await f.text(),
      }))
    )
    setFiles(read)
  }

  const items = buildItems()
  // With the browser doing the fetching, a folder link is expanded here too -
  // the server-side background importer is only for a connected server.
  const folderUrl = viaBrowser ? null : folderUrlOf(items)
  const bgActive =
    !!runId && bg?.status !== "success" && bg?.status !== "failed"
  const canRun =
    items.length > 0 &&
    !run.isPending &&
    !startBg.isPending &&
    !bgActive &&
    !fetching

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        onOpenChange(o)
        if (!o) reset()
      }}
    >
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle>Import {spec.many}</DialogTitle>
          <DialogDescription>
            Paste GitHub links, one per line, or the YAML itself. A folder link
            imports everything in it.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3">
          <Textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={`https://github.com/${spec.repo}/tree/master/${spec.folder}`}
            className="min-h-28 font-mono text-[12px]"
          />
          <div className="flex flex-wrap items-center gap-3">
            <input
              aria-label={onZip ? "YAML files or a zip" : "YAML files"}
              ref={fileRef}
              type="file"
              accept={onZip ? ".yaml,.yml,.zip" : ".yaml,.yml"}
              multiple
              disabled={zipPending}
              onChange={(e) => void onFiles(e.target.files)}
              className="text-[12px] file:mr-2 file:rounded-md file:border file:border-border file:bg-transparent file:px-2 file:py-1 file:text-[12px] file:text-foreground"
            />
            {zipPending && (
              <span className="text-[12px] text-muted-foreground">
                Uploading…
              </span>
            )}
            {files.length > 0 && (
              <span className="num text-[11px] text-muted-foreground">
                {files.length} file{files.length === 1 ? "" : "s"} loaded
              </span>
            )}
          </div>
          {spec.stack && (
            <FormCheckbox
              className="text-[12px] text-muted-foreground"
              label={
                <>
                  Stackable - rewrite the leading slot digit to{" "}
                  <code className="font-mono">{"{position}"}</code>
                </>
              }
              checked={stack}
              onChange={setStack}
            />
          )}
          <FormCheckbox
            className="text-[12px] text-muted-foreground"
            label="Fetch with my browser"
            hint="for a server without internet access - the links are downloaded here and the YAML is sent up"
            checked={viaBrowser}
            onChange={setViaBrowser}
          />
          {fetching && (
            <p className="num text-[12px] text-muted-foreground">
              Fetching {fetching.done} of {fetching.total} files…
            </p>
          )}

          {runId && bg && (
            <div className="rounded-md border border-border p-3">
              <div className="flex items-center justify-between text-[12px]">
                <span className="font-medium">
                  {bg.status === "success"
                    ? "Import complete"
                    : bg.status === "failed"
                      ? "Import failed"
                      : "Importing folder…"}
                </span>
                <span className="num text-muted-foreground">
                  {bg.progress.done ?? 0}/{bg.progress.total ?? "…"}
                </span>
              </div>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full rounded-full bg-primary transition-all"
                  style={{
                    width: bg.progress.total
                      ? `${Math.round(((bg.progress.done ?? 0) / bg.progress.total) * 100)}%`
                      : "8%",
                  }}
                />
              </div>
              <div className="mt-1.5 flex gap-3 text-[11px] text-muted-foreground">
                <span className="text-emerald-600 dark:text-emerald-400">
                  {bg.progress.created ?? 0} created
                </span>
                {(bg.progress.failed ?? 0) > 0 && (
                  <span className="text-red-600 dark:text-red-400">
                    {bg.progress.failed} failed
                  </span>
                )}
              </div>
              {bg.status === "failed" && bg.error && (
                <p className="mt-1.5 text-[11px] text-red-600 dark:text-red-400">
                  {bg.error}
                </p>
              )}
              {bg.failures?.length > 0 && (
                <ul className="mt-2 max-h-32 space-y-0.5 overflow-auto text-[11px] text-muted-foreground">
                  {bg.failures.slice(0, 20).map((f, i) => (
                    <li key={i} className="truncate">
                      <span className="font-mono">{f.name}</span> - {f.error}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {results && (
            <div className="max-h-56 space-y-2 overflow-auto rounded-md border border-border p-2">
              {results.map((r, i) => (
                <div key={i} className="flex items-start gap-2 text-[12px]">
                  {r.ok ? (
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
                  ) : (
                    <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-red-500" />
                  )}
                  <div className="min-w-0">
                    <span
                      className={cn(
                        "font-mono",
                        !r.ok && "text-muted-foreground"
                      )}
                    >
                      {r.name || "(unnamed)"}
                    </span>
                    {r.ok ? (
                      <span className="text-muted-foreground">
                        {" - "}
                        {Object.entries(r.created)
                          .filter(([, n]) => n > 0)
                          .map(([k, n]) => `${n} ${k.replaceAll("_", " ")}`)
                          .join(", ") || "no components"}
                      </span>
                    ) : (
                      <span className="text-red-600 dark:text-red-400">
                        {" - "}
                        {r.error}
                      </span>
                    )}
                    {r.skipped.length > 0 && (
                      <ul className="mt-0.5 list-inside list-disc text-[11px] text-muted-foreground">
                        {r.skipped.map((s, j) => (
                          <li key={j}>{s}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          <div className="flex items-center justify-end gap-2">
            <Button variant="ghost" onClick={() => onOpenChange(false)}>
              Close
            </Button>
            <Button
              writes="POST /api/device-types/import-folder/"
              onClick={() =>
                folderUrl ? startBg.mutate(folderUrl) : run.mutate()
              }
              disabled={!canRun}
            >
              {run.isPending || startBg.isPending || bgActive
                ? "Importing…"
                : folderUrl
                  ? "Import folder"
                  : "Import"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
