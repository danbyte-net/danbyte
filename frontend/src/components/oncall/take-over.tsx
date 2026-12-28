import { useMemo, useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import type { OnCallNowTeam } from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import {
  FormCombobox,
  FormDateTime,
  FormFooter,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { OwnTurnButton } from "./own-turn"
import { useOnCallPeople, useRefreshOnCall } from "./use-oncall"

type NowTeam = Pick<
  OnCallNowTeam,
  | "id"
  | "name"
  | "state"
  | "contact"
  | "end"
  | "next"
  | "cover"
  | "can_take_over"
  | "can_give_back"
  | "can_hand_over"
  | "can_step_away"
>

/** Take over from the person on call, hand your own turn to somebody, or give
 * it back. Nothing for who may do neither. */
export function TakeOverButtons({ team }: { team: NowTeam }) {
  const { me } = useMe()
  const refresh = useRefreshOnCall()
  const [open, setOpen] = useState(false)
  const back = useMutation({
    mutationFn: () =>
      api<NowTeam>(`/api/oncall/teams/${team.id}/give-back/`, {
        method: "POST",
      }),
    onSuccess: (now) =>
      toast.success(
        now.state === "on" && now.contact
          ? `${now.contact.name} is on call now`
          : "The take-over is ended"
      ),
    onError: (e) => apiErrorToast(e),
    onSettled: () => void refresh(),
  })
  if (
    !team.can_take_over &&
    !team.can_give_back &&
    !team.can_hand_over &&
    !team.can_step_away
  )
    return null
  const mine =
    team.state === "on" && me.id != null && team.contact?.user_id === me.id
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5">
      {team.can_give_back && (
        <Button
          size="xs"
          variant="outline"
          disabled={back.isPending}
          writes="POST /api/oncall/teams/{}/give-back/"
          onClick={() => back.mutate()}
        >
          {back.isPending ? "Giving back…" : "Give back"}
        </Button>
      )}
      {(team.can_step_away || team.can_hand_over) && (
        <OwnTurnButton
          team={team}
          canStepAway={!!team.can_step_away}
          handOver={
            team.can_take_over
              ? (onClose) => <TakeOverForm team={team} mine onClose={onClose} />
              : undefined
          }
        />
      )}
      {team.can_take_over && !team.can_step_away && (
        <Button
          size="xs"
          variant="outline"
          writes="POST /api/oncall/teams/{}/take-over/"
          onClick={() => setOpen(true)}
        >
          {mine ? "Hand over" : "Take over"}
        </Button>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="md">
          <DialogHeader>
            <DialogTitle>
              {mine
                ? `Hand over ${team.name}`
                : team.state === "on" && team.contact
                  ? `Take over from ${team.contact.name}`
                  : `Take over ${team.name}`}
            </DialogTitle>
          </DialogHeader>
          <TakeOverForm
            team={team}
            mine={mine}
            onClose={() => setOpen(false)}
          />
        </DialogContent>
      </Dialog>
    </span>
  )
}

function TakeOverForm({
  team,
  mine,
  onClose,
}: {
  team: NowTeam
  mine: boolean
  onClose: () => void
}) {
  const { me, canDo } = useMe()
  // Who may not change the team takes over themselves; the server decides.
  const anybody = canDo("oncallteam", "change")
  const people = useOnCallPeople(useMemo(() => [], []))
  const refresh = useRefreshOnCall()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const own = mine || me.id == null ? null : (people.ownValue(me.id) ?? null)
  const [picked, setPicked] = useState<string | null | undefined>()
  const contact = picked === undefined ? own : picked
  // When the turn is over, which can be later than the hours of today.
  const [until, setUntil] = useState(team.next?.start ?? team.end ?? "")
  const [note, setNote] = useState("")

  const save = useMutation({
    mutationFn: async () =>
      api<NowTeam>(`/api/oncall/teams/${team.id}/take-over/`, {
        method: "POST",
        body: JSON.stringify({
          ...(anybody &&
            contact && { contact_id: await people.contactId(contact) }),
          ...(until && { until }),
          ...(team.state === "on" &&
            team.contact && { instead_of_id: team.contact.id }),
          note: note.trim(),
        }),
      }),
    onSuccess: (now) => {
      toast.success(`${now.contact?.name ?? ""} is on call now`.trim())
      onClose()
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
    onSettled: () => void refresh(),
  })

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        e.stopPropagation()
        reset()
        save.mutate()
      }}
    >
      {anybody && (
        <FormCombobox
          label="Who takes over"
          required
          value={contact}
          onChange={setPicked}
          options={people.options}
          tabs={people.tabs}
          placeholder="Select a person…"
          error={fieldErrors.contact_id}
        />
      )}
      <FormDateTime
        label="Until"
        required
        value={until}
        onChange={setUntil}
        info="At first the end of this turn. After it, the plan counts again."
        error={fieldErrors.until}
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
        submitLabel={mine ? "Hand over" : "Take over"}
        submittingLabel="Saving…"
        disabled={!until || (anybody && !contact)}
        writes="POST /api/oncall/teams/{}/take-over/"
      />
    </form>
  )
}
