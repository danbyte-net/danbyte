import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"

import { api } from "@/lib/api"
import type { IoSystem } from "@/lib/api"
import { objCan, useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { TagList } from "@/components/cells/tag-list"
import { CustomFieldValues } from "@/components/custom-field-display"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import {
  IoSystemDeleteDialog,
  IoSystemSection,
} from "@/components/io-systems-pane"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"

// Where a search hit or a change-log entry for an I/O system lands, and
// where one whose controller was deleted gets a new one.
export const Route = createFileRoute("/io-systems/$id")({
  component: IoSystemDetail,
})

function IoSystemDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["io-system", id],
    queryFn: () => api<IoSystem>(`/api/io-systems/${id}/`),
  })
  if (q.isPending) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  return <Body system={q.data} />
}

type Tab = "overview" | "journal" | "history"

function Body({ system: s }: { system: IoSystem }) {
  const [tab, setTab] = useUrlTab<Tab>("overview")
  const nav = useNavigate()
  const { canDo, humanIds } = useMe()
  const [deleting, setDeleting] = useState(false)
  const canEdit = objCan(s, "change", canDo("iosystem", "change"))

  const rows: KvRow[] = [
    ...(humanIds && s.numid != null
      ? [
          {
            label: "ID",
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
          search={{ tab: "io-systems" }}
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
      label: "Protocol",
      value: <Badge variant="secondary">{s.protocol_display}</Badge>,
    },
    {
      label: "Number",
      value: s.number != null ? <span className="num">{s.number}</span> : dash,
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
  ]

  return (
    <DetailShell
      backTo="/stations"
      backLabel="Stations"
      title={s.name}
      presence={{ type: "iosystem", id: s.id }}
      edit={
        canEdit && (
          <EditButton to="/io-systems/$id/edit" params={{ id: s.id }} />
        )
      }
      remove={
        objCan(s, "delete", canDo("iosystem", "delete")) && (
          <DeleteButton onClick={() => setDeleting(true)} />
        )
      }
      hero={
        <DetailHero
          title={s.name}
          tags={s.tags.length > 0 && <TagList tags={s.tags} />}
          description={s.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="min-w-0">
            <IoSystemSection system={s} own />
          </div>
          <div className="grid content-start gap-6">
            <KvCard title="I/O system" rows={rows} />
            <CustomFieldValues
              model="iosystem"
              values={s.custom_fields}
              layout="cards"
            />
          </div>
        </div>
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.iosystem" objectId={s.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.iosystem" objectId={s.id} />
      </DetailTab>
      <IoSystemDeleteDialog
        system={deleting ? s : null}
        onOpenChange={setDeleting}
        onDeleted={() => nav({ to: "/stations" })}
      />
    </DetailShell>
  )
}
