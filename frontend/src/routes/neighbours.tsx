import { Link, createFileRoute } from "@tanstack/react-router"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { useId, useMemo, useState } from "react"
import { Eye, EyeOff, Link2, Plus, Waypoints, X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { KnownNeighbor, Neighbor, NeighborPage } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidateNeighbors } from "@/lib/neighbors"
import { useMe } from "@/lib/use-me"
import {
  useUrlEnum,
  useUrlInt,
  useUrlPatch,
  useUrlText,
} from "@/lib/use-url-state"
import { buildNeighborColumns } from "@/components/columns/neighbor-columns"
import { DataTable, selectionColumn } from "@/components/data-table"
import {
  FollowDialog,
  useCanFollow,
} from "@/components/discovery/follow-dialog"
import { EmptyState } from "@/components/empty-state"
import { FilterRail } from "@/components/filter-rail"
import { IconTip } from "@/components/icon-tip"
import { ListPageShell } from "@/components/list-page-shell"
import { PickDeviceDialog } from "@/components/neighbors/pick-device-dialog"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import { CaptionControl } from "@/components/ui/field-control"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

const PAGE = 50
const STATES = ["unknown", "known", "ignored", "gone", "all"] as const
const STATE_LABEL: Record<(typeof STATES)[number], string> = {
  unknown: "Unknown",
  known: "Documented",
  ignored: "Ignored",
  gone: "Gone",
  all: "All",
}
const KINDS = ["any", "switch", "ap", "phone", "other"] as const
const KIND_LABEL: Record<(typeof KINDS)[number], string> = {
  any: "Any kind",
  switch: "Switch or router",
  ap: "Access point",
  phone: "Phone",
  other: "Other",
}

interface NeighboursSearch {
  q?: string
  site?: string
  device?: string
  kind?: string
  state?: string
  page?: number
}

export const Route = createFileRoute("/neighbours")({
  validateSearch: (s: Record<string, unknown>): NeighboursSearch => {
    const out: NeighboursSearch = {}
    for (const k of ["q", "site", "device", "kind", "state"] as const)
      if (typeof s[k] === "string" && s[k]) out[k] = s[k]
    const page = Number(s.page)
    if (Number.isFinite(page) && page > 1) out.page = Math.round(page)
    return out
  },
  component: NeighboursPage,
})

/** What the switches report over LLDP and CDP (#581), the undocumented ones
 * first: add one as a device, say which device it is, or ignore it. */
