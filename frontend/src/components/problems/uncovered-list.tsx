import { useMemo, useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"

import { api } from "@/lib/api"
import type { Paginated } from "@/lib/api"
import { kindOf } from "@/lib/problems"
import type { ProblemKind, UncoveredObject } from "@/lib/problems"
import { useDebounced } from "@/lib/use-debounced"
import { useUrlInt, useUrlPatch, useUrlText } from "@/lib/use-url-state"
import { dash } from "@/components/cells/dash"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { ProblemObjectLink } from "./badges"
import { KindFilter } from "./problem-list"
import { problemKey } from "./use-problems"

const SIZE = 50

/** Objects nobody is responsible for: their pages have no button. */
export function UncoveredList({
  tabs,
  add,
}: {
  tabs: React.ReactNode
  add: React.ReactNode
}) {
  const patch = useUrlPatch()
  const [kind] = useUrlText("kind")
  const [page, setPage] = useUrlInt("page", 1, { min: 1 })
  const [name, setName] = useState("")
  const search = useDebounced(name.trim(), 300)
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(SIZE),
  })
  if (kind) params.set("object_type", kind)
  if (search) params.set("search", search)
  const q = useQuery({
    queryKey: problemKey("uncovered", params.toString()),
    queryFn: () =>
      api<Paginated<UncoveredObject>>(`/api/problems/uncovered/?${params}`),
    placeholderData: keepPreviousData,
  })
  const columns = useMemo<ColumnDef<UncoveredObject, unknown>[]>(
    () => [
      {
        id: "name",
        accessorKey: "name",
        header: "Name",
        enableSorting: false,
        cell: ({ row: { original: o } }) => <ProblemObjectLink object={o} />,
      },
      {
        id: "kind",
        accessorFn: (o) => kindOf(o.object_type).one,
        header: "Kind",
        enableSorting: false,
      },
      {
        id: "site",
        accessorFn: (o) => o.site?.name ?? "",
        header: "Site",
        enableSorting: false,
        cell: ({ row: { original: o } }) =>
          o.site ? (
            <Link to="/sites/$id" params={{ id: o.site.id }} className="link">
              {o.site.name}
            </Link>
          ) : (
            dash
          ),
      },
    ],
    []
  )
  const total = q.data?.count ?? 0
  return (
    <ListPageShell
      title="Problems"
      tabs={tabs}
      count={q.data?.count}
      add={add}
      query={q}
      search={{
        value: name,
        onChange: (v) => {
          setName(v)
          if (page > 1) setPage(1)
        },
        placeholder: "Search name…",
      }}
      summary={
        <KindFilter
          value={kind as ProblemKind | ""}
          onChange={(v) => patch({ kind: v || undefined, page: undefined })}
        />
      }
    >
      {total === 0 && !search && !kind ? (
        <EmptyState title="Every object has a rule." />
      ) : (
        <DataTable
          data={q.data?.results ?? []}
          columns={columns}
          tableId="problems-uncovered"
          flexColumn="name"
          refreshing={q.isPlaceholderData}
          serverPagination={{
            page,
            pageCount: Math.max(1, Math.ceil(total / SIZE)),
            totalRows: total,
            onPageChange: setPage,
          }}
        />
      )}
    </ListPageShell>
  )
}
