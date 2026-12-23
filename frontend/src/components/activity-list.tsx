import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { Pencil, Trash2 } from "lucide-react"

import type { ActivityLine } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { TimeCell } from "@/components/cells/time-ago"
import { ConfirmDialog } from "@/components/confirm-dialog"
import {
  MentionTextarea,
  renderWithMentions,
} from "@/components/mention-textarea"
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

// What happened to something and what people wrote about it, latest first: a
// delivery's activity and a change set's. Each says what its lines look like;
// the table, who was told and the words people may change are here.

export type ActivityVariant =
  "info" | "secondary" | "warning" | "success" | "destructive" | "outline"

/** A small heading over a part of a page. */
export function PartTitle({ children }: { children: React.ReactNode }) {
  return (
    <h2 className="text-[11px] font-semibold tracking-wide text-foreground uppercase">
      {children}
    </h2>
  )
}

function Details<T extends ActivityLine>({
  a,
  before,
  value,
}: {
  a: T
  before?: React.ReactNode
  value?: (field: string, v: string) => string
}) {
  const address = a.told.length === 1 ? a.told[0].address : ""
  const show = (field: string, v: string) =>
    v ? (value ? value(field, v) : v) : "empty"
  return (
    <span className="grid gap-0.5 whitespace-normal">
      {a.text && (
        <span>
          {a.text}
          {address && <span className="text-muted-foreground"> {address}</span>}
        </span>
      )}
      {before}
      {a.changes.map((c) => (
        <span key={c.field}>
          {c.short === false ? (
            `${c.label} changed`
          ) : (
            <>
              <span className="text-muted-foreground">{c.label}: </span>
              {show(c.field, c.from)} → {show(c.field, c.to)}
            </>
          )}
        </span>
      ))}
      {a.comment && (
        <span
          className={
            a.note
              ? "whitespace-pre-wrap"
              : "whitespace-pre-wrap text-muted-foreground"
          }
        >
          {a.note ? renderWithMentions(a.comment) : a.comment}
          {a.note?.edited_at && (
            <span className="text-muted-foreground"> (edited)</span>
          )}
        </span>
      )}
    </span>
  )
}

/** Everybody told, by bell and by mail. */
export function Told({ told }: { told: ActivityLine["told"] }) {
  return (
    <ul className="grid gap-1.5 text-[13px]">
      {told.map((t, i) => (
        <li key={i} className="flex flex-wrap items-center gap-x-3">
          {t.person ? (
            <UserName name={t.name} avatar={t.person.avatar} id={t.person.id} />
          ) : (
            <span>{t.name}</span>
          )}
          {t.address && (
            <span className="text-muted-foreground">{t.address}</span>
          )}
          <span
            className={
              t.mail === "failed" ? "text-destructive" : "text-muted-foreground"
            }
          >
            {[t.bell ? "Bell" : "", t.mail_label].filter(Boolean).join(" · ")}
          </span>
        </li>
      ))}
    </ul>
  )
}

