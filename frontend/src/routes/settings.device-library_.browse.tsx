import { useMemo, useState } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronLeft, RefreshCw, Upload } from "lucide-react"

import { api } from "@/lib/api"
import type {
  LibraryDevice,
  LibraryPack,
  ModelPackDetail,
  ModelPackLibrary,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { SettingsHeader } from "@/components/settings/settings-card"
import { TimeCell } from "@/components/cells/time-ago"
import { useTableFilters } from "@/components/table-filters"
import {
  buildLibraryDeviceColumns,
  buildLibraryPackColumns,
} from "@/components/columns/model-pack-library-columns"
import { ModelPackInstallDialog } from "@/components/model-pack-install-dialog"

type Tab = "packs" | "devices"

export const Route = createFileRoute("/settings/device-library_/browse")({
  // ?find=C9300-24P opens the Devices tab with that model searched for.
  validateSearch: (s: Record<string, unknown>): { find?: string } =>
    typeof s.find === "string" && s.find ? { find: s.find } : {},
  component: BrowseLibraryPage,
})

const LIBRARY_KEY = ["model-packs", "library"] as const

/** Settings → Device library → Browse library: the public device library's
 * packs and the types in them, read by the server (docs/dcim/model-packs.md
 * #browse-the-library). An install opens the install dialog at the check. */
function BrowseLibraryPage() {
  const qc = useQueryClient()
  const { canDo, isLoading: meLoading } = useMe()
  const canView = canDo("devicetype", "view")
  const { find } = Route.useSearch()
  const [tab, setTab] = useState<Tab>(find ? "devices" : "packs")
  const [dialog, setDialog] = useState(false)
  const [started, setStarted] = useState<ModelPackDetail | null>(null)

  const q = useQuery({
    queryKey: LIBRARY_KEY,
    queryFn: () => api<ModelPackLibrary>("/api/model-packs/library/"),
    enabled: canView,
    staleTime: 5 * 60_000,
  })

  const refresh = useMutation({
    mutationFn: () =>
      api<ModelPackLibrary>("/api/model-packs/library/?refresh=1"),
    onSuccess: (data) => qc.setQueryData(LIBRARY_KEY, data),
    onError: (e) => apiErrorToast(e),
  })

  const start = useMutation({
    mutationFn: (pack: LibraryPack) =>
      api<ModelPackDetail>("/api/model-packs/library/install/", {
        method: "POST",
        body: JSON.stringify({ id: pack.id }),
      }),
    onSuccess: (row) => {
      setStarted(row)
      setDialog(true)
    },
    onError: (e) => apiErrorToast(e),
  })

  const lib = q.data && !q.data.offline ? q.data : null
  const canInstall = !!q.data?.can_install
  const packs = useMemo(() => lib?.packs ?? [], [lib])
  const devices = useMemo(() => lib?.devices ?? [], [lib])
  const byId = useMemo(() => new Map(packs.map((p) => [p.id, p])), [packs])
  const pendingId = start.isPending ? start.variables.id : null
  const install = start.mutate
  const packColumns = useMemo(
    () =>
      buildLibraryPackColumns({ canInstall, onInstall: install, pendingId }),
    [canInstall, install, pendingId]
  )
  const deviceColumns = useMemo(
    () =>
      buildLibraryDeviceColumns({
        canInstall,
        onInstall: install,
        pendingId,
        packs: byId,
      }),
    [canInstall, install, pendingId, byId]
  )
  const packFilters = useTableFilters(packColumns, packs)
  const deviceFilters = useTableFilters<LibraryDevice>(deviceColumns, devices)

  if (meLoading) return null
  if (!canView)
    return (
      <p className="text-sm text-muted-foreground">
        You don't have permission to view device types.
      </p>
    )

  const openUpload = () => {
    setStarted(null)
    setDialog(true)
  }
  const f = tab === "packs" ? packFilters : deviceFilters

  return (
    <div className="space-y-4">
      <Button variant="ghost" size="sm" asChild className="h-6 px-1">
        <Link to="/settings/device-library">
          <ChevronLeft className="h-3 w-3" /> Device library
        </Link>
      </Button>
      <div className="flex flex-wrap items-start gap-3">
        <SettingsHeader title="Browse library">
          Packs from the public device library.
        </SettingsHeader>
        {lib && (
          <div className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1 whitespace-nowrap">
              Fetched <TimeCell iso={lib.fetched_at} />
            </span>
            {canInstall && (
              <Button
                size="sm"
                variant="outline"
                disabled={refresh.isPending}
                onClick={() => refresh.mutate()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {refresh.isPending ? "Refreshing…" : "Refresh"}
              </Button>
            )}
          </div>
        )}
      </div>

      {q.isError ? (
        <QueryError error={q.error} />
      ) : q.isLoading || !q.data ? (
        <Loading />
      ) : q.data.offline ? (
        <EmptyState title="The library needs internet access">
          <p>{q.data.detail}</p>
          <p>Packs can be uploaded as a .zip.</p>
          {canInstall && (
            <Button
              size="sm"
              variant="outline"
              className="mt-3"
              onClick={openUpload}
            >
              <Upload className="h-3.5 w-3.5" /> Upload .zip…
            </Button>
          )}
        </EmptyState>
      ) : (
        <>
          <SegmentedTabs
            items={[
              { value: "packs", label: "Packs", count: packs.length },
              { value: "devices", label: "Devices", count: devices.length },
            ]}
            value={tab}
            onValueChange={setTab}
            label="Library sections"
          />
          <div className="grid min-w-0 overflow-hidden rounded-lg border border-border lg:grid-cols-[auto_minmax(0,1fr)]">
            {f.rail}
            <div className="flex min-w-0 flex-col gap-2 p-3">
              {tab === "packs" ? (
                <DataTable
                  key="packs"
                  tableId="model-pack-library"
                  data={packFilters.filteredRows}
                  columns={packFilters.columns}
                  flexColumn="description"
                  autoColumns={false}
                  searchable
                  searchPlaceholder="Search packs…"
                />
              ) : (
                <DataTable
                  key="devices"
                  tableId="model-pack-library-devices"
                  data={deviceFilters.filteredRows}
                  columns={deviceFilters.columns}
                  flexColumn="model"
                  autoColumns={false}
                  searchable
                  searchPlaceholder="Search devices…"
                  initialSearch={find}
                />
              )}
            </div>
          </div>
        </>
      )}
      <ModelPackInstallDialog
        open={dialog}
        onOpenChange={(o) => {
          setDialog(o)
          if (!o) {
            setStarted(null)
            void qc.invalidateQueries({ queryKey: LIBRARY_KEY })
          }
        }}
        startWith={started}
      />
    </div>
  )
}
