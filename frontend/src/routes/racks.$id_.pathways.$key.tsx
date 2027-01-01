import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useMemo, useState } from "react"

import { api } from "@/lib/api"
import type { Rack, ResolvedPathway, ResolvedPathways } from "@/lib/api"
import {
  KIND_LABEL,
  SUBKIND_LABEL,
  LID_LABEL,
  WAY_OUT_LABEL,
  sizeText,
  unitsText,
  whereText,
} from "@/lib/rack-pathways"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton, EditButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { SourceBadge } from "@/components/columns/rack-pathway-columns"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmbeddedCableTable } from "@/components/embedded-tables"
import { EmptyState } from "@/components/empty-state"
import { FillBadge } from "@/components/fill-badge"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { ManagerEditorDialog } from "@/components/rack-manager/manager-editor"
import {
  PathwayDialog,
  pathwaysKey,
  usePathwayRights,
  usePathwayWrites,
} from "@/components/rack-pathways-pane"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

interface PathwaySearch {
  tab?: string
  arrange?: string
}

// One of a rack's pathways, by its key in the rack: one that comes with the
// kit or the rack type has no row of its own until it is changed.
export const Route = createFileRoute("/racks/$id_/pathways/$key")({
  validateSearch: (s: Record<string, unknown>): PathwaySearch => ({
    ...(typeof s.tab === "string" ? { tab: s.tab } : {}),
    // ?arrange=1 - the editor of a cable manager's cables.
    ...(s.arrange ? { arrange: "1" } : {}),
  }),
  component: PathwayPage,
})

function PathwayPage() {
  const { id, key } = Route.useParams()
  const rack = useQuery({
    queryKey: ["rack", id],
    queryFn: () => api<Rack>(`/api/racks/${id}/`),
  })
  const pathways = useQuery({
    queryKey: pathwaysKey({ rackId: id }),
    queryFn: () =>
      api<ResolvedPathways>(`/api/rack-pathways/resolved/?rack=${id}`),
  })
  if (rack.isLoading || pathways.isLoading) return <Loading />
  const error = rack.error ?? pathways.error
  if (error)
    return (
      <div className="p-6">
        <QueryError error={error} />
      </div>
    )
  if (!rack.data || !pathways.data) return null
  const p = pathways.data.items.find((i) => i.key === key)
  if (!p)
    return (
      <div className="p-6">
        <EmptyState title="Not on this rack" />
      </div>
    )
  return (
    <Body rack={rack.data} p={p} defaultFill={pathways.data.fill_limit_pct} />
  )
}

