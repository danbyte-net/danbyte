import { savedName } from "@/lib/change-set-request"
import { useEffect, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Copy, Download, RefreshCw, Search } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  OxidizedConfig,
  OxidizedDeviceLink,
  OxidizedDiff,
  OxidizedVersion,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { copyWithToast } from "@/lib/clipboard"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { FormSelect } from "@/components/forms"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { TimeCell } from "@/components/cells/time-ago"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { MarkedConfig } from "@/components/compliance/config-marks"
import type { MarkedLines } from "@/components/compliance/config-marks"
import { DiffLine } from "@/components/device-drift-panel"
import { LanguagePicker } from "@/components/file-viewer"
import type { Highlight } from "@/components/file-viewer"
import {
  BUILTIN_HIGHLIGHT_OPTIONS,
  highlightLines,
  isBuiltin,
  pickHighlight,
  styleClass,
} from "@/components/file-viewer/highlight"

type View = "current" | "history" | "diff"

/** What the backups belong to: a device, or a virtual machine running a
 * network OS (#384). Same panel, same endpoints under another prefix, and
 * view_config on that object type. */
type Owner = "device" | "virtualmachine"

const OWNER: Record<Owner, { path: string; noun: string }> = {
  device: { path: "devices", noun: "device" },
  virtualmachine: { path: "virtual-machines", noun: "virtual machine" },
}

export function DeviceConfigBackups({ deviceId }: { deviceId: string }) {
  return <ConfigBackups owner="device" id={deviceId} />
}

export function VmConfigBackups({ vmId }: { vmId: string }) {
  return <ConfigBackups owner="virtualmachine" id={vmId} />
}

/** Gate: the Oxidized switch is on for the tenant and the user holds
 * view_config on the owner's type. The server enforces both; this only keeps
 * the panel out of the way of everyone else. */
function ConfigBackups({ owner, id }: { owner: Owner; id: string }) {
  const nodes = useOxidizedLinks(owner, id)
  return nodes.on ? <Backups owner={owner} id={id} nodes={nodes} /> : null
}

/** The Oxidized nodes of a device or VM. `links` stays undefined where
 * Oxidized is off or the reader may not see configurations. */
export function useOxidizedLinks(owner: Owner, id: string) {
  const { canDo } = useMe()
  const may = canDo(owner, "view_config")
  const enabled = useQuery({
    queryKey: ["integrations-enabled"],
    queryFn: () => api<Record<string, boolean>>("/api/integrations/enabled/"),
    staleTime: 60_000,
  })
  const on = may && !!enabled.data?.oxidized
  const q = useQuery({
    queryKey: ["oxidized-owner", owner, id],
    queryFn: () =>
      api<{ links: OxidizedDeviceLink[] }>(
        `/api/oxidized/${OWNER[owner].path}/${id}/`
      ),
    enabled: on,
  })
  return {
    on,
    links: on ? q.data?.links : undefined,
    isLoading: may && (enabled.isLoading || q.isLoading),
    isError: on && q.isError,
    error: q.error,
  }
}

function Backups({
  owner,
  id,
  nodes,
}: {
  owner: Owner
  id: string
  nodes: ReturnType<typeof useOxidizedLinks>
}) {
  const base = `/api/oxidized/${OWNER[owner].path}/${id}`
  const [linkId, setLinkId] = useState<string | null>(null)
  const [view, setView] = useState<View>("current")
  const links = nodes.links ?? []
  const link = links.find((l) => l.id === linkId) ?? links.at(0)

  if (nodes.links && !link)
    return (
      <Section
        title="Config backup"
        description={`No Oxidized node is linked to this ${OWNER[owner].noun}.`}
      >
        {null}
      </Section>
    )
  return (
    <Section title="Config backup" badge={link && <NodeBadge link={link} />}>
      {nodes.isLoading ? (
        <Loading />
      ) : nodes.isError ? (
        <QueryError error={nodes.error} />
      ) : !link ? null : (
        <div className="space-y-3">
          {links.length > 1 && (
            <SegmentedTabs
              value={link.id}
              onValueChange={setLinkId}
              items={links.map((l) => ({
                value: l.id,
                label: l.connection_name,
              }))}
            />
          )}
          <SegmentedTabs<View>
            value={view}
            onValueChange={setView}
            items={[
              { value: "current", label: "Current" },
              { value: "history", label: "History" },
              { value: "diff", label: "Diff" },
            ]}
          />
          <BackupView
            key={link.id}
            owner={owner}
            id={id}
            base={base}
            link={link}
            // The rules read the first one.
            checked={link === links[0]}
            view={view}
          />
        </div>
      )}
    </Section>
  )
}

function NodeBadge({ link }: { link: OxidizedDeviceLink }) {
  return (
    <Badge variant="secondary" className="font-mono">
      {link.full_name}
    </Badge>
  )
}

