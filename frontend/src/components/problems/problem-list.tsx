import { useMemo } from "react"
import { useNavigate } from "@tanstack/react-router"

import { KINDS } from "@/lib/problems"
import type { ProblemAccess, ProblemKind } from "@/lib/problems"
import { useDebounced } from "@/lib/use-debounced"
import { useUrlInt, useUrlPatch, useUrlText } from "@/lib/use-url-state"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { buildProblemColumns } from "@/components/columns/problem-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Combobox } from "@/components/ui/combobox"
import { useProblems } from "./use-problems"

const STATES = [
  { value: "", label: "Open" },
  { value: "closed", label: "Closed" },
  { value: "all", label: "All" },
] as const
type State = (typeof STATES)[number]["value"]
const CLOSED = "solved,not_a_problem,duplicate"

const HIDDEN = { kind: false }

/** The list of the team: what is open, newest first. */
export function ProblemList({
  tabs,
  access,
}: {
  tabs: React.ReactNode
  access: ProblemAccess
}) {
  const nav = useNavigate()
  const patch = useUrlPatch()
  const [q, setQ] = useUrlText("q", "", { replace: true })
  const search = useDebounced(q.trim(), 250)
  const [asked] = useUrlText("state")
  const state: State = STATES.find((s) => s.value === asked)?.value ?? ""
  const [team] = useUrlText("team")
  const [kind] = useUrlText("kind")
  const [page, setPage] = useUrlInt("page", 1, { min: 1 })
  const { values } = useUserPrefs()
  const size = Number(values.page_size) || 25

  const params = new URLSearchParams({
    page: String(page),
    page_size: String(size > 0 ? Math.min(size, 1000) : 1000),
  })
  if (state !== "all")
    params.set("status", state === "closed" ? CLOSED : "open")
  if (team) params.set("team", team)
  if (kind) params.set("object_type", kind)
  if (search) params.set("search", search)
  const list = useProblems(params.toString())
  const columns = useMemo(buildProblemColumns, [])
  const total = list.data?.count ?? 0
  const filtered = !!(team || kind || search || state)

  return (
    <ListPageShell
      title="Problems"
      tabs={tabs}
      count={list.data?.count}
      search={{
        value: q,
        onChange: (v) => {
          setQ(v)
          if (page > 1) setPage(1)
        },
        placeholder: "Search problems…",
      }}
      query={list}
      summary={
        <div className="flex flex-wrap items-center gap-2">
          <SegmentedTabs
            label="State"
            value={state}
            onValueChange={(v) =>
              patch({ state: v || undefined, page: undefined })
            }
            items={STATES}
          />
          {access.teams.length > 1 && (
            <Combobox
              aria-label="Team"
              className="h-8 w-44 shrink-0 text-xs"
              value={team || null}
              onChange={(v) => patch({ team: v ?? undefined, page: undefined })}
              options={access.teams.map((t) => ({
                value: t.id,
                label: t.name,
                color: t.color,
                badge: true,
              }))}
              noneLabel="All teams"
              placeholder="All teams"
            />
          )}
          <KindFilter
            value={kind as ProblemKind | ""}
            onChange={(v) => patch({ kind: v || undefined, page: undefined })}
          />
        </div>
      }
    >
      {total === 0 && !filtered ? (
        <EmptyState title="No open problems." />
      ) : (
        <DataTable
          data={list.data?.results ?? []}
          columns={columns}
          tableId="problems"
          flexColumn="text"
          initialColumnVisibility={HIDDEN}
          refreshing={list.isPlaceholderData}
          onRowClick={(p) =>
            void nav({ to: "/monitoring/problems/$id", params: { id: p.id } })
          }
          serverPagination={{
            page,
            pageCount: Math.max(1, Math.ceil(total / size)),
            totalRows: total,
            onPageChange: setPage,
          }}
        />
      )}
    </ListPageShell>
  )
}

export function KindFilter({
  value,
  onChange,
}: {
  value: ProblemKind | ""
  onChange: (v: ProblemKind | "") => void
}) {
  return (
    <Combobox
      aria-label="Kind of object"
      className="h-8 w-44 shrink-0 text-xs"
      value={value || null}
      onChange={(v) => onChange((v ?? "") as ProblemKind | "")}
      options={KINDS.map((k) => ({ value: k.kind, label: k.many }))}
      noneLabel="All objects"
      placeholder="All objects"
    />
  )
}
