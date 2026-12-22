import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { PackageCheck, Send, Undo2, X } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { Delivery, DeliveryDetail, DeliveryItemRow } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { useEquipmentChanged } from "@/lib/site-equipment"
import { useUrlTab } from "@/lib/use-url-tab"
import { DeleteButton } from "@/components/action-ribbon"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { DateText } from "@/components/columns/support-contract-columns"
import { ConfirmDeliveryDialog } from "@/components/delivery-confirm-dialog"
import {
  ArrivalBadge,
  contentsText,
  DeliveryItemBadge,
  DeliveryStateBadge,
} from "@/components/delivery-bits"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmptyState } from "@/components/empty-state"
import {
  FormDate,
  FormFooter,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { StatusBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"

export const Route = createFileRoute("/deliveries/$id")({
  component: DeliveryPage,
})

function DeliveryPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["delivery", id],
    queryFn: () => api<DeliveryDetail>(`/api/deliveries/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body d={q.data} />
}

type Tab = "overview" | "journal" | "history"
type Dlg = "confirm" | "decline" | "cancel" | "edit" | null

function Body({ d }: { d: DeliveryDetail }) {
  const [tab, setTab] = useUrlTab<Tab>("overview")
  const [dialog, setDialog] = useState<Dlg>(null)
  const nav = useNavigate()
  const qc = useQueryClient()
  const changed = useEquipmentChanged()
  const refresh = () => {
    changed()
    void qc.invalidateQueries({ queryKey: ["delivery", d.id] })
    void qc.invalidateQueries({ queryKey: ["deliveries"] })
    void qc.invalidateQueries({ queryKey: ["delivery-card"] })
  }
  const send = useMutation({
    mutationFn: () =>
      api(`/api/deliveries/${d.id}/send/`, { method: "POST", body: "{}" }),
    onSuccess: () => {
      toast.success(`Sent to ${d.to_name}`)
      refresh()
    },
    onError: (e) => apiErrorToast(e, "Couldn't send."),
  })
  const remove = useMutation({
    mutationFn: () => api(`/api/deliveries/${d.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["deliveries"] })
      void nav({ to: "/deliveries" })
    },
    onError: (e) => apiErrorToast(e, "Couldn't delete."),
  })
  const open = d.items.filter((i) =>
    ["pending", "missing", "damaged"].includes(i.state)
  )

  return (
    <DetailShell
      backTo="/deliveries"
      backLabel="Deliveries"
      title={d.display}
      presence={{ type: "delivery", id: d.id }}
      add={
        d.can.confirm &&
        open.some((i) => i.can_change) && (
          <Button
            writes="POST /api/deliveries/{}/confirm/"
            size="sm"
            onClick={() => setDialog("confirm")}
          >
            <PackageCheck className="h-3.5 w-3.5" /> Confirm delivery
          </Button>
        )
      }
      actions={
        <>
          {d.can.send && (
            <Button
              writes="POST /api/deliveries/{}/send/"
              size="sm"
              variant="outline"
              disabled={send.isPending}
              onClick={() => send.mutate()}
            >
              <Send className="h-3.5 w-3.5" />
              {send.isPending ? "Sending…" : "Send"}
            </Button>
          )}
          {d.can.edit && (
            <Button
              writes="POST /api/deliveries/{}/confirm/"
              size="sm"
              variant="outline"
              onClick={() => setDialog("edit")}
            >
              Edit
            </Button>
          )}
          {d.can.decline && (
            <Button
              writes="POST /api/deliveries/{}/confirm/"
              size="sm"
              variant="outline"
              onClick={() => setDialog("decline")}
            >
              <Undo2 className="h-3.5 w-3.5" /> Decline
            </Button>
          )}
          {d.can.cancel && (
            <Button
              writes="POST /api/deliveries/{}/confirm/"
              size="sm"
              variant="outline"
              onClick={() => setDialog("cancel")}
            >
              <X className="h-3.5 w-3.5" /> Cancel delivery
            </Button>
          )}
        </>
      }
      remove={
        d.can.delete && (
          <DeleteButton
            onClick={() => {
              if (window.confirm(`Delete ${d.display}?`)) remove.mutate()
            }}
          />
        )
      }
      hero={
        <DetailHero
          title={d.display}
          badges={
            <>
              <DeliveryStateBadge state={d.state} declined={d.declined} />
              <ArrivalBadge arrival={d.arrival} />
            </>
          }
          subtitle={`${d.from_name} to ${d.to_name}`}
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
        <Overview d={d} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="deliveries.delivery" objectId={d.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="deliveries.delivery" objectId={d.id} />
      </DetailTab>

      {dialog === "confirm" && (
        <ConfirmDeliveryDialog
          delivery={d}
          rows={open.filter((i) => i.can_change)}
          onClose={() => setDialog(null)}
          onDone={() => {
            setDialog(null)
            refresh()
          }}
        />
      )}
      {(dialog === "decline" || dialog === "cancel") && (
        <PutBackDialog
          d={d}
          decline={dialog === "decline"}
          onClose={() => setDialog(null)}
          onDone={() => {
            setDialog(null)
            refresh()
          }}
        />
      )}
      {dialog === "edit" && (
        <EditDialog
          d={d}
          onClose={() => setDialog(null)}
          onDone={() => {
            setDialog(null)
            refresh()
          }}
        />
      )}
    </DetailShell>
  )
}

function Overview({ d }: { d: DeliveryDetail }) {
  const { formatDateTime } = useDateFormat()
  const site = (s: Delivery["origin"], fallback: string) =>
    s?.id ? (
      <Link to="/sites/$id" params={{ id: s.id }} className="link">
        {s.name}
      </Link>
    ) : (
      s?.name || fallback || dash
    )
  const rows: KvRow[] = [
    { label: "From", value: site(d.origin, d.supplier) },
    { label: "To", value: site(d.destination, "") },
    { label: "Expected", value: <DateText value={d.expected_on} /> },
    { label: "Carrier", value: d.carrier || dash },
    {
      label: "Tracking",
      value: d.tracking ? <Tracking value={d.tracking} /> : dash,
      copy: d.tracking || undefined,
    },
    { label: "Responsible", value: d.responsible?.display_name || dash },
  ]
  const trail: KvRow[] = [
    {
      label: "Sent",
      value: d.sent_at
        ? `${formatDateTime(d.sent_at)}${d.sent_by ? ` by ${d.sent_by.display_name}` : ""}`
        : dash,
    },
    ...(d.closed_at
      ? [
          {
            label: d.declined
              ? "Declined"
              : d.state === "cancelled"
                ? "Cancelled"
                : "Closed",
            value: `${formatDateTime(d.closed_at)}${d.closed_by ? ` by ${d.closed_by.display_name}` : ""}`,
          },
        ]
      : []),
    ...(d.reason ? [{ label: "Reason", value: d.reason }] : []),
  ]
  return (
    <div className="grid gap-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <KvCard title="Delivery" rows={rows} />
        <div className="grid content-start gap-4">
          <KvCard title="Trail" rows={trail} />
          {d.note && (
            <section>
              <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
                Message
              </h2>
              <p className="rounded-lg border border-border bg-card px-3 py-2 text-sm whitespace-pre-wrap">
                {d.note}
              </p>
            </section>
          )}
        </div>
      </div>
      <section>
        <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
          {contentsText(d.counts.devices, d.counts.parts)}
        </h2>
        <ContentsTable items={d.items} />
        {d.hidden > 0 && (
          <p className="mt-2 text-xs text-muted-foreground">
            {d.hidden} more you may not view
          </p>
        )}
      </section>
    </div>
  )
}

/** A link when the tracking is one, else the number. */
function Tracking({ value }: { value: string }) {
  if (/^https?:\/\//i.test(value))
    return (
      <a
        href={value}
        target="_blank"
        rel="noopener noreferrer"
        className="link break-all"
      >
        {value}
      </a>
    )
  return <span className="font-mono text-[13px]">{value}</span>
}

export function ContentsTable({ items }: { items: DeliveryItemRow[] }) {
  if (!items.length) return <EmptyState title="Nothing in it you may view." />
  return (
    <SimpleTable
      data={items}
      getRowKey={(r) => r.id}
      columns={[
        {
          id: "name",
          header: "Name",
          flex: true,
          cell: (r) =>
            r.object_id && r.kind === "device" ? (
              <Link
                to="/devices/$id"
                params={{ id: r.object_id }}
                className="link font-medium"
              >
                {r.name}
              </Link>
            ) : r.object_id ? (
              <Link
                to="/inventory"
                search={{ q: r.serial_number || r.name }}
                className="link font-medium"
              >
                {r.name}
              </Link>
            ) : (
              <span className="font-medium">{r.name}</span>
            ),
        },
        {
          id: "kind",
          header: "Kind",
          cell: (r) => (
            <span className="text-xs">
              {r.kind === "device" ? "Device" : "Part"}
            </span>
          ),
        },
        {
          id: "type",
          header: "Type",
          cell: (r) => <span className="text-xs">{r.type || dash}</span>,
        },
        {
          id: "serial",
          header: "Serial",
          cell: (r) => (
            <span className="font-mono text-xs">{r.serial_number || dash}</span>
          ),
        },
        {
          id: "status",
          header: "Status",
          cell: (r) => (r.status ? <StatusBadge status={r.status} /> : dash),
        },
        {
          id: "state",
          header: "Delivery",
          cell: (r) => (
            <span className="inline-flex items-center gap-2">
              <DeliveryItemBadge state={r.state} />
              {r.note && (
                <span className="text-xs text-muted-foreground">{r.note}</span>
              )}
            </span>
          ),
        },
      ]}
    />
  )
}

/** Cancel (sender) or decline (destination): everything open goes back. */
function PutBackDialog({
  d,
  decline,
  onClose,
  onDone,
}: {
  d: DeliveryDetail
  decline: boolean
  onClose: () => void
  onDone: () => void
}) {
  const [reason, setReason] = useState("")
  const verb = decline ? "decline" : "cancel"
  const preview = useQuery({
    queryKey: ["delivery-putback", d.id, verb],
    queryFn: () =>
      api<{
        rows: { id: string; name: string | null; kept: string[] }[]
        count: number
      }>(`/api/deliveries/${d.id}/${verb}/`, {
        method: "POST",
        body: JSON.stringify({ dry_run: true }),
      }),
    enabled: d.state !== "preparing",
    retry: false,
  })
  const run = useMutation({
    mutationFn: () =>
      api(`/api/deliveries/${d.id}/${verb}/`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }),
    onSuccess: () => {
      toast.success(decline ? "Declined" : "Cancelled")
      onDone()
    },
    onError: (e) => apiErrorToast(e),
  })
  const kept = preview.data?.rows ?? []
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>
            {decline ? "Decline delivery" : "Cancel delivery"}
          </DialogTitle>
          <DialogDescription>
            {d.state === "preparing" ? d.display : `Back to ${d.from_name}`}
          </DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            run.mutate()
          }}
        >
          <FormTextarea label="Reason" value={reason} onChange={setReason} />
          {preview.isLoading && <Loading />}
          {kept.length > 0 && (
            <div className="grid gap-1 text-xs">
              {kept.map((r) => (
                <span key={r.id}>
                  <span className="font-medium">{r.name ?? "Hidden"}</span>
                  {": "}
                  <span className="text-muted-foreground">
                    {r.kept.join(" ")}
                  </span>
                </span>
              ))}
            </div>
          )}
          <FormFooter
            writes="POST /api/deliveries/{}/{}/"
            onCancel={onClose}
            cancelLabel="Back"
            submitting={run.isPending}
            submitLabel={decline ? "Decline" : "Cancel delivery"}
            submittingLabel={decline ? "Declining…" : "Cancelling…"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Date, carrier, tracking and message. */
function EditDialog({
  d,
  onClose,
  onDone,
}: {
  d: DeliveryDetail
  onClose: () => void
  onDone: () => void
}) {
  const [expected, setExpected] = useState(d.expected_on ?? "")
  const [carrier, setCarrier] = useState(d.carrier)
  const [tracking, setTracking] = useState(d.tracking)
  const [note, setNote] = useState(d.note)
  const { fieldErrors, handleApiError } = useFieldErrors()
  const save = useMutation({
    mutationFn: () =>
      api(`/api/deliveries/${d.id}/`, {
        method: "PATCH",
        body: JSON.stringify({
          expected_on: expected || null,
          carrier,
          tracking,
          note,
        }),
      }),
    onSuccess: () => {
      toast.success("Saved")
      onDone()
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>Edit delivery</DialogTitle>
          <DialogDescription>{d.display}</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <div className="grid grid-cols-2 gap-3">
            <FormDate
              label="Expected on"
              value={expected}
              onChange={setExpected}
              error={fieldErrors.expected_on}
            />
            <FormText
              label="Carrier"
              value={carrier}
              onChange={setCarrier}
              error={fieldErrors.carrier}
            />
          </div>
          <FormText
            label="Tracking"
            value={tracking}
            onChange={setTracking}
            placeholder="Number or link"
            error={fieldErrors.tracking}
          />
          <FormTextarea
            label="Message"
            value={note}
            onChange={setNote}
            error={fieldErrors.note}
          />
          <FormFooter
            writes="PATCH /api/deliveries/{}/"
            onCancel={onClose}
            submitting={save.isPending}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
