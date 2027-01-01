import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useMemo, useState } from "react"

import { api } from "@/lib/api"
import type { TrayType } from "@/lib/api"
import { plainDescription } from "@/lib/description-links"
import { sizeText } from "@/lib/tray-types"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { useWhyWrite } from "@/components/change-sets/write-gate"
import { TagList } from "@/components/cells/tag-list"
import { ColorSwatch } from "@/components/color-swatch"
import { DefaultBadge } from "@/components/columns/tray-type-columns"
import { CustomFieldValues } from "@/components/custom-field-display"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmbeddedCableTrayTable } from "@/components/embedded-tables"
import { TrayEnd } from "@/components/floorplan/tray-end"
import { runOfType } from "@/components/floorplan/tray-type-lanes"
import { KvCard, dash } from "@/components/kv-card"
import { AssignToSiteButton, useCatalogScope } from "@/components/local-catalog"
import {
  LocalityBadge,
  PromoteToGlobalButton,
} from "@/components/locality-badge"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { TrayTypeDeleteDialog } from "@/components/tray-type-delete-dialog"
import { TrayTypeUseDialog } from "@/components/tray-type-use-dialog"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"

export const Route = createFileRoute("/tray-types/$id")({
  component: TrayTypeDetail,
  // ?saved - arrive from its form: its trays may want the change.
  validateSearch: (s: Record<string, unknown>): { saved?: boolean } =>
    s.saved === true ? { saved: true } : {},
})

const OMIT = ["tray_type"] as const

function TrayTypeDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["tray-type", id],
    queryFn: () => api<TrayType>(`/api/tray-types/${id}/`),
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

function Body({ type: t }: { type: TrayType }) {
  const [tab, setTab] = useUrlTab<"overview" | "trays" | "journal" | "history">(
    "overview"
  )
  const { saved } = Route.useSearch()
  const nav = useNavigate()
  const { humanIds, canDo, siteSeparation } = useMe()
  const outside = !!useWhyWrite("POST /api/tray-types/{}/apply/")
  const [deleting, setDeleting] = useState<TrayType | null>(null)
  const [using, setUsing] = useState(false)
  const { canChange, canRemove, canPromote, canAssign } = useCatalogScope(
    t,
    "traytype"
  )
  const canUse = canDo("floorplantray", "change") && !outside
  const stale = [["tray-types"], ["tray-type", t.id]]
  const size = sizeText(t)
  const run = useMemo(() => runOfType(t), [t])
  const close = useCallback(() => {
    setUsing(false)
    if (saved)
      void nav({
        to: ".",
        search: (prev: Record<string, unknown>) => ({
          ...prev,
          saved: undefined,
        }),
        replace: true,
      } as never)
  }, [nav, saved])

  return (
    <DetailShell
      backTo="/tray-types"
      backLabel="Tray types"
      title={t.name}
      presence={{ type: "traytype", id: t.id }}
      edit={
        canChange && (
          <EditButton to="/tray-types/$id/edit" params={{ id: t.id }} />
        )
      }
      more={
        canUse &&
        t.tray_count > 0 && (
          <DropdownMenuItem onSelect={() => setUsing(true)}>
            Use on its trays…
          </DropdownMenuItem>
        )
      }
      remove={canRemove && <DeleteButton onClick={() => setDeleting(t)} />}
      hero={
        <DetailHero
          title={t.name}
          badges={
            <>
              <DefaultBadge type={t} />
              {siteSeparation && <LocalityBadge owningSite={t.owning_site} />}
              {siteSeparation && canPromote && (
                <PromoteToGlobalButton
                  url={`/api/tray-types/${t.id}/promote/`}
                  name={t.name}
                  invalidate={stale}
                />
              )}
              {canAssign && (
                <AssignToSiteButton
                  endpoint="/api/tray-types/"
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
        { value: "trays", label: "Trays", count: t.tray_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="grid items-start gap-6 lg:grid-cols-2">
          <KvCard
            title="Tray type"
            rows={[
              ...(humanIds && t.numid != null
                ? [
                    {
                      label: "Number",
                      value: <span className="num font-mono">#{t.numid}</span>,
                    },
                  ]
                : []),
              { label: "Site", value: t.owning_site?.name ?? "All sites" },
              { label: "Kind", value: t.kind || dash },
              { label: "Level", value: t.level_display },
              {
                label: "Size",
                value: size ? <span className="num">{size}</span> : dash,
              },
              {
                label: "Capacity",
                value:
                  t.capacity != null ? (
                    <span className="num">{t.capacity} cables</span>
                  ) : (
                    dash
                  ),
              },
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
          <section>
            <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
              Lanes
            </h2>
            {t.lanes.length ? (
              <TrayEnd
                run={run}
                label="The tray from its end"
                caption={(s) => `${Math.round(s.width)} mm`}
              />
            ) : (
              <p className="text-sm text-muted-foreground">
                No lanes. A tray of this type keeps its own.
              </p>
            )}
          </section>
          <CustomFieldValues
            model="traytype"
            values={t.custom_fields}
            layout="cards"
          />
        </div>
      </DetailTab>
      <DetailTab value="trays">
        <EmbeddedCableTrayTable
          filter={{ tray_type: t.id }}
          omit={OMIT}
          emptyText="No trays of this type yet."
        />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.traytype" objectId={t.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.traytype" objectId={t.id} />
      </DetailTab>

      <TrayTypeUseDialog
        type={t}
        open={canUse && (using || !!saved)}
        onlyIfNeeded={!using}
        onClose={close}
      />
      <TrayTypeDeleteDialog
        type={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={() => nav({ to: "/tray-types" })}
      />
    </DetailShell>
  )
}
