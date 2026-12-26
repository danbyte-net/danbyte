import { useMemo } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type {
  ChangeAction,
  ChangeLogEntry,
  Paginated,
  PersonPage,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { VIA_OPTIONS } from "@/lib/audit-source"
import { useCurrentHref } from "@/lib/return-to"
import {
  useUrlEnum,
  useUrlInt,
  useUrlPatch,
  useUrlText,
} from "@/lib/use-url-state"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  ACTION_TABS,
  TYPE_OPTIONS,
  buildChangeLogColumns,
} from "@/components/columns/change-log-columns"

const PAGE = 50

/** The change log for this person: the same entries, read with the same
 * rights, as the Change log page. */
export function PersonActivityTab({ person }: { person: PersonPage }) {
  const patch = useUrlPatch()
  const [action] = useUrlEnum<ChangeAction | "all">("action", "all", [
    "all",
    "create",
    "update",
    "delete",
  ])
  const [type] = useUrlText("type", "all")
  const [via] = useUrlEnum("via", "all", ["all", "ui", "api", "system"])
  const [page, setPage] = useUrlInt("page", 1, { min: 1 })
  const set = (key: string, v: string) =>
    patch({ [key]: v === "all" ? undefined : v, page: undefined })

  const params = new URLSearchParams({ user_id: String(person.id) })
  if (action !== "all") params.set("action", action)
  if (type !== "all") params.set("object_type", type)
  if (via !== "all") params.set("via", via)
  const query = params.toString()
  const q = useQuery({
    queryKey: ["changelog", "person", query, page],
    queryFn: () =>
      api<Paginated<ChangeLogEntry>>(
        `/api/changelog/?${query}&page=${page}&page_size=${PAGE}`
      ),
    placeholderData: keepPreviousData,
  })
  const href = useCurrentHref()
  const columns = useMemo(() => buildChangeLogColumns(href, false), [href])
  const total = q.data?.count ?? 0

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <SegmentedTabs
          label="Action"
          value={action}
          onValueChange={(v) => set("action", v)}
          items={ACTION_TABS}
        />
        <Pick
          label="Object type"
          value={type}
          onChange={(v) => set("type", v)}
          options={TYPE_OPTIONS}
        />
        <Pick
          label="Source"
          value={via}
          onChange={(v) => set("via", v)}
          options={VIA_OPTIONS}
        />
      </div>
      {q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : total === 0 ? (
        <EmptyState title="No changes." />
      ) : (
        <DataTable
          data={q.data?.results ?? []}
          total={total}
          columns={columns}
          embedded
          flexColumn="changes"
          tableId="person-activity"
          exportName={`changes-${person.username}`}
          exportAll={async () =>
            (await apiAll<ChangeLogEntry>(`/api/changelog/?${query}`)).results
          }
          serverPagination={{
            page,
            pageCount: Math.max(1, Math.ceil(total / PAGE)),
            totalRows: total,
            onPageChange: setPage,
          }}
        />
      )}
    </div>
  )
}

function Pick({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: readonly { value: string; label: string }[]
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger aria-label={label} className="h-8 w-40 text-xs">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
