import { useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { dayStart } from "@/lib/date-input"
import { addDays, useDateFormat } from "@/lib/datetime"
import { ownContact } from "@/lib/oncall"
import type { OnCallAbsence } from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import { dash } from "@/components/cells/dash"
import { ConfirmDialog } from "@/components/confirm-dialog"
import {
  FormCombobox,
  FormFooter,
  FormFromTo,
  FormRow,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { QueryError } from "@/components/query-error"
import { RowActions } from "@/components/row-actions"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import { TeamLink } from "./on-call-now"
import { OnCallPerson } from "./person"
import {
  onCallKey,
  useOnCallPeople,
  useOnCallTeams,
  useRefreshOnCall,
  useWhen,
} from "./use-oncall"

/** How far ahead the list looks, in days. */
const AHEAD = 365

/** Who is away now and later. Not there while nobody is. */
export function AwayList({ onEdit }: { onEdit: (a: OnCallAbsence) => void }) {
  const { today } = useDateFormat()
  const { canDo } = useMe()
  const when = useWhen()
  const refresh = useRefreshOnCall()
  const [removing, setRemoving] = useState<OnCallAbsence | null>(null)
  const q = useQuery({
    queryKey: onCallKey("absences", today),
    queryFn: () =>
      apiAll<OnCallAbsence>(
        `/api/oncall/absences/?from=${today}&to=${addDays(today, AHEAD)}`
      ),
    enabled: canDo("oncallabsence", "view"),
  })
  const remove = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/oncall/absences/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Time away deleted")
      setRemoving(null)
      void refresh()
    },
    onError: (e) => apiErrorToast(e),
  })
  if (q.isError) return <QueryError error={q.error} />
  const rows = [...(q.data?.results ?? [])].sort(
    (a, b) => Date.parse(a.start) - Date.parse(b.start)
  )
  if (rows.length === 0) return null
  return (
    <Section title="Time away" count={rows.length}>
      <SimpleTable
        data={rows}
        getRowKey={(a) => a.id}
        columns={[
          {
            id: "person",
            header: "Person",
            cell: (a) => <OnCallPerson contact={a.contact} />,
          },
          ...(rows.some((a) => a.team)
            ? [
                {
                  id: "team",
                  header: "Team",
                  cell: (a: OnCallAbsence) =>
                    a.team ? <TeamLink team={a.team} /> : "All teams",
                },
              ]
            : []),
          { id: "from", header: "From", cell: (a) => when(a.start) },
          { id: "to", header: "To", cell: (a) => when(a.end) },
          {
            id: "cover",
            header: "Cover",
            cell: (a) => (a.cover ? <OnCallPerson contact={a.cover} /> : dash),
          },
          {
            id: "note",
            header: "Note",
            flex: true,
            cell: (a) => (
              <span className="text-muted-foreground">{a.note || "-"}</span>
            ),
          },
          {
            id: "actions",
            header: "",
            align: "right",
            cell: (a) => (
              <RowActions
                onEdit={
                  canDo("oncallabsence", "change") ? () => onEdit(a) : undefined
                }
                onDelete={
                  canDo("oncallabsence", "delete")
                    ? () => setRemoving(a)
                    : undefined
                }
                edits="PATCH /api/oncall/absences/{}/"
                removes="DELETE /api/oncall/absences/{}/"
              />
            ),
          },
        ]}
      />
      <ConfirmDialog
        open={!!removing}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Delete time away of ${removing?.contact.name}?`}
        pending={remove.isPending}
        writes="DELETE /api/oncall/absences/{}/"
        onConfirm={() => removing && remove.mutate(removing.id)}
      />
    </Section>
  )
}

/** Add time away, or change it. */
export function AwayDialog({
  open,
  absence,
  onClose,
}: {
  open: boolean
  absence: OnCallAbsence | null
  onClose: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>
            {absence ? "Edit time away" : "Add time away"}
          </DialogTitle>
        </DialogHeader>
        <AwayForm absence={absence} onClose={onClose} />
      </DialogContent>
    </Dialog>
  )
}

function AwayForm({
  absence,
  onClose,
}: {
  absence: OnCallAbsence | null
  onClose: () => void
}) {
  const { today, settings } = useDateFormat()
  const { me } = useMe()
  const teams = useOnCallTeams()
  const own = useMemo(
    () =>
      absence ? null : ownContact(teams.data?.results ?? [], me.id ?? null),
    [absence, teams.data, me.id]
  )
  const [picked, setPicked] = useState<string | null | undefined>(
    absence?.contact.id
  )
  // Your own time away at first, when you are in a team.
  const contact = picked === undefined ? (own?.id ?? null) : picked
  const [cover, setCover] = useState(absence?.cover?.id ?? null)
  const [span, setSpan] = useState({
    start: absence?.start ?? dayStart(addDays(today, 1), settings.timezone),
    end: absence?.end ?? dayStart(addDays(today, 8), settings.timezone),
  })
  const [note, setNote] = useState(absence?.note ?? "")
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const known = useMemo(
    () => [absence?.contact, absence?.cover, own],
    [absence, own]
  )
  const people = useOnCallPeople(known)
  const refresh = useRefreshOnCall()

  const save = useMutation({
    mutationFn: async () => {
      const body = JSON.stringify({
        contact_id: contact && (await people.contactId(contact)),
        cover_id: cover && (await people.contactId(cover)),
        start: span.start,
        end: span.end,
        note: note.trim(),
      })
      return absence
        ? api(`/api/oncall/absences/${absence.id}/`, { method: "PATCH", body })
        : api("/api/oncall/absences/", { method: "POST", body })
    },
    onSuccess: () => {
      toast.success(absence ? "Time away saved" : "Time away added")
      void refresh()
      onClose()
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
  })

  const nobody = absence?.skip_next
    ? "The standby"
    : "Standby, else next in the rotation"
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        reset()
        save.mutate()
      }}
    >
      <FormCombobox
        label="Person"
        required
        value={contact}
        onChange={setPicked}
        options={people.options}
        tabs={people.tabs}
        placeholder="Select a person…"
        error={fieldErrors.contact_id}
      />
      <FormRow>
        <FormFromTo
          kind="datetime"
          required
          from={span.start}
          to={span.end}
          onChange={(start, end) => setSpan({ start, end })}
          fromError={fieldErrors.start}
          toError={fieldErrors.end}
        />
      </FormRow>
      <FormCombobox
        label="Cover"
        value={cover}
        onChange={setCover}
        options={people.options.filter(
          (o) => !contact || !people.same(o.value, contact)
        )}
        tabs={people.tabs}
        noneLabel={nobody}
        placeholder={nobody}
        error={fieldErrors.cover_id}
      />
      <FormText
        label="Note"
        hint="optional"
        value={note}
        onChange={setNote}
        error={fieldErrors.note}
      />
      <FormFooter
        onCancel={onClose}
        submitting={save.isPending}
        submitLabel={absence ? "Save" : "Add"}
        submittingLabel={absence ? "Saving…" : "Adding…"}
        disabled={!contact}
        writes="POST /api/oncall/absences/"
      />
    </form>
  )
}