function NeighboursPage() {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const canAdd = canDo("device", "add")
  const canChange = canDo("device", "change")
  const patch = useUrlPatch()
  const [q] = useUrlText("q", "", { replace: true })
  const [site] = useUrlText("site")
  const [device] = useUrlText("device")
  const [kind] = useUrlEnum("kind", "any", KINDS)
  const [state] = useUrlEnum("state", "unknown", STATES)
  const [page, setPage] = useUrlInt("page", 1, { min: 1 })
  const [selected, setSelected] = useState<Neighbor[]>([])
  const canFollow = useCanFollow()
  const [following, setFollowing] = useState(false)
  const [picking, setPicking] = useState<KnownNeighbor | null>(null)
  const filter = (
    values: Record<string, string | undefined>,
    replace = false
  ) => patch({ ...values, page: undefined }, { replace })

  const filters = new URLSearchParams()
  if (q.trim()) filters.set("q", q.trim())
  if (site) filters.set("site", site)
  if (device) filters.set("device", device)
  if (kind !== "any") filters.set("kind", kind)
  if (state !== "unknown") filters.set("state", state)
  const pageUrl = (n: number, size: number) => {
    const p = new URLSearchParams(filters)
    p.set("page", String(n))
    p.set("page_size", String(size))
    return `/api/monitoring/neighbors/?${p}`
  }
  const query = useQuery({
    queryKey: ["neighbours", filters.toString(), page],
    queryFn: () => api<NeighborPage>(pageUrl(page, PAGE)),
    placeholderData: keepPreviousData,
  })
  const sites = useQuery({
    queryKey: ["sites-picker"],
    queryFn: () => apiAll<{ id: string; name: string }>("/api/sites/?picker=1"),
    staleTime: 5 * 60_000,
  })
  const devices = useQuery({
    queryKey: ["devices-picker", ...(site ? ["site", site] : [])],
    queryFn: () =>
      apiAll<{ id: string; name: string }>(
        `/api/devices/?picker=1${site ? `&site=${site}` : ""}`
      ),
    staleTime: 5 * 60_000,
  })

  const ignore = useMutation({
    mutationFn: (v: { ids: string[]; ignored: boolean }) =>
      api("/api/monitoring/neighbors/ignore/", {
        method: "POST",
        body: JSON.stringify(v),
      }),
    onSuccess: (_r, v) => {
      const n = v.ids.length
      toast.success(
        `${v.ignored ? "Ignored" : "Restored"} ${n} ${n === 1 ? "neighbour" : "neighbours"}`
      )
      setSelected([])
      invalidateNeighbors(qc)
    },
    onError: (e) => apiErrorToast(e),
  })
  const { mutate: setIgnored, isPending: ignoring } = ignore

  const hasActions = canChange && state !== "known" && state !== "gone"
  const columns = useMemo(() => {
    const cols = buildNeighborColumns({
      matched: state !== "unknown",
      actions: !hasActions
        ? undefined
        : (n) => {
            if (n.state === "hidden" || n.gone_at) return null
            const open = n.state !== "known" && !n.ignored
            return (
              <div className="flex items-center justify-end gap-0.5">
                {canAdd && open && n.state === "unknown" && (
                  <Button size="xs" variant="outline" asChild>
                    <Link to="/devices/new" search={{ neighbour: n.id }}>
                      <Plus /> Add
                    </Link>
                  </Button>
                )}
                {open && n.state === "ambiguous" && (
                  <Button
                    writes="POST /api/monitoring/neighbors/{}/match/"
                    size="xs"
                    variant="outline"
                    onClick={() => setPicking(n)}
                  >
                    Choose
                  </Button>
                )}
                {open && n.state === "unknown" && (
                  <IconTip label="Link to a device">
                    <Button
                      writes="POST /api/monitoring/neighbors/{}/match/"
                      variant="ghost"
                      size="icon-sm"
                      className="text-muted-foreground"
                      onClick={() => setPicking(n)}
                    >
                      <Link2 />
                    </Button>
                  </IconTip>
                )}
                {(open || n.ignored) && (
                  <IconTip label={n.ignored ? "Stop ignoring" : "Ignore"}>
                    <Button
                      writes="POST /api/monitoring/neighbors/ignore/"
                      variant="ghost"
                      size="icon-sm"
                      className="text-muted-foreground"
                      disabled={ignoring}
                      onClick={() =>
                        setIgnored({ ids: [n.id], ignored: !n.ignored })
                      }
                    >
                      {n.ignored ? <Eye /> : <EyeOff />}
                    </Button>
                  </IconTip>
                )}
              </div>
            )
          },
    })
    const ticks =
      canChange && (state === "unknown" || state === "ignored")
        ? [selectionColumn<Neighbor>()]
        : []
    return [...ticks, ...cols]
  }, [state, hasActions, canAdd, canChange, ignoring, setIgnored])

  const rows = query.data?.results ?? []
  const filtered = !!(q.trim() || site || device || kind !== "any")

  return (
    <ListPageShell
      title="Neighbours"
      count={query.data?.count}
      rail={
        <FilterRail
          active={
            [state !== "unknown", kind !== "any", !!site, !!device].filter(
              Boolean
            ).length
          }
          onClear={() =>
            filter({
              state: undefined,
              kind: undefined,
              site: undefined,
              device: undefined,
            })
          }
        >
          <RailSelect
            label="State"
            value={state}
            onChange={(v) => filter({ state: v === "unknown" ? undefined : v })}
            options={STATES.map((v) => [v, STATE_LABEL[v]])}
          />
          <RailSelect
            label="Kind"
            value={kind}
            onChange={(v) => filter({ kind: v === "any" ? undefined : v })}
            options={KINDS.map((v) => [v, KIND_LABEL[v]])}
          />
          <RailFilter label="Site">
            <Combobox
              value={site || null}
              onChange={(v) =>
                filter({ site: v ?? undefined, device: undefined })
              }
              options={(sites.data?.results ?? []).map((s) => ({
                value: s.id,
                label: s.name,
              }))}
              noneLabel="All sites"
              placeholder="All sites"
              searchPlaceholder="Search sites…"
              emptyText="No sites."
              className="h-8 text-xs"
            />
          </RailFilter>
          <RailFilter label="Device">
            <Combobox
              value={device || null}
              onChange={(v) => filter({ device: v ?? undefined })}
              options={(devices.data?.results ?? []).map((d) => ({
                value: d.id,
                label: d.name,
              }))}
              noneLabel="All devices"
              placeholder="All devices"
              searchPlaceholder="Search devices…"
              emptyText="No devices."
              className="h-8 text-xs"
            />
          </RailFilter>
        </FilterRail>
      }
      actions={
        canFollow && (
          <Button
            writes="POST /api/discovery/follow/"
            size="sm"
            variant="outline"
            onClick={() => setFollowing(true)}
          >
            <Waypoints /> Follow neighbours
          </Button>
        )
      }
      search={{
        value: q,
        onChange: (v) => filter({ q: v || undefined }, true),
        placeholder: "Name, address, MAC, device, port…",
      }}
      query={query}
    >
      {rows.length === 0 ? (
        <EmptyState
          title={
            filtered
              ? "No neighbours match."
              : state === "unknown"
                ? "No unknown neighbours."
                : "No neighbours."
          }
        />
      ) : (
        <DataTable
          data={rows}
          columns={columns}
          flexColumn="neighbour"
          selectedRows={selected}
          onSelectedRowsChange={setSelected}
          serverPagination={{
            page,
            pageCount: query.data?.num_pages ?? 1,
            totalRows: query.data?.count ?? rows.length,
            onPageChange: setPage,
          }}
          exportAll={async () => {
            const all: Neighbor[] = []
            for (let n = 1; ; n++) {
              const r = await api<NeighborPage>(pageUrl(n, 500))
              all.push(...r.results)
              if (n >= r.num_pages) return all
            }
          }}
          exportName="neighbours"
          exportTitle="Neighbours"
        />
      )}
      {selected.length > 0 && (
        <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center">
          <div className="pointer-events-auto flex items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
            <span className="pl-2 text-xs font-medium">
              {selected.length} selected
            </span>
            <span className="h-4 w-px bg-border" />
            <Button
              writes="POST /api/monitoring/neighbors/ignore/"
              size="sm"
              variant="ghost"
              className="h-7 px-2"
              disabled={ignoring}
              onClick={() =>
                setIgnored({
                  ids: selected.map((n) => n.id),
                  ignored: state !== "ignored",
                })
              }
            >
              {state === "ignored" ? (
                <>
                  <Eye className="size-3.5" /> Stop ignoring
                </>
              ) : (
                <>
                  <EyeOff className="size-3.5" /> Ignore
                </>
              )}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-7 w-7 p-0"
              onClick={() => setSelected([])}
              aria-label="Clear selection"
            >
              <X className="h-3 w-3" />
            </Button>
          </div>
        </div>
      )}
      {following && <FollowDialog onClose={() => setFollowing(false)} />}
      {picking && (
        <PickDeviceDialog
          key={picking.id}
          neighbor={picking}
          onClose={() => setPicking(null)}
        />
      )}
    </ListPageShell>
  )
}

function RailFilter({
  label,
  children,
}: {
  label: string
  children: React.ReactNode
}) {
  const labelId = useId()
  return (
    <div>
      <h3
        id={labelId}
        className="mb-1.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase"
      >
        {label}
      </h3>
      <CaptionControl labelId={labelId}>{children}</CaptionControl>
    </div>
  )
}

function RailSelect({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: readonly (readonly [string, string])[]
}) {
  return (
    <RailFilter label={label}>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger className="h-8 w-full text-xs">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map(([v, text]) => (
            <SelectItem key={v} value={v}>
              {text}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </RailFilter>
  )
}
