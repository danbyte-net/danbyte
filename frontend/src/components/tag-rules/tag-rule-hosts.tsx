import { useMemo, useState } from "react"
import { useNavigate, useSearch } from "@tanstack/react-router"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { Search } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { TagRule, TagRuleHostState, TagRuleHosts } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { TagBadge } from "@/components/cells/tag-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { ObjectLink } from "@/components/columns/compliance-columns"
import { ViolationDetail } from "@/components/compliance/compliance-shared"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

const PAGE = 50
type Row = TagRuleHosts["results"][number]
const EMPTY: Record<TagRuleHostState, string> = {
  tagged: "No host has a tag of this rule.",
  not_checked: "Every host was checked.",
  exception: "No exceptions.",
}

/** The hosts of a rule: tagged, not checked, and the ones it leaves alone. */
export function TagRuleHostList({ rule }: { rule: TagRule }) {
  const search: { state?: unknown } = useSearch({ strict: false })
  const nav = useNavigate()
  const qc = useQueryClient()
  const { canDo } = useMe()
  const state: TagRuleHostState =
    search.state === "not_checked" || search.state === "exception"
      ? search.state
      : "tagged"
  const [page, setPage] = useState(1)
  const [find, setFind] = useState("")
  const params = new URLSearchParams({
    state,
    page: String(page),
    page_size: String(PAGE),
    search: find.trim(),
  }).toString()
  const q = useQuery({
    queryKey: ["tag-rule-hosts", rule.id, params],
    queryFn: () =>
      api<TagRuleHosts>(`/api/tag-rules/${rule.id}/hosts/?${params}`),
    placeholderData: keepPreviousData,
  })
  const except = useMutation({
    mutationFn: ({ row, out }: { row: Row; out: boolean }) =>
      api(`/api/tag-rules/${rule.id}/exceptions/`, {
        method: out ? "POST" : "DELETE",
        body: JSON.stringify({
          object_type: row.object_type,
          object_id: row.object_id,
        }),
      }),
    onSuccess: (_r, { row, out }) => {
      toast.success(
        out
          ? `${row.object_repr} is not tagged by this rule`
          : `${row.object_repr} is checked again`
      )
      for (const key of ["tag-rule-hosts", "tag-rule", "tag-rules", "device"])
        void qc.invalidateQueries({ queryKey: [key] })
    },
    onError: (err) => apiErrorToast(err),
  })
  const canTag = canDo("tag", "change")
  const columns = useMemo<ColumnDef<Row>[]>(
    () => [
      {
        id: "host",
        accessorKey: "object_repr",
        header: "Host",
        cell: ({ row: { original: r } }) => (
          <ObjectLink
            objectType={r.object_type}
            id={r.object_id}
            label={r.object_repr}
          />
        ),
      },
      ...(state === "tagged"
        ? ([
            {
              id: "tags",
              header: "Tags",
              cell: ({ row: { original: r } }) => (
                <span className="inline-flex gap-1">
                  {r.tags.map((t) => (
                    <TagBadge key={t.id} tag={t} />
                  ))}
                </span>
              ),
            },
            {
              id: "since",
              accessorKey: "since",
              header: "Since",
              cell: ({ row: { original: r } }) =>
                r.since && <TimeCell iso={r.since} />,
            },
          ] satisfies ColumnDef<Row>[])
        : []),
      {
        id: "found",
        accessorKey: "detail",
        header: state === "not_checked" ? "Why" : "Found",
        cell: ({ row: { original: r } }) =>
          r.detail ? (
            <ViolationDetail
              detail={r.detail}
              link={r.link}
              className="text-muted-foreground"
            />
          ) : (
            <span className="text-muted-foreground">-</span>
          ),
      },
      {
        id: "site",
        accessorKey: "site_name",
        header: "Site",
        cell: ({ row: { original: r } }) => (
          <span className="text-muted-foreground">{r.site_name || "-"}</span>
        ),
      },
      ...(canTag && state !== "not_checked"
        ? ([
            {
              id: "actions",
              enableHiding: false,
              cell: ({ row: { original: r } }) =>
                canDo(r.object_type, "change") && (
                  <Button
                    writes={
                      state === "tagged"
                        ? "POST /api/tag-rules/{}/exceptions/"
                        : "DELETE /api/tag-rules/{}/exceptions/"
                    }
                    size="sm"
                    variant="outline"
                    className="h-7"
                    disabled={except.isPending}
                    onClick={() =>
                      except.mutate({ row: r, out: state === "tagged" })
                    }
                  >
                    {state === "tagged" ? "Don't tag this host" : "Check again"}
                  </Button>
                ),
            },
          ] satisfies ColumnDef<Row>[])
        : []),
    ],
    [state, canTag, canDo, except]
  )
  const counts = q.data?.counts
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <SegmentedTabs<TagRuleHostState>
          value={state}
          onValueChange={(v) => {
            setPage(1)
            void nav({
              to: "/tag-rules/$id",
              params: { id: rule.id },
              search: { tab: "hosts", state: v } as never,
              replace: true,
            })
          }}
          items={[
            { value: "tagged", label: "Tagged", count: counts?.tagged },
            {
              value: "not_checked",
              label: "Not checked",
              count: counts?.not_checked,
            },
            {
              value: "exception",
              label: "Exceptions",
              count: counts?.exception,
            },
          ]}
        />
        <div className="relative w-56">
          <Search className="absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={find}
            onChange={(e) => {
              setPage(1)
              setFind(e.target.value)
            }}
            placeholder="Search hosts…"
            aria-label="Search hosts"
            className="h-8 pl-8 text-xs"
          />
        </div>
      </div>
      {q.isError ? (
        <QueryError error={q.error} />
      ) : !q.data ? (
        <Loading />
      ) : q.data.count === 0 ? (
        <EmptyState title={find.trim() ? "No hosts match." : EMPTY[state]} />
      ) : (
        <DataTable
          data={q.data.results}
          columns={columns}
          flexColumn="found"
          embedded
          serverPagination={{
            page,
            pageCount: Math.ceil(q.data.count / PAGE),
            totalRows: q.data.count,
            onPageChange: setPage,
          }}
        />
      )}
    </div>
  )
}
