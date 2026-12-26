import { createFileRoute, Link } from "@tanstack/react-router"
import { TableActions } from "@/components/table-actions"
import { useQuery } from "@tanstack/react-query"
import { type ColumnDef } from "@tanstack/react-table"
import { useCallback, useMemo, useState } from "react"

import { type VRF } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { DataTable } from "@/components/data-table"
import { ListPageShell } from "@/components/list-page-shell"
import { buildVrfColumns } from "@/components/columns/vrf-columns"
import {
  FilterRail,
  facetSets,
  FacetGroup,
  tagObjectsLink,
  type FacetOption,
} from "@/components/filter-rail"
import { VrfDeleteDialog } from "@/components/vrf-delete-dialog"
import { useMe } from "@/lib/use-me"
import { useUrlSearch, toggled, useKnown, useUrlSet } from "@/lib/url-filters"

export const Route = createFileRoute("/vrfs/")({ component: VrfsPage })

function VrfsPage() {
  const { canDo, humanIds } = useMe()
  const canAdd = canDo("vrf", "add")
  const canEdit = canDo("vrf", "change")
  const canDelete = canDo("vrf", "delete")
  const [q, setQ] = useUrlSearch()
  const [rtFilterRaw, setRtFilter] = useUrlSet("rt")
  const [tagFilterRaw, setTagFilter] = useUrlSet("tag")
  const [usageFilterRaw, setUsageFilter] = useUrlSet("usage")
  const [deleting, setDeleting] = useState<VRF | null>(null)

  const query = useQuery({
    queryKey: ["vrfs", q],
    queryFn: () =>
      apiAll<VRF>(
        `/api/vrfs/?${new URLSearchParams({ search: q }).toString()}`
      ),
  })

  const allRows = query.data?.results ?? []

  const facets = useMemo(() => {
    const rts: Record<string, { name: string; count: number }> = {}
    const tags: Record<
      string,
      {
        id: number
        name: string
        color?: string
        textColor?: string
        count: number
      }
    > = {}
    const usage: Record<string, number> = {}
    for (const v of allRows) {
      for (const rt of [...v.import_targets, ...v.export_targets]) {
        if (!rts[rt.id]) rts[rt.id] = { name: rt.name, count: 0 }
        rts[rt.id].count++
      }
      for (const t of v.tags) {
        if (!tags[t.slug])
          tags[t.slug] = {
            id: t.id,
            name: t.name,
            color: t.color,
            textColor: t.text_color,
            count: 0,
          }
        tags[t.slug].count++
      }
      const u = v.prefix_count > 0 ? "in-use" : "empty"
      usage[u] = (usage[u] ?? 0) + 1
    }
    return {
      rts: Object.entries(rts)
        .sort(([, a], [, b]) => b.count - a.count)
        .map<FacetOption>(([id, v]) => ({
          value: id,
          label: v.name,
          count: v.count,
        })),
      tags: Object.entries(tags)
        .sort(([, a], [, b]) => b.count - a.count)
        .map<FacetOption>(([slug, v]) => ({
          value: slug,
          label: v.name,
          count: v.count,
          color: v.color,
          textColor: v.textColor,
          link: tagObjectsLink(v.id),
        })),
      usage: (["in-use", "empty"] as const)
        .filter((k) => usage[k])
        .map<FacetOption>((k) => ({
          value: k,
          label: k === "in-use" ? "Has prefixes" : "Empty",
          count: usage[k],
        })),
    }
  }, [allRows])
  // A value no row carries (a stale link) is ignored.
  const usageFilter = useKnown(usageFilterRaw, facets.usage)
  const rtFilter = useKnown(rtFilterRaw, facets.rts)
  const tagFilter = useKnown(tagFilterRaw, facets.tags)
  const rows = useMemo(() => {
    return allRows.filter((v) => {
      if (rtFilter.size > 0) {
        const rtIds = new Set(
          [...v.import_targets, ...v.export_targets].map((t) => t.id)
        )
        if (![...rtFilter].some((id) => rtIds.has(id))) return false
      }
      if (tagFilter.size > 0 && !v.tags.some((t) => tagFilter.has(t.slug)))
        return false
      if (usageFilter.size > 0) {
        const key = v.prefix_count > 0 ? "in-use" : "empty"
        if (!usageFilter.has(key)) return false
      }
      return true
    })
  }, [allRows, rtFilter, tagFilter, usageFilter])

  const handleDelete = useCallback((v: VRF) => setDeleting(v), [])

  const columns = useMemo<ColumnDef<VRF>[]>(
    () =>
      buildVrfColumns<VRF>({
        selection: true,
        humanIds,
        violations: true,
        tagFilter: {
          activeSlugs: tagFilter,
          onToggle: (v) => setTagFilter((s) => toggled(s, v)),
        },
        actions: {
          editTo: "/vrfs/$id/edit",
          editParams: (v) => ({ id: v.id }),
          canEdit: () => canEdit,
          onDelete: handleDelete,
          canDelete: () => canDelete,
        },
      }),
    [handleDelete, canEdit, canDelete, humanIds, tagFilter, setTagFilter]
  )

  return (
    <ListPageShell
      title="VRFs"
      count={query.data ? rows.length : undefined}
      rail={
        <FilterRail
          {...facetSets(
            [usageFilter, setUsageFilter],
            [rtFilter, setRtFilter],
            [tagFilter, setTagFilter]
          )}
        >
          <FacetGroup
            label="Usage"
            options={facets.usage}
            selected={usageFilter}
            onToggle={(v) => setUsageFilter((s) => toggled(s, v))}
          />
          <FacetGroup
            label="Route targets"
            options={facets.rts}
            selected={rtFilter}
            onToggle={(v) => setRtFilter((s) => toggled(s, v))}
          />
          <FacetGroup
            label="Tags"
            options={facets.tags}
            selected={tagFilter}
            onToggle={(v) => setTagFilter((s) => toggled(s, v))}
          />
        </FilterRail>
      }
      search={{
        value: q,
        onChange: setQ,
        placeholder: "Filter by name, RD, description…",
      }}
      add={
        canAdd && (
          <Button size="sm" asChild>
            <Link to="/vrfs/new">Add VRF</Link>
          </Button>
        )
      }
      actions={
        <>
          <TableActions ioType="vrf" />
        </>
      }
      query={query}
    >
      <DataTable
        data={rows}
        columns={columns}
        flexColumn="description"
        tableId="vrfs"
      />
      <VrfDeleteDialog
        vrf={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      />
    </ListPageShell>
  )
}
