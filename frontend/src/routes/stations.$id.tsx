import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"

import { api } from "@/lib/api"
import type { Station } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { TagList } from "@/components/cells/tag-list"
import { CustomFieldValues } from "@/components/custom-field-display"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { IoSystemsPane, useIoSystems } from "@/components/io-systems-pane"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { StationDeleteDialog } from "@/components/station-delete-dialog"
import { StationSlots, StationView } from "@/components/station-view"

export const Route = createFileRoute("/stations/$id")({
  component: StationDetail,
})

function StationDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["station", id],
    queryFn: () => api<Station>(`/api/stations/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body station={q.data} />
}

type Tab = "overview" | "io-systems" | "journal" | "history"

function Body({ station: s }: { station: Station }) {
  const [tab, setTab] = useUrlTab<Tab>("overview")
  const nav = useNavigate()
  const { canDo, humanIds } = useMe()
  const [deleting, setDeleting] = useState<Station | null>(null)
  const io = useIoSystems({ station: s.id }, canDo("iosystem", "view"))
  // Moving modules changes devices: both rights, as the server checks.
  const canEdit = canDo("station", "change") && canDo("device", "change")

  const rows: KvRow[] = [
    ...(humanIds && s.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{s.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Controller",
      value: s.controller ? (
        <Link
          to="/devices/$id"
          params={{ id: s.controller.id }}
          className="link font-mono text-[13px]"
        >
          {s.controller.name}
        </Link>
      ) : (
        <span className="text-muted-foreground">
          {s.controller_hidden ? "Hidden" : "None"}
        </span>
      ),
    },
    {
      label: "Site",
      value: s.site ? (
        <Link to="/sites/$id" params={{ id: s.site.id }} className="link">
          {s.site.name}
        </Link>
      ) : (
        dash
      ),
    },
    { label: "First slot", value: <span className="num">{s.first_slot}</span> },
    {
      label: "Modules",
      value: <span className="num">{s.member_count}</span>,
    },
  ]

  return (
    <DetailShell
      backTo="/stations"
      backLabel="Stations"
      title={s.name}
      presence={{ type: "station", id: s.id }}
      edit={
        canDo("station", "change") && (
          <EditButton to="/stations/$id/edit" params={{ id: s.id }} />
        )
      }
      remove={
        canDo("station", "delete") && (
          <DeleteButton onClick={() => setDeleting(s)} />
        )
      }
      hero={
        <DetailHero
          title={s.name}
          tags={
            s.tags.length > 0 && <TagList tags={s.tags} listTo="/stations" />
          }
          description={s.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(canDo("iosystem", "view")
          ? [
              {
                value: "io-systems",
                label: "I/O systems",
                count: io.data?.count || undefined,
              },
            ]
          : []),
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v)}
    >
      <DetailTab value="overview">
        <div className="grid gap-6 max-md:grid-cols-[minmax(0,1fr)]">
          <div className="grid gap-6 max-md:grid-cols-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_20rem]">
            <div className="min-w-0">
              {!s.controller && !s.controller_hidden && (
                <p className="mb-3 text-sm text-muted-foreground">
                  No controller.{" "}
                  {canDo("station", "change") && (
                    <Link
                      to="/stations/$id/edit"
                      params={{ id: s.id }}
                      className="link"
                    >
                      Pick one
                    </Link>
                  )}
                </p>
              )}
              <StationView station={s} canEdit={canEdit && !!s.controller} />
            </div>
            <div className="grid content-start gap-6">
              <KvCard title="Station" rows={rows} />
              {s.comments && (
                <KvCard
                  title="Notes"
                  rows={[
                    {
                      label: "Comments",
                      value: (
                        <span className="whitespace-pre-wrap">
                          {s.comments}
                        </span>
                      ),
                    },
                  ]}
                />
              )}
              <CustomFieldValues
                model="station"
                values={s.custom_fields}
                layout="cards"
              />
            </div>
          </div>
          <StationSlots station={s} canEdit={canEdit && !!s.controller} />
        </div>
      </DetailTab>
      <DetailTab value="io-systems">
        <IoSystemsPane
          scope={{ station: s.id }}
          controllerId={s.controller?.id}
          siteId={s.site?.id}
        />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.station" objectId={s.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.station" objectId={s.id} />
      </DetailTab>
      <StationDeleteDialog
        station={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={() => nav({ to: "/stations" })}
      />
    </DetailShell>
  )
}
