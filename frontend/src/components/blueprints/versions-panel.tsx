import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Blueprint,
  BlueprintVersion,
  BlueprintVersionDiff,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { FormSelect } from "@/components/forms"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { TimeCell } from "@/components/cells/time-ago"
import { dash } from "@/components/cells/dash"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { CodeEditor } from "@/components/code-editor"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { DiffLine } from "@/components/device-drift-panel"
import { PersonLink } from "@/components/user-avatar"

// A blueprint's saved versions (docs/features/blueprints.md, Versions): the
// list, one version's YAML, a line diff of two, and Restore, which saves an
// old body as the next version.

type View = "list" | "view" | "diff"

export const blueprintVersionsQuery = (
  blueprint: Pick<Blueprint, "id" | "version">
) => ({
  queryKey: ["blueprint-versions", blueprint.id, blueprint.version],
  queryFn: () =>
    api<BlueprintVersion[]>(`/api/blueprints/${blueprint.id}/versions/`),
})

export function BlueprintVersionsPanel({
  blueprint,
}: {
  blueprint: Blueprint
}) {
  const base = `/api/blueprints/${blueprint.id}/versions/`
  const [view, setView] = useState<View>("list")
  const [shown, setShown] = useState<number | null>(null)
  const [pair, setPair] = useState<{ from: number | null; to: number | null }>({
    from: null,
    to: null,
  })
  const [restoring, setRestoring] = useState<BlueprintVersion | null>(null)
  const { canDo } = useMe()
  const qc = useQueryClient()
  const q = useQuery(blueprintVersionsQuery(blueprint))
  const restore = useMutation({
    mutationFn: (v: BlueprintVersion) =>
      api<Blueprint>(`${base}${v.version}/restore/`, { method: "POST" }),
    onSuccess: (b, v) => {
      toast.success(`Restored v${v.version} as v${b.version}`)
      setRestoring(null)
      setView("list")
      void qc.invalidateQueries({ queryKey: ["blueprint", blueprint.id] })
      void qc.invalidateQueries({ queryKey: ["blueprints"] })
      void qc.invalidateQueries({ queryKey: ["blueprint-versions"] })
    },
    onError: (err) => apiErrorToast(err),
  })

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const rows = q.data ?? []
  if (rows.length === 0) return <EmptyState title="No saved versions yet." />
  const canRestore = canDo("blueprint", "change")

  const columns: SimpleColumn<BlueprintVersion>[] = [
    {
      id: "version",
      header: "Version",
      cell: (v) => (
        <span className="flex items-center gap-2 whitespace-nowrap">
          <span className="font-medium tabular-nums">v{v.version}</span>
          {v.current && <Badge variant="secondary">Current</Badge>}
        </span>
      ),
    },
    {
      id: "when",
      header: "Saved",
      cell: (v) => <TimeCell iso={v.created_at} />,
    },
    {
      id: "who",
      header: "By",
      cell: (v) =>
        v.created_by ? (
          <PersonLink name={v.created_by.name} id={v.created_by.id} />
        ) : (
          dash
        ),
    },
    {
      id: "note",
      header: "Note",
      flex: true,
      cell: (v) =>
        v.note ? <span className="text-muted-foreground">{v.note}</span> : dash,
    },
    {
      id: "deployments",
      header: "Deployments",
      align: "right",
      cell: (v) => <span className="tabular-nums">{v.deployments}</span>,
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (v, i) => (
        <span className="inline-flex gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setShown(v.version)
              setView("view")
            }}
          >
            View
          </Button>
          {i !== 0 && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setPair({ from: v.version, to: rows[0].version })
                setView("diff")
              }}
            >
              Compare to latest
            </Button>
          )}
          {canRestore && !v.current && (
            <Button size="sm" variant="outline" onClick={() => setRestoring(v)}>
              Restore
            </Button>
          )}
        </span>
      ),
    },
  ]

  return (
    <div className="grid gap-3">
      <SegmentedTabs
        label="Versions"
        items={[
          { value: "list", label: "History", count: rows.length },
          { value: "view", label: "View" },
          { value: "diff", label: "Compare" },
        ]}
        value={view}
        onValueChange={setView}
      />
      {view === "list" && (
        <SimpleTable columns={columns} data={rows} getRowKey={(v) => v.id} />
      )}
      {view === "view" && (
        <VersionView
          base={base}
          rows={rows}
          number={shown ?? rows[0].version}
          onPick={setShown}
        />
      )}
      {view === "diff" && (
        <VersionDiff base={base} rows={rows} pair={pair} onPair={setPair} />
      )}
      <ConfirmDialog
        writes="POST /api/blueprints/{}/versions/{}/restore/"
        open={!!restoring}
        onOpenChange={(o) => !o && setRestoring(null)}
        title={restoring ? `Restore v${restoring.version}?` : "Restore"}
        description={
          restoring &&
          `Its YAML is saved as v${blueprint.version + 1}. Nothing is lost: v${blueprint.version} stays in the history.`
        }
        confirmLabel="Restore"
        pendingLabel="Restoring…"
        destructive={false}
        pending={restore.isPending}
        onConfirm={() => restoring && restore.mutate(restoring)}
      />
    </div>
  )
}

