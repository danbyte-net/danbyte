import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Trash2 } from "lucide-react"

import { api } from "@/lib/api"
import type { DeliveryActivity } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { TimeCell } from "@/components/cells/time-ago"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { FormTextarea } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { UserName } from "@/components/user-avatar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { Textarea } from "@/components/ui/textarea"

// What happened to a delivery, latest first, in the look of a change set's
// steps (docs/features/deliveries.md#activity).

type Variant = "secondary" | "warning" | "success" | "destructive" | "outline"

const VARIANT: Record<DeliveryActivity["kind"], Variant> = {
  made: "outline",
  sent: "secondary",
  changed: "secondary",
  confirmed: "success",
  removed: "outline",
  declined: "destructive",
  cancelled: "outline",
  closed: "outline",
  late: "destructive",
  told: "outline",
  note: "outline",
}

function variantOf(a: DeliveryActivity): Variant {
  const bad = /\b(missing|damaged)\b/
  if (a.kind === "confirmed" && bad.test(a.text)) return "warning"
  return a.failed ? "warning" : VARIANT[a.kind]
}

const opens = (a: DeliveryActivity) =>
  a.told.length > 1 || a.rows.length > 1 || (a.rows.length > 0 && a.hidden > 0)

function Changes({ a }: { a: DeliveryActivity }) {
  const { formatDate } = useDateFormat()
  const show = (field: string, v: string) =>
    v ? (field === "expected_on" ? formatDate(v) : v) : "empty"
  return a.changes.map((c) => (
    <span key={c.field}>
      <span className="text-muted-foreground">{c.label}: </span>
      {show(c.field, c.from)} → {show(c.field, c.to)}
    </span>
  ))
}

function Details({ a }: { a: DeliveryActivity }) {
  const { formatDate } = useDateFormat()
  const address = a.told.length === 1 ? a.told[0].address : ""
  return (
    <span className="grid gap-0.5 whitespace-normal">
      {a.text && (
        <span>
          {a.text}
          {address && <span className="text-muted-foreground"> {address}</span>}
        </span>
      )}
      {a.due && <span>Expected on {formatDate(a.due)}</span>}
      <Changes a={a} />
      {a.comment && (
        <span
          className={
            a.kind === "note"
              ? "whitespace-pre-wrap"
              : "whitespace-pre-wrap text-muted-foreground"
          }
        >
          {a.comment}
        </span>
      )}
    </span>
  )
}

