import { useEffect, useMemo, useState } from "react"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { Plus, Search, X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  SharedCredential,
  SharedLoginHost,
  SharedLoginHosts,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { sharedLoginHostColumns } from "@/components/columns/shared-login-host-columns"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import {
  SHARED_LOGINS_URL,
  sharedLoginMoved,
  stopUsing,
} from "@/components/logins/set-login"
import { whyHere } from "@/components/logins/why-here"
import { OneToolbar } from "@/components/monitoring/monitored-addresses"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

const KINDS: Record<string, string> = {
  device: "Devices",
  virtualmachine: "Virtual machines",
}
const NO_FILTER = { kind: "", site: "", role: "", by: "" }
type Filters = typeof NO_FILTER

/** The hosts a shared login is used on, and why each. The server filters and
 * pages, so a login for all hosts is no longer a list than one for three. */
export function SharedLoginHostsTab({
  login,
  onAdd,
}: {
  login: SharedCredential
  onAdd?: () => void
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const { values } = useUserPrefs()
  const size = Math.min(Number(values.page_size) || 25, 200)
  const [draft, setDraft] = useState("")
  const [search, setSearch] = useState("")
  const [filters, setFilters] = useState<Filters>(NO_FILTER)
  const [page, setPage] = useState(1)
  useEffect(() => {
    const t = setTimeout(() => setSearch(draft.trim()), 300)
    return () => clearTimeout(t)
  }, [draft])

  const params = new URLSearchParams({
    page_size: String(size),
    page: String(page),
  })
  if (search) params.set("search", search)
  for (const [k, v] of Object.entries(filters)) if (v) params.set(k, v)
  const url = (p: URLSearchParams) =>
    `${SHARED_LOGINS_URL}${login.id}/used-on/?${p}`
  const q = useQuery({
    queryKey: ["shared-credentials", login.id, "used-on", params.toString()],
    queryFn: () => api<SharedLoginHosts>(url(params)),
    placeholderData: keepPreviousData,
  })
  const stop = useMutation({
    mutationFn: (h: SharedLoginHost) => stopUsing(h.kind, h.id, login.id),
    onSuccess: (_, h) => {
      const rule = h.why.filter((w) => w.by !== "host")
      toast.success(
        rule.length
          ? `Still used on ${h.name}. ${whyHere(rule, "")}.`
          : `No longer used on ${h.name}`
      )
    },
    onError: (err) => apiErrorToast(err),
    onSettled: () => sharedLoginMoved(qc),
  })
  const ssh = login.kind === "ssh_key" || login.kind === "ssh_password"
  const mayStop = canDo("sharedcredential", "change")
  const { mutate } = stop
  const columns = useMemo(
    () => sharedLoginHostColumns({ ssh, onStop: mayStop ? mutate : undefined }),
    [ssh, mayStop, mutate]
  )
  if (q.isLoading) return <Loading />
  const d = q.data
  if (!d) return <QueryError error={q.error} />
  const hidden = d.hidden > 0 && (
    <span className="text-xs text-muted-foreground">
      and {d.hidden.toLocaleString()} you can't see
    </span>
  )
  const add = onAdd && (
    <Button
      writes="PATCH /api/monitoring/shared-credentials/{}/"
      size="sm"
      variant="outline"
      onClick={onAdd}
    >
      <Plus className="h-3.5 w-3.5" /> Add hosts
    </Button>
  )
  if (!d.total)
    return (
      <EmptyState
        title={d.hidden ? "No host you can see" : "Not used on any host yet"}
      >
        <div className="space-y-3">
          <p>
            {hidden ? (
              <>It is used on {d.hidden.toLocaleString()} you can't see.</>
            ) : (
              "Choose hosts one by one, or a rule that hosts match."
            )}
          </p>
          {add}
        </div>
      </EmptyState>
    )
  const set = (k: keyof Filters) => (v: string) => {
    setFilters((f) => ({ ...f, [k]: v }))
    setPage(1)
  }
  const named = (k: "site" | "role", none: string) =>
    d.facets[k].map((f) => ({
      value: f.id || "none",
      label: `${f.name || none} (${f.count})`,
    }))
  const filtered = !!search || Object.values(filters).some(Boolean)
  return (
    <OneToolbar
      tools={
        <>
          <div className="relative w-56">
            <Search className="absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={draft}
              onChange={(e) => {
                setDraft(e.target.value)
                setPage(1)
              }}
              placeholder="Name, address, site…"
              aria-label="Search hosts"
              className="h-8 pl-8 text-xs"
            />
          </div>
          {d.facets.kind.length > 1 && (
            <Pick
              label="Kind"
              all="All kinds"
              value={filters.kind}
              onChange={set("kind")}
              options={d.facets.kind.map((f) => ({
                value: f.id,
                label: `${KINDS[f.id]} (${f.count})`,
              }))}
            />
          )}
          <Pick
            label="Site"
            all="All sites"
            value={filters.site}
            onChange={set("site")}
            options={named("site", "No site")}
          />
          <Pick
            label="Role"
            all="All roles"
            value={filters.role}
            onChange={set("role")}
            options={named("role", "No role")}
          />
          <Pick
            label="Why"
            all="Any reason"
            value={filters.by}
            onChange={set("by")}
            options={[
              { value: "hand", label: "Set by hand" },
              { value: "rule", label: "By the rule" },
            ]}
          />
          {filtered && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setFilters(NO_FILTER)
                setDraft("")
                setSearch("")
                setPage(1)
              }}
            >
              <X className="h-3.5 w-3.5" /> Show all
            </Button>
          )}
          {hidden}
          <span className="ml-auto">{add}</span>
        </>
      }
    >
      <DataTable<SharedLoginHost>
        columns={columns}
        data={d.results}
        tableId="shared-login-hosts"
        exportName={`${login.name}-hosts`}
        flexColumn="why"
        autoColumns={false}
        refreshing={q.isPlaceholderData}
        exportAll={async () => {
          const out: SharedLoginHost[] = []
          const all = new URLSearchParams(params)
          all.set("page_size", "200")
          for (let n = 1; n <= 100; n++) {
            all.set("page", String(n))
            const r = await api<SharedLoginHosts>(url(all))
            out.push(...r.results)
            if (out.length >= r.count || !r.results.length) break
          }
          return out
        }}
        serverPagination={{
          page: d.page,
          pageCount: Math.max(1, Math.ceil(d.count / size)),
          totalRows: d.count,
          onPageChange: setPage,
        }}
      />
    </OneToolbar>
  )
}

/** One filter over the table. */
function Pick({
  label,
  all,
  value,
  onChange,
  options,
}: {
  label: string
  all: string
  value: string
  onChange: (v: string) => void
  options: { value: string; label: string }[]
}) {
  return (
    <Select
      value={value || "all"}
      onValueChange={(v) => onChange(v === "all" ? "" : v)}
    >
      <SelectTrigger aria-label={label} className="h-8 w-40 text-xs">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{all}</SelectItem>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