export function ActivityList<T extends ActivityLine>({
  lines,
  variantOf,
  word,
  people,
  before,
  value,
  rows,
  writes,
  onEdit,
  onDelete,
}: {
  lines: T[]
  variantOf: (a: T) => ActivityVariant
  /** What people write here: "note", "comment". */
  word: string
  /** Where the people one can @mention are listed. */
  people?: string
  /** Of one kind of line, before what somebody wrote. */
  before?: (a: T) => React.ReactNode
  /** A changed value in the reader's way: a date. */
  value?: (field: string, v: string) => string
  /** What a line opens to besides who was told, or nothing. */
  rows?: (a: T) => React.ReactNode
  writes?: { edit: string; delete: string }
  onEdit: (a: T, text: string) => Promise<unknown>
  onDelete: (a: T) => Promise<unknown>
}) {
  const [editing, setEditing] = useState<T | null>(null)
  const [deleting, setDeleting] = useState<T | null>(null)
  const remove = useMutation({
    mutationFn: onDelete,
    onSuccess: () => setDeleting(null),
    onError: (e) => apiErrorToast(e),
  })
  const mine = lines.some((a) => a.note?.can_edit)
  const columns: SimpleColumn<T>[] = [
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
          <UserName
            name={a.by.display_name}
            avatar={a.by.avatar}
            id={a.by.id}
          />
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "details",
      header: "Details",
      flex: true,
      cell: (a) => <Details a={a} before={before?.(a)} value={value} />,
    },
    ...(mine
      ? [
          {
            id: "actions",
            header: "",
            align: "right" as const,
            cell: (a: T) =>
              a.note?.can_edit && (
                <span
                  className="flex justify-end"
                  onClick={(e) => e.stopPropagation()}
                >
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-muted-foreground"
                    aria-label={`Edit ${word}`}
                    writes={writes?.edit}
                    onClick={() => setEditing(a)}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-muted-foreground"
                    aria-label={`Delete ${word}`}
                    writes={writes?.delete}
                    onClick={() => setDeleting(a)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </span>
              ),
          },
        ]
      : []),
  ]
  return (
    <>
      <SimpleTable
        columns={columns}
        data={lines}
        getRowKey={(a) => a.id}
        empty="Nothing yet."
        // One recipient is on the line already, but not under what they were
        // told of: a comment.
        canExpand={(a) =>
          a.told.length > 1 || (!!a.note && a.told.length > 0) || !!rows?.(a)
        }
        renderExpanded={(a) =>
          a.told.length ? <Told told={a.told} /> : rows?.(a)
        }
      />
      {editing && (
        <WordsDialog
          title={`Edit ${word}`}
          label={word[0].toUpperCase() + word.slice(1)}
          text={editing.comment}
          people={people}
          button="Save"
          busy="Saving…"
          onSend={(text) => onEdit(editing, text)}
          onClose={() => setEditing(null)}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete this ${word}?`}
        description={deleting?.comment}
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
    </>
  )
}

/** The box over the list. `onSend` refuses by throwing; the text stays. */
export function WriteBox({
  label,
  placeholder,
  button,
  people,
  writes,
  disabled = false,
  onSend,
}: {
  label: string
  placeholder: string
  button: string
  people?: string
  writes?: string
  disabled?: boolean
  onSend: (text: string) => Promise<unknown>
}) {
  const [text, setText] = useState("")
  const send = useMutation({
    mutationFn: () => onSend(text.trim()),
    onSuccess: () => setText(""),
    onError: (e) => apiErrorToast(e),
  })
  return (
    <form
      className="mb-3 flex items-start gap-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (text.trim() && !send.isPending) send.mutate()
      }}
    >
      <MentionTextarea
        aria-label={label}
        value={text}
        onChange={setText}
        people={people}
        placeholder={placeholder}
        rows={1}
        disabled={disabled}
        className="min-h-9 resize-y"
      />
      <Button
        writes={writes}
        type="submit"
        variant="outline"
        disabled={disabled || !text.trim() || send.isPending}
      >
        {send.isPending ? "Adding…" : button}
      </Button>
    </form>
  )
}

/** The same words in a dialog: to change them, or about one thing. */
export function WordsDialog({
  title,
  label,
  text: had = "",
  people,
  button,
  busy,
  onSend,
  onClose,
}: {
  title: string
  label: string
  text?: string
  people?: string
  button: string
  busy: string
  onSend: (text: string) => Promise<unknown>
  onClose: () => void
}) {
  const [text, setText] = useState(had)
  const send = useMutation({
    mutationFn: () => onSend(text.trim()),
    onSuccess: onClose,
    onError: (e) => apiErrorToast(e),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && !send.isPending && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            if (text.trim() && !send.isPending) send.mutate()
          }}
        >
          <MentionTextarea
            aria-label={label}
            value={text}
            onChange={setText}
            people={people}
            rows={4}
            autoFocus
          />
          <div className="mt-2 flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={onClose}
              disabled={send.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={!text.trim() || send.isPending}>
              {send.isPending ? busy : button}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
