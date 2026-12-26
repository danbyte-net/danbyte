import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Lock } from "lucide-react"
import { toast } from "sonner"

import { TABLES, type TableMeta } from "@/lib/tables"
import { putTableDefault, deleteTableDefault } from "@/lib/use-table-preference"
import { api, type ColumnPref, type ColumnPrefSummary } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { parseLayout } from "@/lib/sidebar-layout"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SettingsCard } from "@/components/settings/settings-card"

/** The columns of every table, as an administrator published them for the
 * tenant. A table that is not here has the columns it came with. */
export function TableLayoutsCard() {
  const qc = useQueryClient()
  const summary = useQuery({
    queryKey: ["col-prefs-bulk"],
    queryFn: () =>
      api<Record<string, ColumnPrefSummary>>("/api/prefs/columns/"),
    staleTime: 60_000,
  })
  const [adding, setAdding] = useState<string | null>(null)
  const has = (t: TableMeta) => !!summary.data?.[t.id]?.has_tenant_default
  const published = TABLES.filter(has).sort((a, b) =>
    a.label.localeCompare(b.label)
  )
  const publish = useMutation({
    mutationFn: async (id: string) => {
      const mine = await qc.fetchQuery({
        queryKey: ["col-pref", id],
        queryFn: () => api<ColumnPref>(`/api/prefs/columns/${id}/`),
      })
      return putTableDefault(id, {
        order: mine.data?.order ?? [],
        hidden: mine.data?.hidden ?? [],
        ...(mine.data?.pinned ? { pinned: mine.data.pinned } : {}),
        ...(mine.data?.widths ? { widths: mine.data.widths } : {}),
        forced: summary.data?.[id]?.is_forced ?? false,
      })
    },
    onSuccess: (_d, id) => {
      setAdding(null)
      toast.success("Published")
      void qc.invalidateQueries({ queryKey: ["col-pref", id] })
      void qc.invalidateQueries({ queryKey: ["col-prefs-bulk"] })
    },
    onError: (e) => apiErrorToast(e),
  })

  return (
    <SettingsCard
      title="Table layouts"
      description="Give everyone in the tenant the columns that you have in a table now. Users can still choose their own, unless you lock the table."
      layout="flush"
      footer={
        <div className="flex w-full items-center gap-2">
          <Combobox
            className="w-72"
            aria-label="Table"
            value={adding}
            onChange={setAdding}
            options={TABLES.filter((t) => !has(t)).map((t) => ({
              value: t.id,
              label: t.label,
              hint: t.area,
            }))}
            placeholder="Choose a table"
            searchPlaceholder="Search tables…"
            emptyText="No tables found."
          />
          <Button
            size="sm"
            variant="outline"
            disabled={!adding || publish.isPending}
            onClick={() => adding && publish.mutate(adding)}
          >
            {publish.isPending ? "Publishing…" : "Publish my columns"}
          </Button>
        </div>
      }
    >
      {summary.isError ? (
        <div className="p-4">
          <QueryError error={summary.error} />
        </div>
      ) : summary.isPending ? (
        <Loading />
      ) : published.length === 0 ? (
        <p className="p-4 text-sm text-muted-foreground">
          All tables have the columns they came with.
        </p>
      ) : (
        <div className="max-h-96 divide-y divide-border overflow-y-auto">
          {published.map((t) => (
            <PublishedTable
              key={t.id}
              table={t}
              locked={summary.data[t.id].is_forced}
              onPublish={() => publish.mutate(t.id)}
              busy={publish.isPending}
            />
          ))}
        </div>
      )}
    </SettingsCard>
  )
}

