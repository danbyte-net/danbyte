import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useState } from "react"

import { api } from "@/lib/api"
import type { BuildingMaterial } from "@/lib/api"
import { useUrlTab } from "@/lib/use-url-tab"
import { useMe } from "@/lib/use-me"
import { ColorBadge } from "@/components/cells/color-badge"
import { TimeCell } from "@/components/cells/time-ago"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { BuildingMaterialDeleteDialog } from "@/components/building-material-delete-dialog"
import { MaterialSwatch } from "@/components/material-swatch"
import { materialColor, textureLabel } from "@/lib/building-materials"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"

export const Route = createFileRoute("/building-materials/$id")({
  component: BuildingMaterialDetail,
})

function BuildingMaterialDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["building-material", id],
    queryFn: () => api<BuildingMaterial>(`/api/building-materials/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body type={q.data} />
}

function Body({ type: t }: { type: BuildingMaterial }) {
  const [tab, setTab] = useUrlTab<"overview" | "journal" | "history">(
    "overview"
  )
  const nav = useNavigate()
  const { canDo } = useMe()
  const [deleting, setDeleting] = useState<BuildingMaterial | null>(null)
  const goBack = useCallback(() => nav({ to: "/building-materials" }), [nav])

  return (
    <DetailShell
      backTo="/building-materials"
      backLabel="Building materials"
      title={t.name}
      presence={{ type: "buildingmaterial", id: t.id }}
      edit={
        canDo("buildingmaterial", "change") && (
          <EditButton to="/building-materials/$id/edit" params={{ id: t.id }} />
        )
      }
      remove={
        canDo("buildingmaterial", "delete") && (
          <DeleteButton onClick={() => setDeleting(t)} />
        )
      }
      hero={
        <DetailHero
          title={
            <ColorBadge
              name={t.name}
              color={materialColor("", t) ?? undefined}
            />
          }
          description={t.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <Overview type={t} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.buildingmaterial" objectId={t.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.buildingmaterial" objectId={t.id} />
      </DetailTab>

      <BuildingMaterialDeleteDialog
        material={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

function Overview({ type: t }: { type: BuildingMaterial }) {
  const { humanIds } = useMe()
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
      label: "Slug",
      value: <span className="font-mono text-[13px]">{t.slug}</span>,
      copy: t.slug,
    },
    {
      label: "Color",
      value: t.color ? (
        <ColorBadge name={t.color} color={t.color} className="font-mono" />
      ) : (
        dash
      ),
    },
    {
      label: "Texture",
      value: (
        <span className="inline-flex items-center gap-1.5">
          <MaterialSwatch material={t} />
          {textureLabel(t.texture)}
        </span>
      ),
    },
    {
      label: "Thickness",
      value:
        t.thickness_mm != null ? (
          <span className="num">{t.thickness_mm} mm</span>
        ) : (
          dash
        ),
    },
    {
      label: "Walls",
      value: <span className="num">{t.wall_count}</span>,
    },
    { label: "Created", value: <TimeCell iso={t.created_at} /> },
    { label: "Updated", value: <TimeCell iso={t.updated_at} /> },
  ]
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Building material" rows={rows} />
    </div>
  )
}