function BackupView({
  owner,
  id,
  base,
  link,
  checked,
  view,
}: {
  owner: Owner
  id: string
  base: string
  link: OxidizedDeviceLink
  checked: boolean
  view: View
}) {
  const qs = `?link=${link.id}`
  const versions = useQuery({
    queryKey: ["oxidized-versions", link.id],
    queryFn: () =>
      api<{ results: OxidizedVersion[]; history: boolean }>(
        `${base}/versions/${qs}`
      ),
  })
  const changed = useChangedSinceSeen(link.id, versions.data?.results[0]?.oid)
  const [viewing, setViewing] = useState<OxidizedVersion | null>(null)
  const [pair, setPair] = useState<{ from: string | null; to: string | null }>({
    from: null,
    to: null,
  })

  return (
    <div className="space-y-3">
      {changed && (
        <Badge variant="warning">Changed since you last looked</Badge>
      )}
      {view === "current" && (
        <CurrentConfig
          owner={owner}
          id={id}
          base={base}
          qs={qs}
          link={link}
          checked={checked}
        />
      )}
      {view === "history" &&
        (viewing ? (
          <VersionText
            owner={owner}
            id={id}
            base={base}
            qs={qs}
            version={viewing}
            onBack={() => setViewing(null)}
          />
        ) : (
          <History
            query={versions}
            onView={setViewing}
            onDiff={(oid) => setPair({ from: oid, to: "current" })}
          />
        ))}
      {view === "diff" && (
        <DiffPane
          base={base}
          qs={qs}
          versions={versions.data?.results ?? []}
          pair={pair}
          onPair={setPair}
        />
      )}
    </div>
  )
}

/** Remembers, per browser, the newest version this viewer has seen for a
 * node, and says when Oxidized has a newer one. A convenience only. */
function useChangedSinceSeen(linkId: string, latest: string | undefined) {
  const [changed, setChanged] = useState(false)
  useEffect(() => {
    if (!latest) return
    const key = `oxidized-seen:${linkId}`
    try {
      const seen = window.localStorage.getItem(key)
      setChanged(!!seen && seen !== latest)
      window.localStorage.setItem(key, latest)
    } catch {
      // storage blocked: no note, nothing else lost
    }
  }, [linkId, latest])
  return changed
}

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }))
  const a = document.createElement("a")
  a.href = url
  a.download = savedName(name)
  a.click()
  URL.revokeObjectURL(url)
}

function fileName(link: OxidizedDeviceLink, suffix = "") {
  return `${link.full_name.replace(/[^\w.-]+/g, "_")}${suffix}.cfg`
}

function CurrentConfig({
  owner,
  id,
  base,
  qs,
  link,
  checked,
}: {
  owner: Owner
  id: string
  base: string
  qs: string
  link: OxidizedDeviceLink
  checked: boolean
}) {
  const qc = useQueryClient()
  const [refresh, setRefresh] = useState(0)
  const q = useQuery({
    queryKey: ["oxidized-config", link.id, refresh],
    queryFn: () =>
      api<OxidizedConfig>(`${base}/config/${qs}${refresh ? "&refresh=1" : ""}`),
  })
  const fetchNow = useMutation({
    mutationFn: () =>
      api(`${base}/fetch-now/`, {
        method: "POST",
        body: JSON.stringify({ link: link.id }),
      }),
    onSuccess: () => {
      toast.success("Queued in Oxidized")
      void qc.invalidateQueries({ queryKey: ["oxidized-versions", link.id] })
    },
    onError: (e) => apiErrorToast(e),
  })

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return null
  const text = q.data.config
  return (
    <MarkedConfig
      type={owner}
      id={id}
      textId={q.data.text_id}
      newest
      source={checked ? "oxidized" : null}
    >
      {(marked) => (
        <ConfigText
          {...marked}
          text={text}
          meta={
            <span className="text-[12px] text-muted-foreground tabular-nums">
              {q.data.lines.toLocaleString()} lines
            </span>
          }
          actions={
            <>
              <Button
                size="sm"
                variant="outline"
                disabled={q.isFetching}
                onClick={() => setRefresh((n) => n + 1)}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {q.isFetching ? "Reloading…" : "Reload"}
              </Button>
              <Button
                writes="POST /api/oxidized/{}/{}/fetch-now/"
                size="sm"
                variant="outline"
                disabled={fetchNow.isPending}
                onClick={() => fetchNow.mutate()}
              >
                {fetchNow.isPending ? "Queueing…" : "Fetch now"}
              </Button>
            </>
          }
          fileName={fileName(link)}
        />
      )}
    </MarkedConfig>
  )
}

/** Colouring stops past this many lines; the text stays whole. */
const HIGHLIGHT_MAX_LINES = 5000

