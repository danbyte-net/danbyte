import { useMemo, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { OnCallShift, OnCallTeamMini, ShiftDraft } from "@/lib/oncall"
import {
  FormCombobox,
  FormFooter,
  FormFromTo,
  FormRow,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { onCallKey, useOnCallPeople, useRefreshOnCall } from "./use-oncall"

/** Add a shift, cover a turn or fill a gap, or change a shift: `draft.id`. */
export function ShiftDialog({
  draft,
  teams,
  onClose,
}: {
  draft: ShiftDraft | null
  teams: readonly OnCallTeamMini[]
  onClose: () => void
}) {
  return (
    <Dialog open={!!draft} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>
            {draft?.id ? "Edit shift" : draft?.is_cover ? "Cover" : "Add shift"}
          </DialogTitle>
        </DialogHeader>
        {draft && (
          <ShiftForm
            // A form of its own for each draft.
            key={`${draft.id ?? "new"}|${draft.team_id}|${draft.start}`}
            draft={draft}
            teams={teams}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

/** The same for a shift known by its id. */
export function EditShiftDialog({
  id,
  teams,
  onClose,
}: {
  id: string | null
  teams: readonly OnCallTeamMini[]
  onClose: () => void
}) {
  const q = useQuery({
    queryKey: onCallKey("shift", id ?? ""),
    queryFn: () => api<OnCallShift>(`/api/oncall/shifts/${id}/`),
    enabled: !!id,
  })
  return (
    <Dialog open={!!id} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>Edit shift</DialogTitle>
        </DialogHeader>
        {q.isError ? (
          <QueryError error={q.error} />
        ) : q.data ? (
          <ShiftForm shift={q.data} teams={teams} onClose={onClose} />
        ) : (
          <Loading />
        )}
      </DialogContent>
    </Dialog>
  )
}

function ShiftForm({
  draft,
  shift,
  teams,
  onClose,
}: {
  draft?: ShiftDraft
  shift?: OnCallShift
  teams: readonly OnCallTeamMini[]
  onClose: () => void
}) {
  const from: ShiftDraft = shift
    ? { ...shift, contact_id: shift.contact.id }
    : draft!
  const [team, setTeam] = useState(from.team_id)
  const [contact, setContact] = useState(from.contact_id)
  const [span, setSpan] = useState({ start: from.start, end: from.end })
  const [note, setNote] = useState(from.note)
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const known = useMemo(() => [shift?.contact], [shift])
  const people = useOnCallPeople(known)
  const refresh = useRefreshOnCall()

  const save = useMutation({
    mutationFn: async () => {
      const body = JSON.stringify({
        team_id: team,
        contact_id: contact && (await people.contactId(contact)),
        start: span.start,
        end: span.end,
        is_cover: from.is_cover,
        note: note.trim(),
      })
      return shift
        ? api(`/api/oncall/shifts/${shift.id}/`, { method: "PATCH", body })
        : api("/api/oncall/shifts/", { method: "POST", body })
    },
    onSuccess: () => {
      toast.success(shift ? "Shift saved" : "Shift added")
      void refresh()
      onClose()
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
  })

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
        label="Team"
        required
        value={team}
        onChange={setTeam}
        options={teams.map((t) => ({
          value: t.id,
          label: t.name,
          color: t.color,
          badge: true,
        }))}
        placeholder="Select a team…"
        error={fieldErrors.team_id}
      />
      <FormCombobox
        label="Person"
        required
        value={contact}
        onChange={setContact}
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
        submitLabel={shift ? "Save" : "Add"}
        submittingLabel={shift ? "Saving…" : "Adding…"}
        disabled={!team || !contact}
        writes="POST /api/oncall/shifts/"
      />
    </form>
  )
}