function Body({
  rack,
  p,
  defaultFill,
}: {
  rack: Rack
  p: ResolvedPathway
  defaultFill: number
}) {
  const navigate = useNavigate()
  const { arrange } = Route.useSearch()
  const { canDo } = useMe()
  // Cables run through a row only: one that is inherited has none.
  const arrangeable =
    p.kind === "horizontal" && !!p.id && canDo("cableway", "view")
  const qc = useQueryClient()
  const owner = useMemo(() => ({ rackId: rack.id }), [rack.id])
  const rights = usePathwayRights("rack")
  const { remove, invalidate } = usePathwayWrites(owner)
  const [tab, setTab] = useUrlTab("overview")
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const toRack = () =>
    navigate({
      to: "/racks/$id",
      params: { id: rack.id },
      search: { tab: "pathways" },
    })

  const facts: KvRow[] = [
    {
      label: "Rack",
      value: (
        <Link to="/racks/$id" params={{ id: rack.id }} className="link">
          {rack.name}
        </Link>
      ),
    },
    { label: "Kind", value: KIND_LABEL[p.kind] },
    { label: "Type", value: p.subkind ? SUBKIND_LABEL[p.subkind] : dash },
    { label: "Where", value: whereText(p) || dash },
    {
      label: "Units",
      value:
        p.u_from != null ? <span className="num">{unitsText(p)}</span> : dash,
    },
    ...(p.kind === "horizontal"
      ? [{ label: "Cables leave", value: WAY_OUT_LABEL[p.way_out || "auto"] }]
      : []),
    ...(p.has_lid ? [{ label: "Lid", value: LID_LABEL[p.lid || "auto"] }] : []),
    { label: "Model", value: p.accessory_type?.name ?? dash },
    {
      label: "Device",
      value: p.device ? (
        <Link to="/devices/$id" params={{ id: p.device.id }} className="link">
          {p.device.name}
        </Link>
      ) : (
        dash
      ),
    },
    { label: "Source", value: <SourceBadge p={p} /> },
    { label: "Description", value: p.description || dash },
  ]
  const capacity: KvRow[] = [
    {
      label: "Cables",
      value: p.cables != null ? <span className="num">{p.cables}</span> : dash,
    },
    {
      label: "Fill",
      value: p.full_pct != null ? <FillBadge share={p.full_pct / 100} /> : dash,
    },
    {
      label: "Fill limit",
      value: <span className="num">{p.fill_limit_pct} %</span>,
    },
    {
      label: "Inner size",
      value: sizeText(p) ? <span className="num">{sizeText(p)}</span> : dash,
    },
  ]
  const pictures = (["front", "rear"] as const).filter((f) => p.images?.[f])

  return (
    <DetailShell
      backTo="/racks/$id"
      backParams={{ id: rack.id }}
      backSearch={{ tab: "pathways" }}
      backLabel={rack.name}
      title={p.label}
      edit={
        rights.canEdit(p) ? (
          <EditButton onClick={() => setEditing(true)} />
        ) : undefined
      }
      actions={
        <>
          {arrangeable && (
            <Button size="sm" variant="outline" asChild>
              <Link
                to="/racks/$id/pathways/$key"
                params={{ id: rack.id, key: p.key }}
                search={(s) => ({ ...s, arrange: "1" })}
              >
                Arrange cables
              </Link>
            </Button>
          )}
          <Button size="sm" variant="outline" asChild>
            <Link
              to="/racks/$id"
              params={{ id: rack.id }}
              search={{ pathway: p.key }}
            >
              Show in rack
            </Link>
          </Button>
        </>
      }
      remove={
        rights.canRemove(p) ? (
          <DeleteButton onClick={() => setDeleting(true)} />
        ) : undefined
      }
      hero={
        <DetailHero
          title={p.label}
          badges={p.hidden ? <Badge variant="secondary">Hidden</Badge> : null}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(p.kind !== "channel"
          ? [{ value: "cables", label: "Cables", count: p.cables }]
          : []),
        ...(p.id
          ? [
              { value: "journal", label: "Journal" },
              { value: "history", label: "Change log" },
            ]
          : []),
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="space-y-6">
          {pictures.length > 0 && (
            <div className="grid gap-6 lg:grid-cols-2">
              {pictures.map((f) => (
                <figure key={f} className="min-w-0 space-y-2">
                  <figcaption className="text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
                    {f}
                  </figcaption>
                  <img
                    src={p.images?.[f] ?? ""}
                    alt=""
                    className="w-full rounded-md border border-border bg-zinc-950"
                  />
                </figure>
              ))}
            </div>
          )}
          <div className="grid items-start gap-6 lg:grid-cols-2">
            <KvCard title="Pathway" rows={facts} />
            <KvCard title="Capacity" rows={capacity} />
          </div>
        </div>
      </DetailTab>
      <DetailTab value="cables">
        {p.id ? (
          <EmbeddedCableTable
            filter={{ pathway: p.id }}
            emptyText="No cables through it."
          />
        ) : (
          // No cable has a recorded way through one without a row.
          <EmptyState title="No cables through it" />
        )}
      </DetailTab>
      {p.id && (
        <>
          <DetailTab value="journal">
            <JournalPanel objectType="api.rackpathway" objectId={p.id} />
          </DetailTab>
          <DetailTab value="history">
            <ChangeLogPanel objectType="api.rackpathway" objectId={p.id} />
          </DetailTab>
        </>
      )}
      <PathwayDialog
        owner={owner}
        level="rack"
        pathway={p}
        defaultFill={defaultFill}
        open={editing}
        onOpenChange={setEditing}
        onSaved={() => {
          void invalidate()
          void qc.invalidateQueries({ queryKey: ["rack-scene", rack.id] })
        }}
      />
      <ManagerEditorDialog
        pathway={arrange && arrangeable ? p.id : null}
        picture={p.images?.[p.face === "rear" ? "rear" : "front"]}
        canEdit={rights.canEdit(p)}
        onClose={() =>
          void navigate({
            to: "/racks/$id/pathways/$key",
            params: { id: rack.id, key: p.key },
            search: ({ arrange: _off, ...s }) => s,
            replace: true,
          })
        }
      />
      <AlertDialog open={deleting} onOpenChange={setDeleting}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {p.label}?</AlertDialogTitle>
            <AlertDialogDescription>
              This action can't be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={remove.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={remove.isPending}
              onClick={(e) => {
                e.preventDefault()
                if (p.id)
                  remove.mutate(p.id, { onSuccess: () => void toRack() })
              }}
            >
              {remove.isPending ? "Deleting…" : "Delete"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </DetailShell>
  )
}