function matches(line: string, needle: string) {
  return line.toLowerCase().includes(needle.trim().toLowerCase())
}

/** What a marked line has: its tint, and its number for the tooltip. */
function markOf(tints: MarkedLines["tints"], n: number) {
  const tint = tints?.get(n)
  return tint
    ? {
        "data-mark": n,
        tabIndex: -1,
        // Over the padding of the box, so that its edge stands clear of the text.
        className: `-mx-3 w-max min-w-[calc(100%+1.5rem)] px-3 ${tint}`,
      }
    : {}
}

/** The text as it is, with elements only for the marked lines. */
function PlainText({
  lines,
  tints,
}: {
  lines: string[]
  tints: ReadonlyMap<number, string>
}) {
  const out: React.ReactNode[] = []
  let from = 0
  for (const n of [...tints.keys()].sort((a, b) => a - b)) {
    if (n > lines.length) break
    if (n - 1 > from) out.push(lines.slice(from, n - 1).join("\n") + "\n")
    out.push(
      <div key={n} {...markOf(tints, n)}>
        {lines[n - 1] || "\n"}
      </div>
    )
    from = n
  }
  out.push(lines.slice(from).join("\n"))
  return out
}

/** One config line in colour, as React text runs. */
function Line({ runs }: { runs: [string, string | null][] }) {
  return (
    <>
      {runs.map(([tok, style], i) => {
        const cls = styleClass(style)
        return cls ? (
          <span key={i} className={cls}>
            {tok}
          </span>
        ) : (
          tok
        )
      })}
    </>
  )
}

/** Monospace config with a line filter, copy and download, coloured by the
 * detected or picked language. The text is rendered as React text, never as
 * markup. */
export function ConfigText({
  text,
  meta,
  actions,
  fileName: name,
  tints,
  reveal,
}: MarkedLines & {
  text: string
  meta?: React.ReactNode
  actions?: React.ReactNode
  fileName: string
}) {
  const [needle, setNeedle] = useState("")
  const [picked, setPicked] = useState<Highlight | "auto">("auto")
  const lines = useMemo(() => text.split(/\r\n?|\n/), [text])
  const pre = useRef<HTMLPreElement>(null)
  const [asked, setAsked] = useState(reveal)
  if (reveal !== asked) {
    setAsked(reveal)
    if (reveal && !matches(lines[reveal.line - 1] ?? "", needle)) setNeedle("")
  }
  useEffect(() => {
    const box = pre.current
    const line = box?.querySelector<HTMLElement>(
      `[data-mark="${reveal?.line}"]`
    )
    if (!box || !line) return
    const top =
      line.getBoundingClientRect().top - box.getBoundingClientRect().top
    box.scrollTop += top - (box.clientHeight - line.offsetHeight) / 2
    box.scrollLeft = 0
    // After the scroll, which closes tooltips.
    const timer = window.setTimeout(
      () => line.focus({ preventScroll: true }),
      80
    )
    return () => window.clearTimeout(timer)
  }, [reveal])
  const detected = useMemo(
    () => pickHighlight({ name, text, fallback: "netconf" }),
    [name, text]
  )
  const lang = picked === "auto" ? detected : picked
  const coloured = useMemo(
    () =>
      isBuiltin(lang) && lines.length <= HIGHLIGHT_MAX_LINES
        ? highlightLines(lang, lines.join("\n"))
        : null,
    [lang, lines]
  )
  const shown = useMemo(() => {
    if (!needle.trim()) return null
    const out: { no: number; line: string }[] = []
    lines.forEach((line, i) => {
      if (matches(line, needle)) out.push({ no: i + 1, line })
    })
    return out
  }, [lines, needle])

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-64">
          <Search className="pointer-events-none absolute top-1/2 left-2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={needle}
            onChange={(e) => setNeedle(e.target.value)}
            placeholder="Find in config…"
            className="h-8 pl-7"
            aria-label="Find in config"
          />
        </div>
        {shown && (
          <span className="text-[12px] text-muted-foreground tabular-nums">
            {shown.length.toLocaleString()} matching
          </span>
        )}
        {meta}
        <div className="ml-auto flex items-center gap-2">
          <LanguagePicker
            value={picked}
            detected={detected}
            onChange={setPicked}
            options={BUILTIN_HIGHLIGHT_OPTIONS}
          />
          {actions}
          <Button
            size="sm"
            variant="outline"
            onClick={() => void copyWithToast(text, "Config copied")}
          >
            <Copy className="h-3.5 w-3.5" /> Copy
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => download(name, text)}
          >
            <Download className="h-3.5 w-3.5" /> Download
          </Button>
        </div>
      </div>
      <pre
        ref={pre}
        data-testid="config-text"
        tabIndex={0}
        className="max-h-[32rem] overflow-auto rounded-md bg-muted/40 p-3 font-mono text-[12px] leading-relaxed"
      >
        {shown ? (
          shown.map((r) => (
            <div key={r.no} {...markOf(tints, r.no)}>
              <span className="mr-3 inline-block w-12 text-right text-muted-foreground select-none">
                {r.no}
              </span>
              {coloured ? <Line runs={coloured[r.no - 1]} /> : r.line}
            </div>
          ))
        ) : !text ? (
          "(empty)"
        ) : coloured ? (
          coloured.map((runs, i) => (
            <div key={i} {...markOf(tints, i + 1)}>
              <Line runs={runs} />
              {runs.length === 0 && "\n"}
            </div>
          ))
        ) : tints?.size ? (
          <PlainText lines={lines} tints={tints} />
        ) : (
          text
        )}
      </pre>
    </div>
  )
}

