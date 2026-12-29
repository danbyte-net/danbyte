import { useState } from "react"
import type { ReactNode } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Send } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { reachText, testCanGo } from "@/lib/oncall"
import type {
  OnCallReach,
  OnCallReachReason,
  OnCallTeam,
  OnCallTestAnswer,
} from "@/lib/oncall"
import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { FormCombobox, FormFooter } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { UserAvatar } from "@/components/user-avatar"
import { onCallKey, useRefreshOnCall, useWhen } from "./use-oncall"

type Team = Pick<OnCallTeam, "id" | "name">

/** A test mail to one person of the team, and why alerts don't reach them. */
export function SendTestButton({ team }: { team: Team }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        writes="POST /api/oncall/teams/{}/test/"
        onClick={() => setOpen(true)}
      >
        <Send className="h-3.5 w-3.5" /> Send test
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="md">
          <DialogHeader>
            <DialogTitle>Send a test mail</DialogTitle>
          </DialogHeader>
          <SendTest team={team} onClose={() => setOpen(false)} />
        </DialogContent>
      </Dialog>
    </>
  )
}

function SendTest({ team, onClose }: { team: Team; onClose: () => void }) {
  const refresh = useRefreshOnCall()
  const [picked, setPicked] = useState<string | null>(null)
  const q = useQuery({
    queryKey: onCallKey("reach", team.id),
    queryFn: () =>
      api<{ people: OnCallReach[] }>(`/api/oncall/teams/${team.id}/test/`),
    // Who is on call may have changed since the dialog was last open.
    gcTime: 0,
  })
  const send = useMutation({
    mutationFn: (contact_id: string) =>
      api<OnCallTestAnswer>(`/api/oncall/teams/${team.id}/test/`, {
        method: "POST",
        body: JSON.stringify({ contact_id }),
      }),
    onSuccess: (r) => {
      const who = [r.contact?.name, r.address].filter(Boolean).join(", ")
      if (r.status === "sent") {
        toast.success(`Test sent to ${who}`)
        onClose()
      } else
        toast.error(`Test not sent to ${who}`, {
          description: r.error,
          // Long enough to read what the mail server said.
          duration: 20_000,
        })
      void refresh()
    },
    onError: (e) => apiErrorToast(e),
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  const people = q.data.people
  const person =
    people.find((p) => p.id === picked) ??
    people.find((p) => p.role === "first") ??
    people[0]
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        send.mutate(person.id)
      }}
    >
      <FormCombobox
        label="To"
        value={person.id}
        onChange={setPicked}
        options={people.map((p) => ({
          value: p.id,
          label: p.name,
          hint: p.email || undefined,
          leading: (
            <UserAvatar name={p.name} avatar={p.avatar} id={p.id} size="sm" />
          ),
        }))}
      />
      <Reasons person={person} teamId={team.id} />
      <FormFooter
        onCancel={onClose}
        submitting={send.isPending}
        submitLabel="Send"
        submittingLabel="Sending…"
        disabled={!testCanGo(person)}
        writes="POST /api/oncall/teams/{}/test/"
      />
    </form>
  )
}

/** The way to the place that solves it, for who may go there. */
function useFix(person: OnCallReach, teamId: string) {
  const { canDo, canManage } = useMe()
  const look = "ml-2 underline underline-offset-2"
  return (code: OnCallReachReason["code"]): ReactNode => {
    if (code === "no_server")
      return (
        canManage && (
          <Link {...toSetting("email.server")} className={look}>
            Mail server
          </Link>
        )
      )
    if (code === "no_channel")
      return (
        canDo("notificationchannel", "add") && (
          <Link to="/channels/new" search={{ team: teamId }} className={look}>
            Add channel
          </Link>
        )
      )
    if (code === "no_email" || code === "account_off")
      return (
        canDo("contact", "view") && (
          <Link to="/contacts/$id" params={{ id: person.id }} className={look}>
            Open contact
          </Link>
        )
      )
    return null
  }
}

function Reasons({ person, teamId }: { person: OnCallReach; teamId: string }) {
  const fix = useFix(person, teamId)
  const when = useWhen()
  const blocked = person.reasons.some((r) => r.blocks)
  return (
    <div className="grid gap-2 text-sm">
      <div className="font-medium">
        {blocked
          ? `Alerts don't reach ${person.name}`
          : person.reasons.length === 0
            ? `${person.name} gets the alerts now`
            : `Alerts can reach ${person.name}, but don't go there now`}
      </div>
      {person.reasons.length > 0 && (
        <ul className="grid gap-2">
          {person.reasons.map((r) => (
            <li key={r.code} className="flex items-start gap-2">
              <Badge
                variant={r.blocks ? "destructive" : "secondary"}
                className="w-16"
              >
                {r.blocks ? "Fix this" : "Info"}
              </Badge>
              <span className="min-w-0">
                {reachText(r, person.role, when)}
                {fix(r.code)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
