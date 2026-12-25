import { useEffect, useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import {
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Pencil,
  RefreshCw,
  Unlink,
} from "lucide-react"
import { toast } from "sonner"

import { toSetting } from "@/lib/settings-catalog"
import { api } from "@/lib/api"
import type {
  Application,
  ApplicationEol,
  ApplicationEolDetail,
  ApplicationEolDetailCycle,
  EolInfo,
  EolProductRow,
  EolRelease,
  EolSuggestion,
  Platform,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import {
  CUSTOM_SOURCE,
  eolProductOptions,
  productKey,
  splitProductKey,
} from "@/lib/eol-products"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormCombobox, FormFooter } from "@/components/forms"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { EolBadge, useEolSettings } from "@/components/cells/eol-cell"
import { LifetimeBar } from "@/components/cells/lifecycle-cell"
import { DataTable } from "@/components/data-table"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

/** The source a mapping without one names - the first built-in source. */
const DEFAULT_SOURCE = "endoflife_date"

/** The clear suggestion for an unmapped platform or application, read
 * only for one who may map it. The server decides what is clear. */
function useClearSuggestion(
  kind: "platform" | "application",
  id: string,
  enabled: boolean
): EolSuggestion | undefined {
  const q = useQuery({
    queryKey: ["eol-products", "clear", kind, id],
    queryFn: () =>
      api<{ suggestions: EolSuggestion[] }>(
        `/api/eol/products/?limit=1&${kind}=${id}`
      ),
    enabled,
    staleTime: 5 * 60_000,
  })
  return enabled ? q.data?.suggestions.find((s) => s.clear) : undefined
}

/** "Suggested: nginx  Use" under the empty Product. */
function suggestedRow(
  s: EolSuggestion,
  use: {
    writes: string
    isPending: boolean
    mutate: (s: EolSuggestion) => void
  }
): KvRow {
  return {
    label: "Suggested",
    value: (
      <span className="inline-flex items-center gap-2 whitespace-nowrap">
        {[s.label || s.name, s.cycle].filter(Boolean).join(" ")}
        <Button
          writes={use.writes}
          size="xs"
          variant="outline"
          disabled={use.isPending}
          onClick={() => use.mutate(s)}
        >
          {use.isPending ? "Saving…" : "Use"}
        </Button>
      </span>
    ),
  }
}

// "End of life" overview card on the platform page (#8): the endoflife.date
// (or the tenant's own) product + cycle the platform is mapped to and the
// cycle's facts. Only rendered while a deployment admin has the feature on
// (platform.eol != null).

export function EolCard({
  platform,
  canEdit,
}: {
  platform: Platform
  canEdit: boolean
}) {
  const { formatDate } = useDateFormat()
  const [open, setOpen] = useState(false)
  const qc = useQueryClient()
  const info = platform.eol
  const unmap = useMutation({
    mutationFn: () =>
      api(`/api/eol/platforms/${platform.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["platform", platform.id] })
      toast.success("Mapping removed")
    },
    onError: (err) => apiErrorToast(err),
  })
  const suggested = useClearSuggestion(
    "platform",
    platform.id,
    canEdit && !!info && !info.product
  )
  const use = useMutation({
    mutationFn: (s: EolSuggestion) =>
      api(`/api/eol/platforms/${platform.id}/`, {
        method: "PUT",
        body: JSON.stringify({
          source: s.source,
          product: s.name,
          cycle: s.cycle,
        }),
      }),
    onSuccess: () => {
      toast.success(`Mapped ${platform.name}`)
      return qc.invalidateQueries({ queryKey: ["platform", platform.id] })
    },
    onError: (err) => apiErrorToast(err),
  })
  if (!info) return null
  const fmt = (d: string | null | undefined) =>
    d ? <span className="num">{formatDate(d)}</span> : dash
  const mapped = !!info.product
  const rows: KvRow[] = [
    { label: "Status", value: <EolBadge info={info} /> },
    ...(mapped
      ? [
          {
            label: "Product",
            value: (
              <span className="inline-flex items-center gap-1.5">
                <span className="font-mono text-xs">
                  {info.product} {info.cycle}
                </span>
                {info.source === CUSTOM_SOURCE && (
                  <Badge variant="secondary">Custom</Badge>
                )}
                {info.lts && <Badge variant="secondary">LTS</Badge>}
                {info.missing && (
                  <Badge variant="warning">Not in catalog</Badge>
                )}
              </span>
            ),
          },
          { label: "Released", value: fmt(info.release_date) },
          { label: "Active support until", value: fmt(info.support_until) },
          { label: "End of life", value: fmt(info.eol_date) },
          {
            label: "Latest version",
            value: info.latest_version ? (
              <span className="font-mono text-xs">{info.latest_version}</span>
            ) : (
              dash
            ),
          },
        ]
      : [
          {
            label: "Product",
            value: <span className="text-muted-foreground">Not mapped</span>,
          },
          ...(suggested
            ? [
                suggestedRow(suggested, {
                  writes: "PUT /api/eol/platforms/{}/",
                  ...use,
                }),
              ]
            : []),
        ]),
  ]
  return (
    <div className="space-y-2">
      <KvCard title="End of life" rows={rows} />
      {canEdit && (
        <div className="flex gap-2">
          <Button
            writes="PUT /api/eol/platforms/{}/"
            variant="outline"
            size="sm"
            onClick={() => setOpen(true)}
          >
            <Pencil className="h-3.5 w-3.5" /> {mapped ? "Change" : "Map"}
          </Button>
          {mapped && (
            <Button
              writes="DELETE /api/eol/platforms/{}/"
              variant="ghost"
              size="sm"
              disabled={unmap.isPending}
              onClick={() => unmap.mutate()}
            >
              <Unlink className="h-3.5 w-3.5" />
              {unmap.isPending ? "Removing…" : "Remove"}
            </Button>
          )}
        </div>
      )}
      {open && (
        <EolMappingDialog
          platform={platform}
          info={info}
          onOpenChange={setOpen}
        />
      )}
    </div>
  )
}

function EolMappingDialog({
  platform,
  info,
  onOpenChange,
}: {
  platform: Platform
  info: EolInfo
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const { formatDate } = useDateFormat()
  const { catalog, suggestions, clear, productOptions } = useProductOptions(
    "platform",
    platform.id
  )
  // Until something is picked: what is mapped, else the clear suggestion.
  const [chosen, setChosen] = useState<{
    product: string | null
    cycle: string | null
  }>()
  const start = info.product
    ? {
        product: productKey(info.source ?? DEFAULT_SOURCE, info.product),
        cycle: info.cycle ?? null,
      }
    : clear
      ? { product: productKey(clear.source, clear.name), cycle: clear.cycle }
      : { product: null, cycle: null }
  const { product, cycle } = chosen ?? start
  const picked = product ? splitProductKey(product) : null
  const releases = useQuery({
    queryKey: ["eol-product", product],
    queryFn: () =>
      api<EolProductRow & { releases: EolRelease[] }>(
        `/api/eol/products/${encodeURIComponent(picked!.source)}/${encodeURIComponent(picked!.product)}/`
      ),
    enabled: !!picked,
    staleTime: 5 * 60_000,
  })

  const cycleOptions = (releases.data?.releases ?? []).map((r) => ({
    value: r.name,
    label: r.label || r.name,
    hint: r.eol_date
      ? `EoL ${formatDate(r.eol_date)}`
      : r.eol
        ? "End of life"
        : undefined,
  }))

  const save = useMutation({
    mutationFn: () =>
      api<EolInfo>(`/api/eol/platforms/${platform.id}/`, {
        method: "PUT",
        body: JSON.stringify({ ...picked, cycle }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["platform", platform.id] })
      toast.success(`Mapped ${platform.name}`)
      onOpenChange(false)
    },
    onError: (err) => apiErrorToast(err),
  })

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>End-of-life mapping</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (product && cycle) save.mutate()
          }}
          className="grid gap-4"
        >
          <FormCombobox
            label="Product"
            required
            value={product}
            onChange={(v) => {
              const s = suggestions.find(
                (x) => productKey(x.source, x.name) === v
              )
              setChosen({ product: v, cycle: s?.cycle || null })
            }}
            options={productOptions}
            placeholder={catalog.isLoading ? "Loading…" : "Pick a product"}
            searchPlaceholder="Search products…"
            emptyText="No products - refresh or import the catalog."
          />
          <FormCombobox
            label="Cycle"
            required
            value={cycle}
            onChange={(v) => setChosen({ product, cycle: v })}
            options={cycleOptions}
            disabled={!product}
            placeholder={releases.isLoading ? "Loading…" : "Pick a cycle"}
            searchPlaceholder="Search cycles…"
            emptyText="No cycles."
          />
          <FormFooter
            writes="PUT /api/eol/platforms/{}/"
            onCancel={() => onOpenChange(false)}
            submitting={save.isPending}
            submitLabel="Save mapping"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The cached catalog and the tenant's own products as combobox options,
 * the subject's suggestions first under their own heading; `clear` is the one
 * to start with. Nothing maps until the form is saved. */
function useProductOptions(kind: "platform" | "application", id: string) {
  const catalog = useQuery({
    queryKey: ["eol-products", kind, id],
    queryFn: () =>
      api<{ results: EolProductRow[]; suggestions: EolSuggestion[] }>(
        `/api/eol/products/?limit=2000&${kind}=${id}`
      ),
    staleTime: 5 * 60_000,
  })
  const suggestions = useMemo(
    () => catalog.data?.suggestions ?? [],
    [catalog.data]
  )
  const productOptions = useMemo(
    () => eolProductOptions(catalog.data?.results ?? [], suggestions),
    [catalog.data, suggestions]
  )
  return {
    catalog,
    suggestions,
    clear: suggestions.find((s) => s.clear),
    productOptions,
  }
}

// ─── applications (#436) ─────────────────────────────────────────────────

type CycleRow = ApplicationEolDetailCycle & {
  id: string
  /** The installs no cycle took. */
  unmapped?: boolean
  /** A catalog cycle nothing runs. */
  idle?: boolean
}

/** "End of life" card on the application page: the product the application
 * is mapped to, linked to the source's page, and a table of its cycles -
 * each with its dates, time left and the installs on it, linked to the
 * Installed on tab filtered to that cycle. Each install's version picks its
 * cycle, so the dialog asks for the product only. Rendered while the
 * feature is on (`application.eol`); `#eol` scrolls to it. */
export function ApplicationEolCard({
  application,
  canEdit,
}: {
  application: Application
  canEdit: boolean
}) {
  const [open, setOpen] = useState(false)
  const [allCycles, setAllCycles] = useState(false)
  const qc = useQueryClient()
  const { canManageDeployment } = useMe()
  const settings = useEolSettings()
  const info = application.eol
  const detail = useQuery({
    queryKey: ["application", application.id, "eol"],
    queryFn: () =>
      api<ApplicationEolDetail>(`/api/applications/${application.id}/eol/`),
    enabled: !!info,
  })
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["application", application.id] })
    qc.invalidateQueries({ queryKey: ["installed-software"] })
    qc.invalidateQueries({ queryKey: ["lifecycle"] })
  }
  const unmap = useMutation({
    mutationFn: () =>
      api(`/api/applications/${application.id}/eol/`, { method: "DELETE" }),
    onSuccess: () => {
      invalidate()
      toast.success("Mapping removed")
    },
    onError: (err) => apiErrorToast(err),
  })
  const suggested = useClearSuggestion(
    "application",
    application.id,
    canEdit && !!info && !info.product
  )
  const use = useMutation({
    mutationFn: (s: EolSuggestion) =>
      api(`/api/applications/${application.id}/eol/`, {
        method: "PUT",
        body: JSON.stringify({ source: s.source, product: s.name }),
      }),
    onSuccess: () => {
      invalidate()
      toast.success(`Mapped ${application.name}`)
    },
    onError: (err) => apiErrorToast(err),
  })
  const refresh = useMutation({
    mutationFn: () => api("/api/eol/refresh/", { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["eol-settings"] })
      toast.success("Refresh queued")
    },
    onError: (err) => apiErrorToast(err),
  })
  const loaded = !!detail.data
  useEffect(() => {
    if (loaded && window.location.hash === "#eol")
      document.getElementById("eol")?.scrollIntoView({ block: "start" })
  }, [loaded])

  const columns = useMemo(
    () => eolCycleColumns(application.id, settings.data?.warning_days ?? null),
    [application.id, settings.data?.warning_days]
  )
  if (!info) return null
  const d = detail.data
  const mapped = !!(d?.product ?? info.product)

  const rows: KvRow[] = []
  if (d && mapped) {
    rows.push({
      label: "Source",
      value: d.custom ? (
        <Badge variant="secondary">Custom</Badge>
      ) : canManageDeployment ? (
        <Link {...toSetting("lifecycle.eol")} className="link">
          {d.source_label ?? d.source}
        </Link>
      ) : (
        (d.source_label ?? d.source)
      ),
    })
  }
  rows.push({
    label: "Product",
    value: !mapped ? (
      <span className="text-muted-foreground">Not mapped</span>
    ) : (
      <ProductLink detail={d} product={(d?.product ?? info.product)!} />
    ),
  })
  if (suggested && !mapped)
    rows.push(
      suggestedRow(suggested, {
        writes: "PUT /api/applications/{}/eol/",
        ...use,
      })
    )
  const onCycles = (d?.cycles ?? []).reduce((n, c) => n + c.install_count, 0)
  const note = !d
    ? null
    : d.in_catalog === false
      ? "Not in the cached catalog."
      : mapped && onCycles === 0 && d.unmapped_installs > 0
        ? "No install's version matches a cycle of this product."
        : null

  const tableRows: CycleRow[] = d
    ? [
        ...d.cycles.map((c) => ({ ...c, id: `c:${c.cycle}` })),
        ...(d.unmapped_installs > 0
          ? [
              {
                id: "unmapped",
                unmapped: true,
                cycle: "",
                status: "unknown" as const,
                install_count: d.unmapped_installs,
              },
            ]
          : []),
        ...(allCycles
          ? d.other_cycles.map((c) => ({
              ...c,
              id: `o:${c.cycle}`,
              idle: true,
            }))
          : []),
      ]
    : []

  return (
    <section id="eol" className="scroll-mt-4 space-y-2">
      <KvCard title="End of life" rows={rows} />
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
      {detail.isLoading && <Loading />}
      {detail.isError && <QueryError error={detail.error} />}
      {d && mapped && tableRows.length > 0 && (
        <DataTable
          data={tableRows}
          columns={columns}
          tableId="application-eol-cycles"
          flexColumn="cycle"
          embedded
          rowClassName={(r) => (r.idle ? "text-muted-foreground" : undefined)}
        />
      )}
      <div className="flex flex-wrap gap-2">
        {canEdit && (
          <Button
            writes="PUT /api/eol/platforms/{}/"
            variant="outline"
            size="sm"
            onClick={() => setOpen(true)}
          >
            <Pencil className="h-3.5 w-3.5" />
            {mapped ? "Change product" : "Map"}
          </Button>
        )}
        {canEdit && mapped && (
          <Button
            writes="DELETE /api/applications/{}/eol/"
            variant="ghost"
            size="sm"
            disabled={unmap.isPending}
            onClick={() => unmap.mutate()}
          >
            <Unlink className="h-3.5 w-3.5" />
            {unmap.isPending ? "Removing…" : "Remove"}
          </Button>
        )}
        {canManageDeployment && mapped && !d?.custom && (
          <Button
            writes="POST /api/eol/refresh/"
            variant="ghost"
            size="sm"
            disabled={refresh.isPending}
            onClick={() => refresh.mutate()}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            {refresh.isPending ? "Refreshing…" : "Refresh now"}
          </Button>
        )}
        {d && d.other_cycles.length > 0 && (
          <Button
            variant="ghost"
            size="sm"
            aria-expanded={allCycles}
            onClick={() => setAllCycles((v) => !v)}
          >
            {allCycles ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
            {allCycles ? "Fewer cycles" : "All cycles"}
            {!allCycles && (
              <Badge variant="secondary" className="num">
                {d.other_cycles.length}
              </Badge>
            )}
          </Button>
        )}
      </div>
      {open && (
        <ApplicationEolDialog
          application={application}
          onOpenChange={setOpen}
          onSaved={invalidate}
        />
      )}
    </section>
  )
}

function ProductLink({
  detail,
  product,
}: {
  detail: ApplicationEolDetail | undefined
  product: string
}) {
  const label = detail?.product_label
  const name = (
    <>
      {label ?? <span className="font-mono text-xs">{product}</span>}
      {label && label !== product && (
        <span className="ml-1.5 font-mono text-xs text-muted-foreground">
          {product}
        </span>
      )}
    </>
  )
  if (detail?.custom && detail.product_id)
    return (
      <Link
        to="/eol-products/$id"
        params={{ id: detail.product_id }}
        className="link"
      >
        {name}
      </Link>
    )
  if (!detail?.product_url) return name
  return (
    <a
      href={detail.product_url}
      target="_blank"
      rel="noreferrer"
      className="link inline-flex items-center gap-1"
    >
      {name}
      <ExternalLink className="h-3 w-3 text-muted-foreground" />
    </a>
  )
}

function InstallsLink({ appId, row }: { appId: string; row: CycleRow }) {
  if (row.install_count === 0)
    return <span className="num text-muted-foreground">0</span>
  return (
    <Link
      to="/applications/$id"
      params={{ id: appId }}
      search={{ tab: "installs", cycle: row.unmapped ? "none" : row.cycle }}
      className="link num"
    >
      {row.install_count}
    </Link>
  )
}

function DateCell({ value }: { value: string | null | undefined }) {
  const { formatDate } = useDateFormat()
  if (!value) return dash
  return <span className="num whitespace-nowrap">{formatDate(value)}</span>
}

function eolCycleColumns(
  appId: string,
  warningDays: number | null
): ColumnDef<CycleRow, unknown>[] {
  const none = (r: CycleRow) => r.unmapped
  return [
    {
      id: "cycle",
      accessorKey: "cycle",
      header: "Cycle",
      enableSorting: false,
      cell: ({ row }) =>
        none(row.original) ? (
          <span className="text-muted-foreground">Unmapped</span>
        ) : (
          <span className="inline-flex items-center gap-1.5">
            <span className="font-mono text-xs">{row.original.cycle}</span>
            {row.original.missing && (
              <Badge variant="warning">Not in catalog</Badge>
            )}
          </span>
        ),
    },
    {
      id: "status",
      header: "Status",
      enableSorting: false,
      cell: ({ row }) =>
        none(row.original) ? dash : <EolBadge info={row.original} />,
    },
    {
      id: "release_date",
      header: "Released",
      enableSorting: false,
      cell: ({ row }) => <DateCell value={row.original.release_date} />,
    },
    {
      id: "eol_date",
      header: "End of life",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.eol_date ? (
          <span className="inline-flex items-center gap-2">
            <DateCell value={row.original.eol_date} />
            <LifetimeBar
              start={row.original.release_date}
              end={row.original.eol_date}
              warningDays={warningDays}
            />
          </span>
        ) : (
          dash
        ),
    },
    {
      id: "latest_version",
      header: "Latest",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.latest_version ? (
          <span className="font-mono text-xs">
            {row.original.latest_version}
          </span>
        ) : (
          dash
        ),
    },
    {
      id: "lts",
      header: "LTS",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.lts ? <Badge variant="secondary">LTS</Badge> : dash,
    },
    {
      id: "installs",
      header: "Installs",
      enableSorting: false,
      cell: ({ row }) => <InstallsLink appId={appId} row={row.original} />,
    },
  ]
}

function ApplicationEolDialog({
  application,
  onOpenChange,
  onSaved,
}: {
  application: Application
  onOpenChange: (open: boolean) => void
  onSaved: () => void
}) {
  const current = application.eol
  const { catalog, clear, productOptions } = useProductOptions(
    "application",
    application.id
  )
  // Until something is picked: what is mapped, else the clear suggestion.
  const [chosen, setChosen] = useState<string | null>()
  const start = current?.product
    ? productKey(current.source ?? DEFAULT_SOURCE, current.product)
    : clear
      ? productKey(clear.source, clear.name)
      : null
  const product = chosen === undefined ? start : chosen
  const save = useMutation({
    mutationFn: () =>
      api<ApplicationEol>(`/api/applications/${application.id}/eol/`, {
        method: "PUT",
        body: JSON.stringify(splitProductKey(product!)),
      }),
    onSuccess: () => {
      onSaved()
      toast.success(`Mapped ${application.name}`)
      onOpenChange(false)
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>End-of-life mapping</DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (product) save.mutate()
          }}
          className="grid gap-4"
        >
          <FormCombobox
            label="Product"
            required
            value={product}
            onChange={setChosen}
            options={productOptions}
            placeholder={catalog.isLoading ? "Loading…" : "Pick a product"}
            searchPlaceholder="Search products…"
            emptyText="No products - refresh or import the catalog."
          />
          <FormFooter
            writes="PUT /api/applications/{}/eol/"
            onCancel={() => onOpenChange(false)}
            submitting={save.isPending}
            submitLabel="Save mapping"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
