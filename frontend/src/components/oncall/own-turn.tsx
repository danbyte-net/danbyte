import { useState } from "react"
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { alertsGoTo, cantReach } from "@/lib/oncall"
import type { OnCallHandOver, OnCallMyTurn } from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import {
  FormCombobox,
  FormDateTime,
  FormFooter,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import { TeamLink } from "./on-call-now"
import { OnCallAvatar, OnCallPerson } from "./person"
import { onCallKey, useRefreshOnCall, useWhen } from "./use-oncall"

interface TeamRef {
  id: string
  name: string
}

const WARNING = "text-[13px] text-amber-700 dark:text-amber-400"

/** The caller's own turn: the one at `at`, or the one they have now. */
function useMyTurn(team: string, at?: string, until?: string) {
  const q = new URLSearchParams({ ...(at && { at }), ...(until && { until }) })
  return useQuery({
    queryKey: onCallKey("my-turn", team, at ?? "", until ?? ""),
    queryFn: () =>
      api<OnCallMyTurn>(
        `/api/oncall/teams/${team}/my-turn/${q.size ? `?${q}` : ""}`
      ),
    placeholderData: keepPreviousData,
    retry: false,
  })
}

/** Your own turn: be away, or let somebody else have it. */
export function OwnTurnButton({
  team,
  at,
  canStepAway,
  size = "xs",
  onSaved,
  handOver,
}: {
  team: TeamRef
  /** A moment in a coming turn. Left out: the turn of now. */
  at?: string
  canStepAway: boolean
  size?: "xs" | "sm"
  /** After the turn went to somebody, or was asked for. */
  onSaved?: () => void
  /** The form that hands it over, for who doesn't have to ask. */
  handOver?: (onClose: () => void) => React.ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [tab, setTab] = useState<"away" | "ask">("away")
  const close = () => setOpen(false)
  const saved = () => {
    close()
    onSaved?.()
  }
  const away = canStepAway && tab === "away"
  return (
    <>
      <Button
        size={size}
        variant="outline"
        writes={
          canStepAway
            ? "POST /api/oncall/teams/{}/step-away/"
            : "POST /api/oncall/teams/{}/hand-over/"
        }
        onClick={() => setOpen(true)}
      >
        {canStepAway ? "I can't be on call" : "Hand over"}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="md">
          <DialogHeader>
            <DialogTitle>
              {canStepAway ? "I can't be on call" : `Hand over ${team.name}`}
            </DialogTitle>
          </DialogHeader>
          {canStepAway && (
            <SegmentedTabs
              label="What to do"
              value={tab}
              onValueChange={setTab}
              items={[
                { value: "away", label: "I'm away" },
                {
                  value: "ask",
                  label: handOver ? "Hand over" : "Ask somebody",
                },
              ]}
            />
          )}
          {away ? (
            <StepAwayForm team={team} at={at} onClose={close} onSaved={saved} />
          ) : handOver ? (
            handOver(close)
          ) : (
            <HandOverForm team={team} at={at} onClose={close} onSaved={saved} />
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}

function Times({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[13px]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="whitespace-nowrap text-muted-foreground">{k}</dt>
          <dd className="num min-w-0">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

interface FormProps {
  team: TeamRef
  at?: string
  onClose: () => void
  onSaved: () => void
}

function HandOverForm({ team, at, onClose, onSaved }: FormProps) {
  const when = useWhen()
  const turn = useMyTurn(team.id, at)
  const refresh = useRefreshOnCall()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [contact, setContact] = useState<string | null>(null)
  const [note, setNote] = useState("")
  const save = useMutation({
    mutationFn: () =>
      api<OnCallHandOver>(`/api/oncall/teams/${team.id}/hand-over/`, {
        method: "POST",
        body: JSON.stringify({
          contact_id: contact,
          ...(at && { at }),
          note: note.trim(),
        }),
      }),
    onSuccess: (row) => {
      toast.success(
        row.state === "open"
          ? `${row.contact?.name} is asked. You keep the turn until they accept.`
          : `${row.contact?.name} has your turn`
      )
      onSaved()
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
    onSettled: () => void refresh(),
  })
  if (turn.isError) return <QueryError error={turn.error} />
  if (!turn.data) return <Loading />
  const { people, asks, waiting_for: waiting } = turn.data
  const problem = people.find((p) => p.id === contact)?.problem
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
      <Times
        rows={[
          ["From", when(turn.data.start)],
          ["Until", when(turn.data.end)],
        ]}
      />
      {waiting && (
        <p className={WARNING}>
          {waiting.name} is asked already. If you ask again, that request ends.
        </p>
      )}
      <FormCombobox
        label="Who takes the turn"
        required
        value={contact}
        onChange={setContact}
        options={people.map((p) => ({
          value: p.id,
          label: p.name,
          hint: p.problem ? "Can't take it" : undefined,
          leading: <OnCallAvatar contact={p} size="sm" />,
        }))}
        placeholder="Select a person…"
        info={asks ? "You keep the turn until they accept." : undefined}
        error={fieldErrors.contact_id || problem}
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
        submitLabel={asks ? "Ask" : "Hand over"}
        submittingLabel={asks ? "Asking…" : "Saving…"}
        disabled={!contact || !!problem}
        writes="POST /api/oncall/teams/{}/hand-over/"
      />
    </form>
  )
}

function StepAwayForm({ team, at, onClose, onSaved }: FormProps) {
  const when = useWhen()
  const [until, setUntil] = useState<string | undefined>()
  const first = useMyTurn(team.id, at)
  const turn = useMyTurn(team.id, at, until || undefined)
  const refresh = useRefreshOnCall()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [note, setNote] = useState("")
  const save = useMutation({
    mutationFn: () =>
      api<OnCallHandOver>(`/api/oncall/teams/${team.id}/step-away/`, {
        method: "POST",
        body: JSON.stringify({
          ...(at && { at }),
          ...(until && { until }),
          note: note.trim(),
        }),
      }),
    onSuccess: () => {
      toast.success("You are away")
      onSaved()
    },
    onError: (e) => {
      const said = handleApiError(e)
      if (said) toast.error(said)
    },
    onSettled: () => void refresh(),
  })
  if (first.isError) return <QueryError error={first.error} />
  if (!first.data) return <Loading />
  const rows = turn.isError ? [] : (turn.data ?? first.data).instead
  const problems = [...new Set(rows.flatMap((r) => cantReach(r) ?? []))]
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
      <Times
        rows={[
          ["Team", team.name],
          ["From", when(first.data.start)],
        ]}
      />
      <FormDateTime
        label="Until"
        required
        value={until ?? first.data.end}
        onChange={setUntil}
        info="At first the end of this turn."
        error={fieldErrors.until || (turn.isError ? turn.error.message : "")}
      />
      {rows.length > 0 && (
        <Times
          rows={rows.map((r, i) => [
            i === 0 ? "Alerts go to" : "Then to",
            <span
              key={r.start}
              className="flex flex-wrap items-center gap-x-1.5"
            >
              {r.contact && <OnCallPerson contact={r.contact} link={false} />}
              <span className="text-muted-foreground">
                {alertsGoTo(r.role)}
                {rows.length > 1 && `, from ${when(r.start)}`}
              </span>
            </span>,
          ])}
        />
      )}
      {problems.map((text) => (
        <p key={text} role="alert" className={WARNING}>
          {text}
        </p>
      ))}
      <FormText
        label="Note"
        hint="optional"
        info="Everybody in the team can read it."
        value={note}
        onChange={setNote}
        error={fieldErrors.note}
      />
      <FormFooter
        onCancel={onClose}
        submitting={save.isPending}
        submitLabel="I'm away"
        submittingLabel="Saving…"
        disabled={until === ""}
        writes="POST /api/oncall/teams/{}/step-away/"
      />
    </form>
  )
}

/** The turns you are asked to take, those you asked somebody to take, and the
 * time you are away. Not there without any. */
export function YourTurns({ team }: { team?: string }) {
  const { canDo } = useMe()
  const when = useWhen()
  const refresh = useRefreshOnCall()
  const q = useQuery({
    queryKey: onCallKey("hand-overs"),
    queryFn: () => api<OnCallHandOver[]>("/api/oncall/hand-overs/"),
    enabled: canDo("oncallteam", "view"),
    refetchInterval: 60_000,
    retry: false,
  })
  const act = useMutation({
    mutationFn: ({ row, does }: { row: OnCallHandOver; does: Act }) =>
      api(`/api/oncall/hand-overs/${row.id}/${ACTS[does].path}`, {
        method: does === "withdraw" ? "DELETE" : "POST",
        ...(ACTS[does].body && { body: JSON.stringify(ACTS[does].body) }),
      }),
    onSuccess: (_, { does }) => toast.success(ACTS[does].done),
    onError: (e) => apiErrorToast(e),
    onSettled: () => void refresh(),
  })
  const rows = (q.data ?? []).filter((r) => !team || r.team.id === team)
  if (q.isError) return <QueryError error={q.error} />
  if (rows.length === 0) return null
  const button = (
    row: OnCallHandOver,
    does: Act,
    label: string,
    variant: "default" | "outline" = "outline"
  ) => (
    <Button
      size="xs"
      variant={variant}
      disabled={act.isPending}
      writes={ACTS[does].writes}
      onClick={() => act.mutate({ row, does })}
    >
      {label}
    </Button>
  )
  return (
    <Section title="Your turns" count={rows.length}>
      <SimpleTable
        data={rows}
        getRowKey={(r) => r.id}
        columns={[
          {
            id: "team",
            header: "Team",
            cell: (r) => <TeamLink team={r.team} />,
          },
          {
            id: "what",
            header: "Status",
            cell: (r) =>
              r.state === "away" ? (
                <Badge variant="secondary">Away</Badge>
              ) : r.for_me ? (
                <Badge variant="warning">{r.asker.name} asks you</Badge>
              ) : (
                <Badge variant="secondary">Waiting for {r.contact?.name}</Badge>
              ),
          },
          {
            id: "from",
            header: "From",
            className: "num",
            cell: (r) => when(r.start),
          },
          {
            id: "until",
            header: "Until",
            className: "num",
            cell: (r) => when(r.end),
          },
          {
            id: "note",
            header: "Note",
            flex: true,
            cell: (r) => (
              <span className="text-muted-foreground">{r.note || "-"}</span>
            ),
          },
          {
            id: "actions",
            header: "",
            align: "right",
            cell: (r) => (
              <span className="inline-flex items-center gap-1.5">
                {r.state === "away" ? (
                  button(r, "back", "I'm back")
                ) : r.for_me ? (
                  <>
                    {button(r, "decline", "Decline")}
                    {button(r, "accept", "Accept", "default")}
                  </>
                ) : (
                  button(r, "withdraw", "Withdraw")
                )}
              </span>
            ),
          },
        ]}
      />
    </Section>
  )
}

type Act = "accept" | "decline" | "withdraw" | "back"
const ACTS: Record<
  Act,
  { path: string; body?: object; done: string; writes: string }
> = {
  accept: {
    path: "answer/",
    body: { accept: true },
    done: "The turn is yours",
    writes: "POST /api/oncall/hand-overs/{}/answer/",
  },
  decline: {
    path: "answer/",
    body: { accept: false },
    done: "Declined",
    writes: "POST /api/oncall/hand-overs/{}/answer/",
  },
  withdraw: {
    path: "",
    done: "Request withdrawn",
    writes: "DELETE /api/oncall/hand-overs/{}/",
  },
  back: {
    path: "back/",
    done: "You are back",
    writes: "POST /api/oncall/hand-overs/{}/back/",
  },
}