// The tenant's starting sidebar (#285): what members with no layout of their
// own get. Published from your own layout, the way a table default is.
export function SidebarDefaultCard() {
  const qc = useQueryClient()
  const { values } = useUserPrefs()
  const mine = parseLayout(values.sidebar)
  const current = useQuery({
    queryKey: ["sidebar-default"],
    queryFn: () => api<{ data: unknown }>("/api/prefs/sidebar/default/"),
    staleTime: 60_000,
  })
  const published = parseLayout(current.data?.data) !== null
  const done = (msg: string) => {
    toast.success(msg)
    qc.invalidateQueries({ queryKey: ["sidebar-default"] })
    qc.invalidateQueries({ queryKey: ["user-prefs"] })
  }
  const publish = useMutation({
    mutationFn: () =>
      api("/api/prefs/sidebar/default/", {
        method: "PUT",
        body: JSON.stringify(mine),
      }),
    onSuccess: () => done("Sidebar set as default"),
    onError: (e) => apiErrorToast(e),
  })
  const clear = useMutation({
    mutationFn: () => api("/api/prefs/sidebar/default/", { method: "DELETE" }),
    onSuccess: () => done("Sidebar default deleted"),
    onError: (e) => apiErrorToast(e),
  })
  const busy = publish.isPending || clear.isPending
  return (
    <SettingsCard
      title="Menu"
      description={
        <>
          Use your own sidebar as the default for everyone in this tenant. To
          change your own, open{" "}
          <Link to="/preferences" hash="sidebar" className="link">
            Preferences → Menu
          </Link>
          .
        </>
      }
    >
      <div className="flex items-center gap-1 text-sm">
        <span className="min-w-0 flex-1 truncate text-muted-foreground">
          {published ? "Set" : "Not set"}
        </span>
        <Button
          variant="ghost"
          size="sm"
          className="h-7 shrink-0 px-2 text-xs"
          disabled={busy || !mine}
          onClick={() => publish.mutate()}
        >
          {publish.isPending ? "Saving…" : "Use my sidebar"}
        </Button>
        <Button
          variant="ghost"
          size="sm"
          className="h-7 shrink-0 px-2 text-xs text-destructive"
          disabled={busy || !published}
          onClick={() => clear.mutate()}
        >
          {clear.isPending ? "Deleting…" : "Delete"}
        </Button>
      </div>
    </SettingsCard>
  )
}

function PublishedTable({
  table,
  locked,
  onPublish,
  busy,
}: {
  table: TableMeta
  locked: boolean
  onPublish: () => void
  busy: boolean
}) {
  const qc = useQueryClient()
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["col-pref", table.id] })
    void qc.invalidateQueries({ queryKey: ["col-prefs-bulk"] })
  }
  const lock = useMutation({
    mutationFn: (forced: boolean) =>
      api(`/api/prefs/columns/${table.id}/default/`, {
        method: "PUT",
        body: JSON.stringify({ forced }),
      }),
    onSuccess: (_d, forced) => {
      toast.success(forced ? "Locked" : "Unlocked")
      done()
    },
    onError: (e) => apiErrorToast(e),
  })
  const remove = useMutation({
    mutationFn: () => deleteTableDefault(table.id),
    onSuccess: () => {
      toast.success("Removed")
      done()
    },
    onError: (e) => apiErrorToast(e),
  })
  const off = busy || lock.isPending || remove.isPending
  const cls = "h-7 shrink-0 px-2 text-xs"
  return (
    <div className="flex flex-wrap items-center gap-1 px-4 py-1.5 text-sm">
      <span className="min-w-40 flex-1 truncate">
        {table.label}
        <span className="ml-2 text-[11px] text-muted-foreground">
          {table.area}
        </span>
      </span>
      {locked && (
        <span className="mr-1 inline-flex shrink-0 items-center gap-1 text-[11px] text-muted-foreground">
          <Lock className="h-3 w-3" /> Locked
        </span>
      )}
      <Button
        variant="ghost"
        size="sm"
        className={cls}
        disabled={off}
        onClick={onPublish}
      >
        Publish my columns
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className={cls}
        disabled={off}
        onClick={() => lock.mutate(!locked)}
      >
        {locked ? "Unlock" : "Lock"}
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className={cls + " text-destructive"}
        disabled={off}
        onClick={() => remove.mutate()}
      >
        Remove
      </Button>
    </div>
  )
}