/** The rows or the people behind one line. */
function Behind({ a }: { a: DeliveryActivity }) {
  if (a.told.length)
    return (
      <ul className="grid gap-1.5 text-[13px]">
        {a.told.map((t, i) => (
          <li key={i} className="flex flex-wrap items-center gap-x-3">
            {t.person ? (
              <UserName name={t.name} avatar={t.person.avatar} />
            ) : (
              <span>{t.name}</span>
            )}
            {t.address && (
              <span className="text-muted-foreground">{t.address}</span>
            )}
            <span
              className={
                t.mail === "failed"
                  ? "text-destructive"
                  : "text-muted-foreground"
              }
            >
              {[t.bell ? "Bell" : "", t.mail_label].filter(Boolean).join(" · ")}
            </span>
          </li>
        ))}
      </ul>
    )
  return (
    <ul className="grid gap-1.5 text-[13px]">
      {a.rows.map((r, i) => (
        <li key={i} className="flex flex-wrap items-center gap-x-3">
          {r.object_id && r.kind === "device" ? (
            <Link
              to="/devices/$id"
              params={{ id: r.object_id }}
              className="link font-medium"
            >
              {r.name}
            </Link>
          ) : (
            <span className="font-medium">{r.name}</span>
          )}
          <span className="text-muted-foreground">
            {[r.state === "added" ? "added" : r.outcome, r.note]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </li>
      ))}
      {a.hidden > 0 && (
        <li className="text-muted-foreground">
          {a.hidden} more you may not view
        </li>
      )}
    </ul>
  )
}

export function DeliveryActivityList({ id }: { id: string }) {
  const qc = useQueryClient()
  const key = ["delivery-activity", id]
  const refresh = () => qc.invalidateQueries({ queryKey: key })
  const q = useQuery({
    queryKey: key,
    queryFn: () =>
      api<{ results: DeliveryActivity[] }>(`/api/deliveries/${id}/activity/`),
    // Who was told is known only after the mails went out.
    refetchInterval: 30_000,
  })
  const [editing, setEditing] = useState<DeliveryActivity | null>(null)
  const [deleting, setDeleting] = useState<DeliveryActivity | null>(null)
  const remove = useMutation({
    mutationFn: (a: DeliveryActivity) =>
      api(`/api/journal/${a.note?.id}/`, { method: "DELETE" }),
    onSuccess: () => {
      setDeleting(null)
      void refresh()
    },
    onError: (e) => apiErrorToast(e),
  })
  const rows = q.data?.results ?? []

  const columns: SimpleColumn<DeliveryActivity>[] = [
    { id: "at", header: "When", cell: (a) => <TimeCell iso={a.at} /> },
    {
      id: "what",
      header: "What",
      cell: (a) => <Badge variant={variantOf(a)}>{a.label}</Badge>,
    },
    {
      id: "by",
      header: "By",
      cell: (a) =>
        a.by ? (
          <UserName name={a.by.display_name} avatar={a.by.avatar} />
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "details",
      header: "Details",
      flex: true,
      cell: (a) => <Details a={a} />,
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (a) =>
        a.note?.can_edit && (
          <span className="flex justify-end">
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7 text-muted-foreground"
              aria-label="Edit note"
              writes="PATCH /api/journal/{}/"
              onClick={() => setEditing(a)}
            >
              <Pencil className="h-3.5 w-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7 text-muted-foreground"
              aria-label="Delete note"
              writes="DELETE /api/journal/{}/"
              onClick={() => setDeleting(a)}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </span>
        ),
    },
  ]

  return (
    <section>
      <h2 className="mb-2 text-[11px] font-semibold tracking-wide text-foreground uppercase">
        Activity
      </h2>
      <AddNote id={id} onAdded={refresh} />
      {q.isError ? (
        <QueryError error={q.error} />
      ) : q.isLoading ? (
        <Loading />
      ) : (
        <SimpleTable
          columns={columns}
          data={rows}
          getRowKey={(a) => a.id}
          empty="Nothing yet."
          canExpand={opens}
          renderExpanded={(a) => <Behind a={a} />}
        />
      )}
      {editing && (
        <NoteDialog
          note={editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            void refresh()
          }}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title="Delete this note?"
        description={deleting?.comment}
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </section>
  )
}

function AddNote({ id, onAdded }: { id: string; onAdded: () => void }) {
  const [text, setText] = useState("")
  const add = useMutation({
    mutationFn: () =>
      api("/api/journal/", {
        method: "POST",
        body: JSON.stringify({
          object_type: "deliveries.delivery",
          object_id: id,
          kind: "info",
          comments: text.trim(),
        }),
      }),
    onSuccess: () => {
      setText("")
      onAdded()
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <OutsideSet what="Notes" className="block">
      {(blocked) => (
        <form
          className="mb-3 flex items-start gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (text.trim() && !add.isPending) add.mutate()
          }}
        >
          <Textarea
            aria-label="Note"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Write a note"
            rows={1}
            disabled={blocked}
            className="min-h-9 flex-1 resize-y"
          />
          <Button
            writes="POST /api/journal/"
            type="submit"
            variant="outline"
            disabled={blocked || !text.trim() || add.isPending}
          >
            {add.isPending ? "Adding…" : "Add note"}
          </Button>
        </form>
      )}
    </OutsideSet>
  )
}

function NoteDialog({
  note,
  onClose,
  onSaved,
}: {
  note: DeliveryActivity
  onClose: () => void
  onSaved: () => void
}) {
  const [text, setText] = useState(note.comment)
  const save = useMutation({
    mutationFn: () =>
      api(`/api/journal/${note.note?.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ comments: text.trim() }),
      }),
    onSuccess: onSaved,
    onError: (e) => apiErrorToast(e),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && !save.isPending && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Edit note</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            if (text.trim() && !save.isPending) save.mutate()
          }}
        >
          <FormTextarea label="Note" value={text} onChange={setText} rows={4} />
          <div className="mt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={onClose}
              disabled={save.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={!text.trim() || save.isPending}>
              {save.isPending ? "Saving…" : "Save"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
