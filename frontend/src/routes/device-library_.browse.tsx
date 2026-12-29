import { useCallback, useMemo, useRef, useState } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronLeft, RefreshCw, X } from "lucide-react"
import { toast } from "sonner"

import { api, ApiError, apiErrorMessage } from "@/lib/api"
import type {
  LibraryOffer,
  LibraryPack,
  LibrarySource,
  ModelPackDetail,
  ModelPackLibrary,
  OfferedPack,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import {
  fetchPackZip,
  handOverLibrary,
  reachableLibrary,
} from "@/lib/library-browser"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { FilterPanelScope } from "@/components/filter-panel"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { DeviceTypeImportDialog } from "@/components/device-type-import-dialog"
import { LibraryOffline } from "@/components/library-offline"
import { LibraryTypes } from "@/components/library-types"
import { Loading } from "@/components/loading"
import { ModelPackInstallDialog } from "@/components/model-pack-install-dialog"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { SettingsHeader } from "@/components/settings/settings-card"
import { TimeCell } from "@/components/cells/time-ago"
import { useTableFilters } from "@/components/table-filters"
import { buildLibraryPackColumns } from "@/components/columns/model-pack-library-columns"

const TABS = ["packs", "types"] as const
type Tab = (typeof TABS)[number]

/** ?find=C9606R opens the list of types with that model searched for; the
 * other keys are the list's own filters. */
interface BrowseSearch {
  tab?: Tab
  find?: string
  vendor?: string
  kind?: string
}

export const Route = createFileRoute("/device-library_/browse")({
  validateSearch: (s: Record<string, unknown>): BrowseSearch => {
    const out: BrowseSearch = {}
    // The router reads ?find=9300 as a number.
    for (const k of ["find", "vendor", "kind"] as const)
      if ((typeof s[k] === "string" && s[k]) || typeof s[k] === "number")
        out[k] = String(s[k])
    if (TABS.includes(s.tab as Tab)) out.tab = s.tab as Tab
    return out
  },
  component: () => (
    <div className="min-h-0 flex-1 overflow-auto p-4 lg:p-6">
      <BrowseLibraryPage />
    </div>
  ),
})

const LIBRARY_KEY = ["model-packs", "library"] as const
const OFFER_KEY = ["model-packs", "library", "offer"] as const
const OFFER_URL = "/api/model-packs/library/offer/"
const NO_PACKS: LibraryPack[] = []

/** DCIM → Device library → Browse library: what the public device library
 * offers, read by this server, by this browser or from a file
 * (docs/dcim/model-packs.md#browse-the-library). */
function BrowseLibraryPage() {
  const qc = useQueryClient()
  const { canDo, isLoading: meLoading } = useMe()
  const canView = canDo("devicetype", "view")
  const { find, vendor, kind } = Route.useSearch()
  const [tab, setTab] = useUrlTab<Tab>(
    find || vendor || kind ? "types" : "packs",
    "tab",
    TABS
  )
  const [dialog, setDialog] = useState(false)
  const [importing, setImporting] = useState(false)
  const [started, setStarted] = useState<ModelPackDetail | null>(null)
  /** An uploaded file is shown at once, online or not. */
  const [useFile, setUseFile] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const q = useQuery({
    queryKey: LIBRARY_KEY,
    queryFn: () => api<ModelPackLibrary>("/api/model-packs/library/"),
    enabled: canView,
    staleTime: 5 * 60_000,
    retry: false,
  })
  const offerQ = useQuery({
    queryKey: OFFER_KEY,
    queryFn: () => api<LibraryOffer>(OFFER_URL),
    enabled: canView,
    staleTime: 5 * 60_000,
  })
  const online = q.data && !q.data.offline ? q.data : null
  const mine = offerQ.data
  const offer = mine?.offer ?? null
  const source: LibrarySource | null =
    // A server that can't get out may take a while to say so: what this
    // browser read before is shown meanwhile.
    offer &&
    (useFile || (!online && (offer.source === "browser" || !q.isLoading)))
      ? offer.source
      : online
        ? "server"
        : null

  // Which of the library's addresses this browser reaches. Asked only when
  // the server can't read the library itself.
  const first = mine?.catalog_url ?? ""
  const second = mine?.backup_url ?? ""
  const canUse = !!mine && (mine.can_add.length > 0 || mine.can_install)
  const address = useQuery({
    queryKey: ["library-address", first, second],
    queryFn: () => reachableLibrary([first, second].filter(Boolean)),
    enabled:
      canUse &&
      !!first &&
      !q.isLoading &&
      (source === null || source === "browser"),
    staleTime: 60_000,
    retry: false,
  })
  const catalogUrl = address.data ?? first

  const setOffer = useCallback(
    (o: LibraryOffer) => {
      qc.setQueryData(OFFER_KEY, o)
      void qc.invalidateQueries({ queryKey: ["library-types"] })
    },
    [qc]
  )
  // The library through this browser: the first time, and to refresh it.
  const refresh = useMutation({
    mutationFn: async () => {
      if (source !== "server")
        return setOffer(await handOverLibrary(catalogUrl))
      const data = await api<ModelPackLibrary>(
        "/api/model-packs/library/?refresh=1"
      )
      qc.setQueryData(LIBRARY_KEY, data)
      void qc.invalidateQueries({ queryKey: ["library-types"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const body = new FormData()
      body.append("file", file)
      try {
        setOffer(await api<LibraryOffer>(OFFER_URL, { method: "POST", body }))
      } catch (e) {
        // One button for both kinds of zip: a 3D model pack goes on to its
        // own check.
        const isPack =
          e instanceof ApiError && !!(e.body as { pack?: boolean } | null)?.pack
        if (!isPack || !mine?.can_install) throw e
        const pack = new FormData()
        pack.append("file", file)
        return api<ModelPackDetail>("/api/model-packs/", {
          method: "POST",
          body: pack,
        })
      }
      return null
    },
    onSuccess: (pack) => {
      setImporting(false)
      if (pack) {
        setStarted(pack)
        setDialog(true)
        return
      }
      setUseFile(true)
      setTab("types")
    },
    onError: (e) => apiErrorToast(e),
  })
  const close = useMutation({
    mutationFn: () => api(OFFER_URL, { method: "DELETE" }),
    onSuccess: () => {
      setUseFile(false)
      void qc.invalidateQueries({ queryKey: OFFER_KEY })
    },
    onError: (e) => apiErrorToast(e),
  })

  const start = useMutation({
    mutationFn: async (pack: LibraryPack) => {
      if (source === "browser") {
        const body = new FormData()
        body.append(
          "file",
          await fetchPackZip(pack as OfferedPack, first, catalogUrl)
        )
        return api<ModelPackDetail>("/api/model-packs/", {
          method: "POST",
          body,
        })
      }
      return api<ModelPackDetail>("/api/model-packs/library/install/", {
        method: "POST",
        body: JSON.stringify({ id: pack.id }),
      })
    },
    onSuccess: (row) => {
      setStarted(row)
      setDialog(true)
    },
    onError: (e) =>
      e instanceof ApiError
        ? apiErrorToast(e)
        : toast.error(e instanceof Error ? e.message : "The download failed."),
  })

  const canInstall =
    (source === "server" ? online?.can_install : mine?.can_install) ?? false
  const packs = (source === "server" ? online?.packs : offer?.packs) ?? NO_PACKS
  const byId = useMemo(() => new Map(packs.map((p) => [p.id, p])), [packs])
  const addable = (mine?.can_add ?? []).join(" ")
  const canAdd = useMemo(
    () => new Set(addable ? addable.split(" ") : []),
    [addable]
  )
  const pendingId = start.isPending ? start.variables.id : null
  const install = start.mutate
  const packColumns = useMemo(
    () =>
      buildLibraryPackColumns({ canInstall, onInstall: install, pendingId }),
    [canInstall, install, pendingId]
  )
  const packFilters = useTableFilters(packColumns, packs)

  if (meLoading) return null
  if (!canView)
    return (
      <p className="text-sm text-muted-foreground">
        You don't have permission to view device types.
      </p>
    )

  const fetchedAt =
    source === "server" ? online?.fetched_at : (offer?.fetched_at ?? undefined)
  const shown = source === "file" ? "types" : tab

  return (
    <div className="space-y-4">
      <Button variant="ghost" size="sm" asChild className="h-6 px-1">
        <Link to="/device-library">
          <ChevronLeft className="h-3 w-3" /> Device library
        </Link>
      </Button>
      <div className="flex flex-wrap items-start gap-3">
        <SettingsHeader title="Browse library">
          Device and module types from the public device library.
        </SettingsHeader>
        <div className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
          {source && (
            <span className="inline-flex items-center gap-1 whitespace-nowrap">
              {source === "server"
                ? "Fetched"
                : source === "browser"
                  ? "Read by your browser"
                  : `From ${offer?.file || "a file"}`}{" "}
              <TimeCell iso={fetchedAt ?? ""} />
            </span>
          )}
          {source === "file" ? (
            <Button
              writes="DELETE /api/model-packs/library/offer/"
              size="sm"
              variant="outline"
              disabled={close.isPending}
              onClick={() => close.mutate()}
            >
              <X className="h-3.5 w-3.5" /> Close file
            </Button>
          ) : (
            source &&
            (source === "browser" || canInstall) && (
              <Button
                writes="POST /api/model-packs/library/offer/"
                size="sm"
                variant="outline"
                disabled={refresh.isPending}
                onClick={() => refresh.mutate()}
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {refresh.isPending ? "Refreshing…" : "Refresh"}
              </Button>
            )
          )}
          {canAdd.size > 0 && (
            <Button
              writes="POST /api/device-types/import-folder/"
              size="sm"
              variant="outline"
              onClick={() => setImporting(true)}
            >
              Link or file…
            </Button>
          )}
        </div>
      </div>

      {!source && (q.isLoading || offerQ.isLoading) ? (
        <Loading />
      ) : !source ? (
        <LibraryOffline
          detail={
            q.isError
              ? apiErrorMessage(q.error)
              : q.data?.offline
                ? q.data.detail
                : ""
          }
          catalogUrl={catalogUrl}
          canUse={canUse}
          checking={address.isLoading}
          reaches={!!address.data}
          reading={refresh.isPending}
          onBrowser={() => refresh.mutate()}
          onUpload={() => fileRef.current?.click()}
          uploading={upload.isPending}
        />
      ) : (
        <>
          {source !== "file" && (
            <SegmentedTabs
              items={[
                {
                  value: "packs",
                  label: "3D model packs",
                  count: packs.length,
                },
                {
                  value: "types",
                  label: "Device types",
                  count: source === "server" ? online?.types : offer?.types,
                },
              ]}
              value={tab}
              onValueChange={setTab}
              label="Library sections"
            />
          )}
          {shown === "packs" ? (
            <FilterPanelScope rail={packFilters.rail} inTable>
              <div className="flex min-w-0 overflow-hidden rounded-lg border border-border">
                {packFilters.rail}
                <div className="flex min-w-0 flex-1 flex-col gap-2 p-3">
                  <DataTable
                    tableId="model-pack-library"
                    data={packFilters.filteredRows}
                    columns={packFilters.columns}
                    flexColumn="description"
                    autoColumns={false}
                    searchable
                    searchPlaceholder="Search packs…"
                  />
                </div>
              </div>
            </FilterPanelScope>
          ) : (
            <LibraryTypes
              source={source}
              stamp={fetchedAt ?? ""}
              catalogUrl={catalogUrl}
              packs={byId}
              canInstall={canInstall}
              canAdd={canAdd}
              onInstall={install}
              pendingId={pendingId}
            />
          )}
        </>
      )}
      <input
        ref={fileRef}
        type="file"
        aria-label="Zip file"
        accept=".zip,application/zip"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0]
          e.target.value = ""
          if (file) upload.mutate(file)
        }}
      />
      <DeviceTypeImportDialog
        open={importing}
        onOpenChange={setImporting}
        onZip={(file) => upload.mutate(file)}
        zipPending={upload.isPending}
      />
      <ModelPackInstallDialog
        open={dialog}
        onOpenChange={(o) => {
          setDialog(o)
          if (!o) {
            setStarted(null)
            void qc.invalidateQueries({ queryKey: LIBRARY_KEY })
            void qc.invalidateQueries({ queryKey: ["library-types"] })
          }
        }}
        startWith={started}
      />
    </div>
  )
}
