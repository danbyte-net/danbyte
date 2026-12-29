import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useCallback, useState } from "react"

import { api } from "@/lib/api"
import type { PowerFeed } from "@/lib/api"
import { useUrlTab } from "@/lib/use-url-tab"
import { useMe } from "@/lib/use-me"
import { TimeCell } from "@/components/cells/time-ago"
import { TagList } from "@/components/cells/tag-list"
import { RackCell } from "@/components/cells/rack-cell"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { StatusBadge } from "@/components/status-badge"
import { QueryError } from "@/components/query-error"
import { PowerFeedDeleteDialog } from "@/components/power-feed-delete-dialog"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { ObjectDocuments } from "@/components/object-documents"
import {
  AffectedPanel,
  useAffectedCount,
} from "@/components/feed-affected-panel"
import { UpcomingMaintenancePanel } from "@/components/monitoring/upcoming-maintenance"
import { CustomFieldValues } from "@/components/custom-field-display"
import { EmbeddedCableTable } from "@/components/embedded-tables"

export const Route = createFileRoute("/power-feeds/$id")({
  component: PowerFeedDetail,
})

function PowerFeedDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["power-feed", id],
    queryFn: () => api<PowerFeed>(`/api/power-feeds/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body feed={q.data} />
}

/** The panel this feed draws from - its own page, one hop up the power path. */
function PanelLink({ panel }: { panel: { id: string; name: string } }) {
  return (
    <Link to="/power-panels/$id" params={{ id: panel.id }} className="link">
      {panel.name}
    </Link>
  )
}

function Body({ feed: f }: { feed: PowerFeed }) {
  const [tab, setTab] = useUrlTab<
    | "overview"
    | "terminations"
    | "affected"
    | "documents"
    | "journal"
    | "history"
  >("overview")
  const nav = useNavigate()
  const { canDo } = useMe()
  const [deleting, setDeleting] = useState<PowerFeed | null>(null)
  const affected = useAffectedCount("powerfeed", f.id)
  const goBack = useCallback(() => nav({ to: "/power-feeds" }), [nav])

  return (
    <DetailShell
      backTo="/power-feeds"
      backLabel="Power feeds"
      title={f.name}
      presence={{ type: "powerfeed", id: f.id }}
      edit={
        canDo("powerfeed", "change") && (
          <EditButton to="/power-feeds/$id/edit" params={{ id: f.id }} />
        )
      }
      remove={
        canDo("powerfeed", "delete") && (
          <DeleteButton onClick={() => setDeleting(f)} />
        )
      }
      hero={
        <DetailHero
          title={f.name}
          badges={<StatusBadge status={f.status} />}
          subtitle={
            <>
              <PanelLink panel={f.power_panel} />
              {f.rack && (
                <>
                  <span aria-hidden="true">·</span>
                  <RackCell rack={f.rack} />
                </>
              )}
            </>
          }
          tags={
            f.tags.length > 0 && <TagList tags={f.tags} listTo="/power-feeds" />
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "terminations", label: "Terminations", count: f.cable_count },
        { value: "affected", label: "Affected", count: affected },
        { value: "documents", label: "Documents", count: f.document_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <div className="mb-6 empty:hidden">
          <UpcomingMaintenancePanel objectType="powerfeed" objectId={f.id} />
        </div>
        <FeedOverview feed={f} />
      </DetailTab>
      <DetailTab value="terminations">
        <EmbeddedCableTable
          filter={{ power_feed: f.id }}
          emptyText="Nothing is cabled to this feed yet."
          searchable={false}
        />
      </DetailTab>
      <DetailTab value="affected">
        <AffectedPanel kind="powerfeed" id={f.id} name={f.name} />
      </DetailTab>
      <DetailTab value="documents">
        <ObjectDocuments objectType="api.powerfeed" objectId={f.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.powerfeed" objectId={f.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.powerfeed" objectId={f.id} />
      </DetailTab>

      <PowerFeedDeleteDialog
        item={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

function FeedOverview({ feed: f }: { feed: PowerFeed }) {
  const { humanIds } = useMe()

  const details: KvRow[] = [
    ...(humanIds && f.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{f.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    { label: "Name", value: f.name, copy: f.name },
    // A feed always draws from a panel - the FK is non-nullable.
    { label: "Panel", value: <PanelLink panel={f.power_panel} /> },
    { label: "Rack", value: f.rack ? <RackCell rack={f.rack} /> : dash },
    { label: "Status", value: <StatusBadge status={f.status} /> },
    { label: "Type", value: f.type_display || dash },
  ]

  // Only what the feed records. Danbyte does not compute a draw against this
  // ceiling, so the page states the ceiling and leaves it at that.
  const electrical: KvRow[] = [
    { label: "Supply", value: f.supply_display || dash },
    { label: "Phase", value: f.phase_display || dash },
    { label: "Side", value: f.side || dash },
    {
      label: "Voltage",
      value:
        f.voltage != null ? <span className="num">{f.voltage} V</span> : dash,
    },
    {
      label: "Amperage",
      value:
        f.amperage != null ? <span className="num">{f.amperage} A</span> : dash,
    },
    {
      label: "Max utilization",
      value: <span className="num">{f.max_utilization}%</span>,
    },
  ]

  const record: KvRow[] = [
    { label: "Created", value: <TimeCell iso={f.created_at} /> },
    { label: "Updated", value: <TimeCell iso={f.updated_at} /> },
  ]

  const notes: KvRow[] = [
    {
      label: "Comments",
      value: f.comments ? (
        <span className="whitespace-pre-wrap">{f.comments}</span>
      ) : (
        dash
      ),
    },
  ]

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Feed" rows={details} />
      <CustomFieldValues
        model="powerfeed"
        values={f.custom_fields}
        layout="cards"
      />
      <KvCard title="Electrical" rows={electrical} />
      <KvCard title="Record" rows={record} />
      <KvCard title="Notes" rows={notes} />
    </div>
  )
}
