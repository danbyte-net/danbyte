import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"

import { api } from "@/lib/api"
import type { CableType } from "@/lib/api"
import { lengthText } from "@/lib/cable-types"
import { plainDescription } from "@/lib/description-links"
import { useUrlTab } from "@/lib/use-url-tab"
import { useMe } from "@/lib/use-me"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { CableTypeDeleteDialog } from "@/components/cable-type-delete-dialog"
import { TagList } from "@/components/cells/tag-list"
import { ColorSwatch } from "@/components/color-swatch"
import { CustomFieldValues } from "@/components/custom-field-display"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmbeddedCableTable } from "@/components/embedded-tables"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { AssignToSiteButton, useCatalogScope } from "@/components/local-catalog"
import {
  LocalityBadge,
  PromoteToGlobalButton,
} from "@/components/locality-badge"
import { QueryError } from "@/components/query-error"
import { SimpleTable } from "@/components/ui/simple-table"

export const Route = createFileRoute("/cable-types/$id")({
  component: CableTypeDetail,
})

const PROFILE = { round: "Round", zipcord: "Zip cord", ribbon: "Ribbon" }
const OMIT = ["type" as const]

const mm = (v: number | null) =>
  v != null ? <span className="num">{v} mm</span> : dash

function CableTypeDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["cable-type", id],
    queryFn: () => api<CableType>(`/api/cable-types/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body cableType={q.data} />
}

function Body({ cableType: t }: { cableType: CableType }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "cables" | "journal" | "history"
  >("overview")
  const { humanIds } = useMe()
  const nav = useNavigate()
  const [deleting, setDeleting] = useState<CableType | null>(null)
  const { canChange, canRemove, canPromote, canAssign } = useCatalogScope(
    t,
    "cabletype"
  )
  const stale = [["cable-types"], ["cable-type", t.id]]

  const rows: KvRow[] = [
    ...(humanIds && t.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{t.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Manufacturer",
      value: t.manufacturer ? (
        <Link
          to="/manufacturers/$id"
          params={{ id: t.manufacturer.id }}
          className="link"
        >
          {t.manufacturer.name}
        </Link>
      ) : (
        dash
      ),
    },
    { label: "Medium", value: t.medium_display },
    { label: "Outer diameter", value: mm(t.outer_diameter_mm) },
    { label: "Minimum bend radius", value: mm(t.min_bend_mm) },
    ...(t.fiber_count != null
      ? [
          {
            label: "Fibres",
            value: <span className="num">{t.fiber_count}</span>,
          },
        ]
      : []),
    ...(t.profile
      ? [
          {
            label: "Profile",
            value: PROFILE[t.profile] + (t.count ? `, ${t.count} jackets` : ""),
          },
        ]
      : []),
    ...(t.pitch_mm != null ? [{ label: "Pitch", value: mm(t.pitch_mm) }] : []),
  ]

  return (
    <DetailShell
      backTo="/cable-types"
      backLabel="Cable types"
      title={t.name}
      presence={{ type: "cabletype", id: t.id }}
      edit={
        canChange && (
          <EditButton to="/cable-types/$id/edit" params={{ id: t.id }} />
        )
      }
      remove={canRemove && <DeleteButton onClick={() => setDeleting(t)} />}
      hero={
        <DetailHero
          title={t.name}
          badges={
            <>
              <LocalityBadge owningSite={t.owning_site} />
              {canPromote && (
                <PromoteToGlobalButton
                  url={`/api/cable-types/${t.id}/promote/`}
                  name={t.name}
                  invalidate={stale}
                />
              )}
              {canAssign && (
                <AssignToSiteButton
                  endpoint="/api/cable-types/"
                  entry={t}
                  invalidate={stale}
                />
              )}
            </>
          }
          tags={t.tags.length > 0 && <TagList tags={t.tags} />}
          description={plainDescription(t.description)}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "cables", label: "Cables", count: t.cable_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="grid items-start gap-6 lg:grid-cols-2">
          <KvCard title="Cable type" rows={rows} />
          <section>
            <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
              Sold in
            </h2>
            <SimpleTable
              data={t.parts}
              getRowKey={(p) => p.id}
              empty="No part numbers, lengths or colors."
              columns={[
                {
                  id: "part_number",
                  header: "Part number",
                  flex: true,
                  cell: (p) =>
                    p.part_number ? (
                      <span className="font-mono text-xs">{p.part_number}</span>
                    ) : (
                      dash
                    ),
                },
                {
                  id: "length",
                  header: "Length",
                  cell: (p) =>
                    p.length ? (
                      <span className="num text-xs">
                        {lengthText(p.length, p.length_unit)}
                      </span>
                    ) : (
                      <span className="text-xs text-muted-foreground">
                        Cut to length
                      </span>
                    ),
                },
                {
                  id: "color",
                  header: "Color",
                  cell: (p) =>
                    p.color ? (
                      <span className="inline-flex items-center gap-1.5 text-xs capitalize">
                        <ColorSwatch color={p.color} />
                        {p.color_name || p.color}
                      </span>
                    ) : (
                      dash
                    ),
                },
              ]}
            />
          </section>
          <CustomFieldValues
            model="cabletype"
            values={t.custom_fields}
            layout="cards"
          />
        </div>
      </DetailTab>
      <DetailTab value="cables">
        <EmbeddedCableTable
          filter={{ cable_type: t.id }}
          omit={OMIT}
          emptyText="No cables of this type yet."
        />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.cabletype" objectId={t.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.cabletype" objectId={t.id} />
      </DetailTab>

      <CableTypeDeleteDialog
        cableType={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={() => nav({ to: "/cable-types" })}
      />
    </DetailShell>
  )
}
