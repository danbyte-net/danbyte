import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Box, Columns3, MapPin } from "lucide-react"
import { useMemo, useState } from "react"

import { api } from "@/lib/api"
import type { CableTray } from "@/lib/api"
import { plainDescription } from "@/lib/description-links"
import { fieldsText, invalidateTrays, sizeText } from "@/lib/tray-types"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { CableTrayDeleteDialog } from "@/components/cable-tray-delete-dialog"
import { useWhyWrite } from "@/components/change-sets/write-gate"
import { ColorSwatch } from "@/components/color-swatch"
import {
  TrayCableCount,
  TrayFillCell,
} from "@/components/columns/cable-tray-columns"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmbeddedCableTable } from "@/components/embedded-tables"
import { draftOf, heldOf, tooFull } from "@/components/floorplan/lane-edit"
import type { TrayRun } from "@/components/floorplan/lane-edit"
import { LaneEditorDialog } from "@/components/floorplan/lane-editor"
import { LaneRun } from "@/components/floorplan/lane-run"
import { TrayEnd } from "@/components/floorplan/tray-end"
import { KvCard, dash } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import { useTrayFill } from "@/components/use-tray-fill"

export const Route = createFileRoute("/cable-trays/$id")({
  component: CableTrayDetail,
  // ?lanes=<trayId> - its lanes opened, as over the plan.
  validateSearch: (s: Record<string, unknown>): { lanes?: string } =>
    typeof s.lanes === "string" ? { lanes: s.lanes } : {},
})

function CableTrayDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["cable-tray", id],
    queryFn: () => api<CableTray>(`/api/floor-plan-trays/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body tray={q.data} />
}

const nobody: ReadonlySet<string> = new Set()

function Body({ tray: t }: { tray: CableTray }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "cables" | "journal" | "history"
  >("overview")
  const { lanes } = Route.useSearch()
  const nav = useNavigate()
  const qc = useQueryClient()
  const { canDo } = useMe()
  const outside = !!useWhyWrite("PATCH /api/floor-plan-trays/{}/")
  const canChange = !outside && !!t.permissions?.change
  const canRemove = !outside && !!t.permissions?.delete
  const [deleting, setDeleting] = useState(false)
  const one = useMemo(() => [{ id: t.id }], [t.id])
  const fill = useTrayFill(one).get(t.id)
  const name = t.name || "Tray"

  const run = useQuery({
    queryKey: ["tray-run-view", t.id],
    queryFn: () => api<TrayRun>(`/api/floor-plan-trays/${t.id}/run/`),
  })
  const full = useMemo(() => {
    if (!run.data) return nobody
    const d = draftOf(run.data)
    return tooFull(
      d,
      heldOf(run.data, d),
      new Map(run.data.cables.map((c) => [c.id, c]))
    )
  }, [run.data])
  const openLanes = (open: boolean) =>
    void nav({
      to: ".",
      search: (prev: Record<string, unknown>) => ({
        ...prev,
        lanes: open ? t.id : undefined,
      }),
      replace: !open,
    } as never)

  return (
    <DetailShell
      backTo="/cable-trays"
      backLabel="Cable trays"
      title={name}
      presence={{ type: "floorplantray", id: t.id }}
      edit={
        canChange && (
          <EditButton to="/cable-trays/$id/edit" params={{ id: t.id }} />
        )
      }
      actions={
        <>
          <Button variant="outline" size="sm" onClick={() => openLanes(true)}>
            <Columns3 className="h-3.5 w-3.5" /> Lanes
          </Button>
          {t.floor_plan && (
            <>
              <Button variant="outline" size="sm" asChild>
                <Link
                  to="/floorplans/$id"
                  params={{ id: t.floor_plan.id }}
                  search={{ tray: t.id }}
                >
                  <MapPin className="h-3.5 w-3.5" /> Show on plan
                </Link>
              </Button>
              <Button variant="outline" size="sm" asChild>
                <Link
                  to="/floorplans/$id"
                  params={{ id: t.floor_plan.id }}
                  search={{ tray: t.id, viz: "3d" }}
                >
                  <Box className="h-3.5 w-3.5" /> Show in 3D
                </Link>
              </Button>
            </>
          )}
        </>
      }
      remove={canRemove && <DeleteButton onClick={() => setDeleting(true)} />}
      hero={
        <DetailHero
          title={name}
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
          <KvCard
            title="Cable tray"
            rows={[
              {
                label: "Type",
                value: t.tray_type ? (
                  <Link
                    to="/tray-types/$id"
                    params={{ id: t.tray_type.id }}
                    className="link"
                  >
                    {t.tray_type.name}
                  </Link>
                ) : (
                  dash
                ),
              },
              ...(t.type_changes.length
                ? [
                    {
                      label: "Differs from its type",
                      value: fieldsText(t.type_changes),
                    },
                  ]
                : []),
              {
                label: "Floor plan",
                value: t.floor_plan ? (
                  <Link
                    to="/floorplans/$id"
                    params={{ id: t.floor_plan.id }}
                    search={{ tray: t.id }}
                    className="link"
                  >
                    {t.floor_plan.name}
                  </Link>
                ) : (
                  "Hidden"
                ),
              },
              {
                label: "Site",
                value: t.site ? (
                  <Link
                    to="/sites/$id"
                    params={{ id: t.site.id }}
                    className="link"
                  >
                    {t.site.name}
                  </Link>
                ) : (
                  dash
                ),
              },
              { label: "Kind", value: t.kind || dash },
              { label: "Level", value: t.level_display },
              {
                label: "Elevation",
                value:
                  t.elevation_mm != null ? (
                    <span className="num">{t.elevation_mm} mm</span>
                  ) : (
                    "From its level"
                  ),
              },
              {
                label: "Size",
                value: sizeText(t) ? (
                  <span className="num">{sizeText(t)}</span>
                ) : (
                  dash
                ),
              },
              { label: "Cables", value: <TrayCableCount tray={t} /> },
              {
                label: "Capacity",
                value:
                  t.capacity != null ? (
                    <span className="num">{t.capacity} cables</span>
                  ) : (
                    dash
                  ),
              },
              { label: "Fill", value: <TrayFillCell fill={fill} /> },
              {
                label: "Color",
                value: t.color ? (
                  <span className="inline-flex items-center gap-1.5">
                    <ColorSwatch color={t.color} />
                    {t.color}
                  </span>
                ) : (
                  dash
                ),
              },
            ]}
          />
          <div className="grid min-w-0 gap-6 *:min-w-0">
            <section>
              <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
                From its end
              </h2>
              {run.data ? (
                <TrayEnd
                  run={run.data}
                  label={`${name} from its end`}
                  onPress={(id) =>
                    void nav({ to: "/cables/$id", params: { id } })
                  }
                />
              ) : run.isError ? (
                <QueryError error={run.error} />
              ) : (
                <Loading />
              )}
            </section>
            {run.data && run.data.trays.length > 1 && (
              <section>
                <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
                  Its run, {run.data.trays.length} trays
                </h2>
                <LaneRun
                  trays={run.data.trays}
                  current={t.id}
                  full={full}
                  lit={nobody}
                  reached={nobody}
                  most={360}
                  onPick={(id) =>
                    nav({ to: "/cable-trays/$id", params: { id } })
                  }
                />
              </section>
            )}
          </div>
        </div>
      </DetailTab>
      <DetailTab value="cables">
        <EmbeddedCableTable
          filter={{ tray: t.id }}
          emptyText={
            t.hidden_cable_count
              ? "No cables you may view."
              : "No cables in this tray yet."
          }
        />
        {t.hidden_cable_count > 0 && (
          <p className="mt-2 text-xs text-muted-foreground">
            {t.hidden_cable_count} more you may not view.
          </p>
        )}
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.floorplantray" objectId={t.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.floorplantray" objectId={t.id} />
      </DetailTab>

      <LaneEditorDialog
        tray={lanes ?? null}
        planId={t.floor_plan?.id ?? ""}
        canEdit={!outside && canDo("floorplantray", "change")}
        onClose={() => openLanes(false)}
        onSaved={() => invalidateTrays(qc)}
      />
      <CableTrayDeleteDialog
        tray={deleting ? t : null}
        onOpenChange={(o) => !o && setDeleting(false)}
        onDeleted={() => nav({ to: "/cable-trays" })}
      />
    </DetailShell>
  )
}
