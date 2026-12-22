import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useUrlTab } from "@/lib/use-url-tab"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { lazy, Suspense, useCallback, useState } from "react"
import { toast } from "sonner"

import { api, type Tunnel, type TunnelTermination } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { ScrollFrame } from "@/components/table-scroll"
import { TagList } from "@/components/cells/tag-list"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { CopyButton, KvCard, dash, type KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { StatusBadge } from "@/components/status-badge"
import { InfoTip } from "@/components/ui/info-tip"
import { QuantumSafetyValueRow } from "@/components/cells/quantum-safety-cell"
import { TunnelDeleteDialog } from "@/components/tunnel-delete-dialog"
import { TunnelTerminationDialog } from "@/components/tunnel-termination-dialog"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { CustomFieldValues } from "@/components/custom-field-display"
import { RowActions } from "@/components/row-actions"
import { useMe } from "@/lib/use-me"
import { apiErrorToast } from "@/lib/api-toast"
import { fmtKbps } from "@/lib/speed"

// Lazy like the topology canvas - React Flow stays out of the main bundle.
const TunnelMap = lazy(() =>
  import("@/components/tunnels/tunnel-map").then((m) => ({
    default: m.TunnelMap,
  }))
)

export const Route = createFileRoute("/tunnels/$id")({
  component: TunnelDetail,
})

function TunnelDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["tunnel", id],
    queryFn: () => api<Tunnel>(`/api/tunnels/${id}/`),
  })
  if (q.isLoading)
    return <p className="p-6 text-sm text-muted-foreground">Loading…</p>
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body tunnel={q.data} />
}