function versionOptions(rows: BlueprintVersion[]) {
  return rows.map((v) => ({
    value: String(v.version),
    label: v.note ? `v${v.version} · ${v.note}` : `v${v.version}`,
  }))
}

function VersionView({
  base,
  rows,
  number,
  onPick,
}: {
  base: string
  rows: BlueprintVersion[]
  number: number
  onPick: (n: number) => void
}) {
  const q = useQuery({
    queryKey: ["blueprint-version", base, number],
    queryFn: () => api<BlueprintVersion>(`${base}${number}/`),
    staleTime: Infinity,
  })
  return (
    <div className="grid gap-3">
      <div className="max-w-xs">
        <FormSelect
          label="Version"
          value={String(number)}
          onChange={(v) => v && onPick(Number(v))}
          options={versionOptions(rows)}
        />
      </div>
      {q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : (
        <CodeEditor
          value={q.data?.body ?? ""}
          language="yaml"
          readOnly
          height="28rem"
          aria-label={`Blueprint YAML v${number}`}
        />
      )}
    </div>
  )
}

function VersionDiff({
  base,
  rows,
  pair,
  onPair,
}: {
  base: string
  rows: BlueprintVersion[]
  pair: { from: number | null; to: number | null }
  onPair: (p: { from: number | null; to: number | null }) => void
}) {
  // Default: the one before the newest against the newest.
  const from = pair.from ?? rows.at(1)?.version ?? null
  const to = pair.to ?? rows.at(0)?.version ?? null
  const q = useQuery({
    queryKey: ["blueprint-version-diff", base, from, to],
    queryFn: () =>
      api<BlueprintVersionDiff>(`${base}diff/?from=${from}&to=${to}`),
    enabled: from !== null && to !== null && from !== to,
    staleTime: Infinity,
  })
  if (rows.length < 2)
    return (
      <EmptyState title="Nothing to compare yet.">
        Comparing needs two versions.
      </EmptyState>
    )
  const options = versionOptions(rows)
  return (
    <div className="grid gap-3">
      <div className="grid max-w-xl gap-3 sm:grid-cols-2">
        <FormSelect
          label="From"
          value={from === null ? null : String(from)}
          onChange={(v) => onPair({ from: v ? Number(v) : null, to })}
          options={options}
        />
        <FormSelect
          label="To"
          value={to === null ? null : String(to)}
          onChange={(v) => onPair({ from, to: v ? Number(v) : null })}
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
        <EmptyState title="Too large to compare." />
      ) : q.data && !q.data.diff ? (
        <p className="text-sm text-muted-foreground">No differences.</p>
      ) : q.data ? (
        <div className="grid gap-2">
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
