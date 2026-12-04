import { UpcomingMaintenancePanel } from "@/components/monitoring/upcoming-maintenance"
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useUrlTab } from "@/lib/use-url-tab"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { Cable as CableIcon, Pencil, Plus, Trash2 } from "lucide-react"
import { useCallback, useState } from "react"

import {
  api,
  type Circuit,
  type CircuitTermination,
  type CircuitTermSide,
} from "@/lib/api"
import { Button } from "@/components/ui/button"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { TagList } from "@/components/cells/tag-list"
import { CopyButton, KvCard, dash, type KvRow } from "@/components/kv-card"
import { Table, TableBody, TableCell, TableRow } from "@/components/ui/table"
import { ScrollFrame } from "@/components/table-scroll"
import { QueryError } from "@/components/query-error"
import { CircuitDeleteDialog } from "@/components/circuit-delete-dialog"
import { CircuitTerminationDialog } from "@/components/circuit-termination-dialog"
import { StatusBadge } from "@/components/status-badge"
import { ColorBadge } from "@/components/cells/color-badge"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { hereUrl } from "@/lib/return-url"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { ObjectDocuments } from "@/components/object-documents"
import { CustomFieldValues } from "@/components/custom-field-display"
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
import { useMe } from "@/lib/use-me"
import { apiErrorToast } from "@/lib/api-toast"
import { fmtKbps } from "@/lib/speed"
import { ObjectSlaPanel } from "@/components/monitoring/sla-add"

export const Route = createFileRoute("/circuits/$id")({
  component: CircuitDetail,
})

function CircuitDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["circuit", id],
    queryFn: () => api<Circuit>(`/api/circuits/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body circuit={q.data} />
}

/** A rate in kbps as "10 Gbps" - the shared speed formatter's long form. */
function rate(kbps: number | null): React.ReactNode {
  const text = fmtKbps(kbps, { long: true })
  return text ? <span className="num">{text}</span> : dash
}

function Body({ circuit: c }: { circuit: Circuit }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "terminations" | "documents" | "journal" | "history"
  >("overview")
  const nav = useNavigate()
  const { canDo, humanIds } = useMe()
  const [deleting, setDeleting] = useState<Circuit | null>(null)
  const [termDialog, setTermDialog] = useState<{
    termination: CircuitTermination | null
    side: CircuitTermSide
  } | null>(null)
  const [deletingTerm, setDeletingTerm] = useState<CircuitTermination | null>(
    null
  )
  const goBack = useCallback(() => nav({ to: "/circuits" }), [nav])
  const canEditTerms = canDo("circuit", "change")

  return (
    <DetailShell
      backTo="/circuits"
      backLabel="Circuits"
      title={<span className="font-mono">{c.cid}</span>}
      presence={{ type: "circuit", id: c.id }}
      edit={
        canDo("circuit", "change") && (
          <EditButton to="/circuits/$id/edit" params={{ id: c.id }} />
        )
      }
      remove={
        canDo("circuit", "delete") && (
          <DeleteButton onClick={() => setDeleting(c)} />
        )
      }
      hero={
        <DetailHero
          title={c.cid}
          mono
          badges={
            <>
              {humanIds && c.numid != null && (
                <span className="num font-mono text-sm text-muted-foreground">
                  #{c.numid}
                </span>
              )}
              <StatusBadge status={c.status} />
            </>
          }
          tags={
            c.tags.length > 0 && <TagList tags={c.tags} listTo="/circuits" />
          }
          description={c.description}
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        {
          value: "terminations",
          label: "Terminations",
          count: c.terminations.length,
        },
        { value: "documents", label: "Documents", count: c.document_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        <div className="space-y-6">
          <CircuitOverview circuit={c} />
          <ObjectSlaPanel objectType="api.circuit" objectId={c.id} />
        </div>
      </DetailTab>
      <DetailTab value="terminations">
        <div className="grid gap-6 lg:grid-cols-2">
          {(["A", "Z"] as const).map((side) => (
            <TerminationCard
              key={side}
              side={side}
              termination={
                c.terminations.find((t) => t.term_side === side) ?? null
              }
              canEdit={canEditTerms}
              onAdd={() => setTermDialog({ termination: null, side })}
              onEdit={(t) => setTermDialog({ termination: t, side })}
              onDelete={setDeletingTerm}
            />
          ))}
        </div>
      </DetailTab>
      <DetailTab value="documents">
        <ObjectDocuments objectType="api.circuit" objectId={c.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.circuit" objectId={c.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.circuit" objectId={c.id} />
      </DetailTab>

      <CircuitDeleteDialog
        item={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
      <CircuitTerminationDialog
        circuitId={c.id}
        termination={termDialog?.termination}
        presetSide={termDialog?.side}
        open={!!termDialog}
        onOpenChange={(o) => !o && setTermDialog(null)}
      />
      <TerminationDeleteDialog
        circuitId={c.id}
        termination={deletingTerm}
        onOpenChange={(o) => !o && setDeletingTerm(null)}
      />
    </DetailShell>
  )
}

/** The circuit's attributes grouped into labelled tables. */
function CircuitOverview({ circuit: c }: { circuit: Circuit }) {
  const circuitRows: KvRow[] = [
    {
      label: "Circuit ID",
      value: <span className="font-mono text-[13px]">{c.cid}</span>,
      copy: c.cid,
    },
    {
      label: "Provider",
      value: c.provider ? (
        <Link
          to="/providers/$id"
          params={{ id: c.provider.id }}
          className="link"
        >
          {c.provider.name}
        </Link>
      ) : (
        dash
      ),
    },
    {
      label: "Type",
      value: c.type ? (
        <ColorBadge name={c.type.name} color={c.type.color || undefined} />
      ) : (
        dash
      ),
    },
    { label: "Status", value: <StatusBadge status={c.status} /> },
  ]

  const serviceRows: KvRow[] = [
    {
      label: "Install date",
      value: c.install_date ? (
        <span className="num">{c.install_date}</span>
      ) : (
        dash
      ),
    },
    {
      label: "Termination date",
      value: c.termination_date ? (
        <span className="num">{c.termination_date}</span>
      ) : (
        dash
      ),
    },
    { label: "Commit rate", value: rate(c.commit_rate_kbps) },
  ]

  const notesRows: KvRow[] = [
    { label: "Description", value: c.description || dash },
    {
      label: "Comments",
      value: c.comments ? (
        <span className="whitespace-pre-wrap">{c.comments}</span>
      ) : (
        dash
      ),
    },
  ]

  return (
    <div className="space-y-6">
      <UpcomingMaintenancePanel objectType="circuit" objectId={c.id} />
      <div className="grid gap-6 lg:grid-cols-2">
        <KvCard title="Circuit" rows={circuitRows} />
        <CustomFieldValues
          model="circuit"
          values={c.custom_fields}
          layout="cards"
        />
        <KvCard title="Service" rows={serviceRows} />
        <KvCard title="Notes" rows={notesRows} />
      </div>
    </div>
  )
}

/** One side (A or Z) of the circuit - the endpoint and its cross-connect
 * details, or an empty state inviting the first termination. */
function TerminationCard({
  side,
  termination: t,
  canEdit,
  onAdd,
  onEdit,
  onDelete,
}: {
  side: CircuitTermSide
  termination: CircuitTermination | null
  canEdit: boolean
  onAdd: () => void
  onEdit: (t: CircuitTermination) => void
  onDelete: (t: CircuitTermination) => void
}) {
  if (!t) {
    return (
      <section>
        <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
          {side} side
        </h2>
        <EmptyState title="Not terminated.">
          {canEdit && (
            <Button
              size="sm"
              variant="outline"
              onClick={onAdd}
              className="mt-2"
            >
              <Plus className="h-3.5 w-3.5" /> Add termination
            </Button>
          )}
        </EmptyState>
      </section>
    )
  }

  const rows: KvRow[] = [
    {
      label: "Endpoint",
      value: t.site ? (
        <Link to="/sites/$id" params={{ id: t.site.id }} className="link">
          {t.site.name}
        </Link>
      ) : t.provider_network ? (
        <span>
          {t.provider_network.name}{" "}
          <span className="text-[11px] text-muted-foreground">
            provider network
          </span>
        </span>
      ) : (
        dash
      ),
    },
    t.vm_interface
      ? {
          // Handed straight to a VM's NIC (#432): nothing to cable.
          label: "VM interface",
          value: (
            <span>
              <Link
                to="/virtual-machines/$id"
                params={{ id: t.vm_interface.vm.id }}
                search={{ tab: "components" }}
                className="link"
              >
                {t.vm_interface.vm.name}
              </Link>{" "}
              <span className="text-[11px] text-muted-foreground">
                {t.vm_interface.name}
              </span>
            </span>
          ),
        }
      : {
          // The switch port the provider handoff is cabled to (#118). A circuit
          // end is joined to a port by a cable, so this row is where the cable
          // is made when there is none and where it is reached when there is.
          label: "Cabled to",
          value: t.connected_to ? (
            <span>
              <Link
                to={
                  t.connected_to.kind === "circuit_termination"
                    ? "/circuits/$id"
                    : "/devices/$id"
                }
                params={{ id: t.connected_to.device.id }}
                className="link"
              >
                {t.connected_to.device.name}
              </Link>{" "}
              <span className="text-[11px] text-muted-foreground">
                {t.connected_to.name}
              </span>
              {t.cable && (
                <>
                  {" · "}
                  <Link
                    to="/cables/$id"
                    params={{ id: t.cable.id }}
                    className="link text-[11px]"
                  >
                    cable
                  </Link>
                </>
              )}
            </span>
          ) : canEdit ? (
            <Button
              size="sm"
              variant="outline"
              className="h-6 px-2 text-xs"
              asChild
            >
              <Link
                to="/cables/new"
                search={{
                  a_kind: "circuit_termination",
                  a_id: t.id,
                  ret: hereUrl(),
                }}
              >
                <CableIcon className="h-3 w-3" /> Connect cable
              </Link>
            </Button>
          ) : (
            dash
          ),
        },
    { label: "Port speed", value: rate(t.port_speed_kbps) },
    { label: "Upstream speed", value: rate(t.upstream_speed_kbps) },
    {
      label: "Cross-connect",
      value: t.xconnect_id ? (
        <span className="font-mono text-[13px]">{t.xconnect_id}</span>
      ) : (
        dash
      ),
      copy: t.xconnect_id || undefined,
    },
    {
      label: "Patch panel / port",
      value: t.pp_info ? (
        <span className="font-mono text-[13px]">{t.pp_info}</span>
      ) : (
        dash
      ),
    },
    { label: "Description", value: t.description || dash },
  ]

  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[11px] font-semibold tracking-wide text-foreground uppercase">
          {side} side
        </h2>
        {canEdit && (
          <div className="flex items-center gap-1">
            <Button
              size="sm"
              variant="ghost"
              className="h-6 px-2 text-xs"
              onClick={() => onEdit(t)}
            >
              <Pencil className="h-3 w-3" /> Edit
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-6 px-2 text-xs text-destructive hover:text-destructive"
              onClick={() => onDelete(t)}
            >
              <Trash2 className="h-3 w-3" /> Delete
            </Button>
          </div>
        )}
      </div>
      <ScrollFrame className="rounded-lg border border-border">
        <Table>
          <TableBody>
            {rows.map((r, i) => (
              <TableRow
                key={r.label}
                className={i % 2 === 1 ? "bg-muted/30" : undefined}
              >
                <TableCell className="w-40 py-2 align-top text-xs text-muted-foreground">
                  {r.label}
                </TableCell>
                <TableCell className="py-2 text-[13px] text-foreground">
                  {r.value}
                </TableCell>
                <TableCell className="w-9 py-2 pr-2 text-right align-top">
                  {r.copy ? <CopyButton value={r.copy} /> : null}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </ScrollFrame>
    </section>
  )
}

function TerminationDeleteDialog({
  circuitId,
  termination,
  onOpenChange,
}: {
  circuitId: string
  termination: CircuitTermination | null
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () =>
      api<void>(`/api/circuit-terminations/${termination!.id}/`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      toast.success(`Deleted ${termination!.term_side} side termination`)
      qc.invalidateQueries({ queryKey: ["circuit", circuitId] })
      qc.invalidateQueries({ queryKey: ["circuits"] })
      onOpenChange(false)
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <AlertDialog open={!!termination} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            Delete the {termination?.term_side} side termination?
          </AlertDialogTitle>
          <AlertDialogDescription>This can't be undone.</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={m.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={m.isPending}
            onClick={(e) => {
              e.preventDefault()
              m.mutate()
            }}
          >
            {m.isPending ? "Deleting…" : "Delete"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