function Body({ tunnel: t }: { tunnel: Tunnel }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "map" | "terminations" | "journal" | "history"
  >("overview")
  const nav = useNavigate()
  const { canDo } = useMe()
  const [deleting, setDeleting] = useState<Tunnel | null>(null)
  const goBack = useCallback(() => nav({ to: "/tunnels" }), [nav])

  return (
    <DetailShell
      backTo="/tunnels"
      backLabel="Tunnels"
      title={t.name}
      presence={{ type: "tunnel", id: t.id }}
      edit={
        canDo("tunnel", "change") && (
          <EditButton to="/tunnels/$id/edit" params={{ id: t.id }} />
        )
      }
      remove={
        canDo("tunnel", "delete") && (
          <DeleteButton onClick={() => setDeleting(t)} />
        )
      }
      hero={
        <DetailHero
          title={t.name}
          badges={<StatusBadge status={t.status} />}
          tags={
            t.tags.length > 0 && <TagList tags={t.tags} listTo="/tunnels" />
          }
          description={t.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "map", label: "Map" },
        {
          value: "terminations",
          label: "Terminations",
          count: t.terminations.length,
        },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <TunnelOverview tunnel={t} />
      </DetailTab>
      <DetailTab value="map">
        <Suspense fallback={<Loading />}>
          <TunnelMap tunnel={t} />
        </Suspense>
      </DetailTab>
      <DetailTab value="terminations">
        <TerminationsTab tunnel={t} canEdit={canDo("tunnel", "change")} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.tunnel" objectId={t.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.tunnel" objectId={t.id} />
      </DetailTab>

      <TunnelDeleteDialog
        item={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

/** The tunnel's attributes, grouped into labelled tables. Only headline data
 * (name, status, tags, description) stays up top; everything else reads
 * here. */
function TunnelOverview({ tunnel: t }: { tunnel: Tunnel }) {
  const { humanIds } = useMe()

  const attributes: KvRow[] = [
    ...(humanIds && t.numid != null
      ? [
          {
            label: "Number",
            value: <span className="num font-mono">#{t.numid}</span>,
          } satisfies KvRow,
        ]
      : []),
    { label: "Status", value: <StatusBadge status={t.status} /> },
    { label: "Encapsulation", value: t.encapsulation_display },
    {
      label: "Tunnel ID",
      value:
        t.tunnel_id != null ? (
          <span className="num font-mono text-[13px]">{t.tunnel_id}</span>
        ) : (
          dash
        ),
    },
    {
      label: "Group",
      value: t.group ? (
        <Link
          to="/tunnel-groups/$id"
          params={{ id: t.group.id }}
          className="link"
        >
          {t.group.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "IPSec profile",
      value: t.ipsec_profile ? (
        <Link
          to="/ipsec-profiles/$id"
          params={{ id: t.ipsec_profile.id }}
          className="link"
        >
          {t.ipsec_profile.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Key exchange",
      value: <QuantumSafetyValueRow value={t.quantum_safety} />,
    },
    ...(t.ipsec_profile
      ? [
          {
            label: "Sign-in",
            value: (
              <span className="inline-flex items-center gap-1.5">
                {t.sign_in || (
                  <span className="text-muted-foreground">Not recorded</span>
                )}
                <InfoTip>
                  How the two ends prove who they are. It is separate from the
                  key exchange.
                </InfoTip>
              </span>
            ),
          } satisfies KvRow,
        ]
      : []),
    {
      label: "Capacity",
      value: t.capacity_kbps ? (
        <span className="num">{fmtKbps(t.capacity_kbps, { long: true })}</span>
      ) : (
        dash
      ),
    },
  ]

  const notes: KvRow[] = [
    { label: "Description", value: t.description || dash },
    {
      label: "Comments",
      value: t.comments ? (
        <span className="whitespace-pre-wrap">{t.comments}</span>
      ) : (
        dash
      ),
    },
  ]

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <KvCard title="Tunnel" rows={attributes} />
      <CustomFieldValues
        model="tunnel"
        values={t.custom_fields}
        layout="cards"
      />
      <KvCard title="Notes" rows={notes} />
    </div>
  )
}

/** Endpoint cell - device:interface (linked to the interface) or
 * VM:vm-interface (linked to the VM). */
function EndpointCell({ termination: t }: { termination: TunnelTermination }) {
  if (t.interface) {
    return (
      <Link
        to="/interfaces/$id"
        params={{ id: t.interface.id }}
        className="link font-mono text-[13px]"
      >
        {t.interface.device.name}:{t.interface.name}
      </Link>
    )
  }
  if (t.vm_interface) {
    return (
      <Link
        to="/virtual-machines/$id"
        params={{ id: t.vm_interface.vm.id }}
        className="link font-mono text-[13px]"
      >
        {t.vm_interface.vm.name}:{t.vm_interface.name}
      </Link>
    )
  }
  return dash
}

function TerminationsTab({
  tunnel: t,
  canEdit,
}: {
  tunnel: Tunnel
  canEdit: boolean
}) {
  const qc = useQueryClient()
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<TunnelTermination | null>(null)
  const [deleting, setDeleting] = useState<TunnelTermination | null>(null)
  const wg = t.encapsulation === "wireguard"

  const del = useMutation({
    mutationFn: () =>
      api<void>(`/api/tunnel-terminations/${deleting!.id}/`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      toast.success("Termination removed")
      qc.invalidateQueries({ queryKey: ["tunnel", t.id] })
      qc.invalidateQueries({ queryKey: ["tunnels"] })
      setDeleting(null)
    },
    onError: (err) => apiErrorToast(err),
  })

  return (
    <div>
      {canEdit && (
        <div className="mb-3 flex items-center justify-end">
          <Button
            size="sm"
            variant="outline"
            className="h-7"
            onClick={() => {
              setEditing(null)
              setDialogOpen(true)
            }}
          >
            + Add termination
          </Button>
        </div>
      )}
      {t.terminations.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No terminations on this tunnel yet.
        </p>
      ) : (
        <ScrollFrame className="rounded-lg border border-border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Role</TableHead>
                <TableHead className="w-full">Endpoint</TableHead>
                <TableHead>Outside IP</TableHead>
                {wg && <TableHead>Listen port</TableHead>}
                {wg && <TableHead>Public key</TableHead>}
                {canEdit && <TableHead className="w-20" />}
              </TableRow>
            </TableHeader>
            <TableBody>
              {t.terminations.map((term) => (
                <TableRow key={term.id}>
                  <TableCell className="py-2">
                    <Badge variant="secondary">{term.role_display}</Badge>
                  </TableCell>
                  <TableCell className="py-2">
                    <EndpointCell termination={term} />
                  </TableCell>
                  <TableCell className="py-2">
                    {term.outside_ip ? (
                      <Link
                        to="/ips/$id"
                        params={{ id: term.outside_ip.id }}
                        className="link font-mono text-[13px]"
                      >
                        {term.outside_ip.ip_address}
                      </Link>
                    ) : (
                      dash
                    )}
                  </TableCell>
                  {wg && (
                    <TableCell className="py-2 font-mono text-[13px]">
                      {term.endpoint_port &&
                      term.endpoint_port !== term.listen_port
                        ? `${term.listen_port ?? "–"} → ${term.endpoint_port}`
                        : (term.listen_port ?? dash)}
                    </TableCell>
                  )}
                  {wg && (
                    <TableCell className="py-2">
                      {term.public_key ? (
                        <span className="inline-flex items-center gap-1 font-mono text-[13px]">
                          {term.public_key.slice(0, 10)}…
                          <CopyButton value={term.public_key} />
                        </span>
                      ) : (
                        dash
                      )}
                    </TableCell>
                  )}
                  {canEdit && (
                    <TableCell className="py-1 text-right">
                      <RowActions
                        onEdit={() => {
                          setEditing(term)
                          setDialogOpen(true)
                        }}
                        onDelete={() => setDeleting(term)}
                        deleteLabel="Delete termination"
                      />
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </ScrollFrame>
      )}

      <TunnelTerminationDialog
        tunnelId={t.id}
        encapsulation={t.encapsulation}
        termination={editing}
        open={dialogOpen}
        onOpenChange={(o) => {
          setDialogOpen(o)
          if (!o) setEditing(null)
        }}
      />

      <AlertDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove this termination?</AlertDialogTitle>
            <AlertDialogDescription>
              The endpoint is detached from the tunnel. This can't be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={del.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={del.isPending}
              onClick={(e) => {
                e.preventDefault()
                del.mutate()
              }}
            >
              {del.isPending ? "Removing…" : "Remove"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