function History({
  query,
  onView,
  onDiff,
}: {
  query: ReturnType<
    typeof useQuery<{ results: OxidizedVersion[]; history: boolean }>
  >
  onView: (v: OxidizedVersion) => void
  onDiff: (oid: string) => void
}) {
  const columns: SimpleColumn<OxidizedVersion>[] = [
    {
      id: "date",
      header: "Date",
      cell: (v) => (v.date ? <TimeCell iso={v.date} /> : "-"),
    },
    { id: "author", header: "Author", cell: (v) => v.author || "-" },
    {
      id: "message",
      header: "Message",
      flex: true,
      cell: (v) => (
        <span className="text-muted-foreground">{v.message || "-"}</span>
      ),
    },
    {
      id: "oid",
      header: "Commit",
      cell: (v) => (
        <span className="font-mono text-xs">{v.oid.slice(0, 10)}</span>
      ),
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (v) => (
        <span className="inline-flex gap-2">
          <Button size="sm" variant="outline" onClick={() => onView(v)}>
            View
          </Button>
          <Button size="sm" variant="outline" onClick={() => onDiff(v.oid)}>
            Diff to current
          </Button>
        </span>
      ),
    },
  ]
  if (query.isLoading) return <Loading />
  if (query.isError) return <QueryError error={query.error} />
  const rows = query.data?.results ?? []
  if (!query.data?.history || rows.length === 0)
    return (
      <EmptyState title="No history">
        Oxidized keeps history with its git output.
      </EmptyState>
    )
  return <SimpleTable columns={columns} data={rows} getRowKey={(v) => v.oid} />
}

function VersionText({
  owner,
  id,
  base,
  qs,
  version,
  onBack,
}: {
  owner: Owner
  id: string
  base: string
  qs: string
  version: OxidizedVersion
  onBack: () => void
}) {
  const q = useQuery({
    queryKey: ["oxidized-version", base, version.oid],
    queryFn: () =>
      api<{ config: string; text_id: string }>(
        `${base}/versions/${version.oid}/${qs}`
      ),
  })
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  return (
    <MarkedConfig
      type={owner}
      id={id}
      textId={q.data?.text_id}
      newest={false}
      source="oxidized"
    >
      {(marked) => (
        <ConfigText
          {...marked}
          text={q.data?.config ?? ""}
          fileName={`${version.oid.slice(0, 10)}.cfg`}
          meta={
            <span className="inline-flex items-center gap-2 text-[12px] text-muted-foreground">
              <span className="font-mono">{version.oid.slice(0, 10)}</span>
              {version.date && <TimeCell iso={version.date} />}
            </span>
          }
          actions={
            <Button size="sm" variant="ghost" onClick={onBack}>
              Back
            </Button>
          }
        />
      )}
    </MarkedConfig>
  )
}

function DiffPane({
  base,
  qs,
  versions,
  pair,
  onPair,
}: {
  base: string
  qs: string
  versions: OxidizedVersion[]
  pair: { from: string | null; to: string | null }
  onPair: (p: { from: string | null; to: string | null }) => void
}) {
  const options = [
    { value: "current", label: "Current" },
    ...versions.map((v) => ({
      value: v.oid,
      label: `${v.oid.slice(0, 10)}${v.date ? ` · ${v.date.slice(0, 16).replace("T", " ")}` : ""}`,
    })),
  ]
  // Default: the previous version against the newest.
  const from = pair.from ?? versions.at(1)?.oid ?? versions.at(0)?.oid ?? null
  const to = pair.to ?? versions.at(0)?.oid ?? "current"
  const q = useQuery({
    queryKey: ["oxidized-diff", base, qs, from, to],
    queryFn: () =>
      api<OxidizedDiff>(`${base}/diff/${qs}&from=${from}&to=${to}`),
    enabled: !!from && !!to && from !== to,
  })
  if (versions.length === 0)
    return (
      <EmptyState title="Nothing to compare">
        Diffs need Oxidized's git history.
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
