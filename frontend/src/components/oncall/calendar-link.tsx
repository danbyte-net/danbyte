import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CalendarPlus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { copyWithToast } from "@/lib/clipboard"
import { useDateFormat } from "@/lib/datetime"
import { docsUrl } from "@/lib/docs"
import { useMe } from "@/lib/use-me"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SettingsCard } from "@/components/settings/settings-card"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { onCallKey } from "./use-oncall"

type Team = { id: string; name: string }

/** The link to one's own turns, or to a team, for Outlook, Google Calendar or
 * Apple Calendar. The server keeps only a hash, so it shows once. */
function CalendarLink({ team }: { team?: Team }) {
  const qc = useQueryClient()
  const { formatDateTime } = useDateFormat()
  const url = team
    ? `/api/oncall/teams/${team.id}/calendar-link/`
    : "/api/oncall/calendar-link/"
  const key = onCallKey("calendar-link", team?.id ?? "own")
  const q = useQuery({
    queryKey: key,
    queryFn: () => api<{ made_at: string | null }>(url),
  })
  const [link, setLink] = useState("")
  const [asking, setAsking] = useState<"new" | "remove" | null>(null)
  const done = (path: string) => {
    setLink(path && `${window.location.origin}${path}`)
    setAsking(null)
    void qc.invalidateQueries({ queryKey: key })
  }
  const make = useMutation({
    mutationFn: () => api<{ path: string }>(url, { method: "POST" }),
    onSuccess: (r) => done(r.path),
    onError: (e) => apiErrorToast(e),
  })
  const remove = useMutation({
    mutationFn: () => api<void>(url, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Link removed")
      done("")
    },
    onError: (e) => apiErrorToast(e),
  })
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  const madeAt = q.data.made_at
  const makes = team
    ? "POST /api/oncall/teams/{}/calendar-link/"
    : "POST /api/oncall/calendar-link/"
  const removes = team
    ? "DELETE /api/oncall/teams/{}/calendar-link/"
    : "DELETE /api/oncall/calendar-link/"
  return (
    <div className="grid gap-3">
      <p className="text-sm">
        {team
          ? `Shows who is on call for ${team.name}, in your calendar program.`
          : "Shows when you are on call, in your calendar program."}
      </p>
      {link ? (
        <div className="grid gap-1.5">
          <Label htmlFor="calendar-link">Calendar link</Label>
          <div className="flex gap-2">
            <Input
              id="calendar-link"
              readOnly
              value={link}
              className="min-w-0 font-mono text-xs"
              onFocus={(e) => e.target.select()}
            />
            <Button
              type="button"
              variant="outline"
              onClick={() => void copyWithToast(link, "Link copied")}
            >
              Copy
            </Button>
            <Button type="button" variant="outline" asChild>
              <a href={link} download="on-call.ics">
                Download
              </a>
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Copy it now, it is shown only once. Keep it to yourself: anybody
            with the link can read the turns.
          </p>
          <p className="text-xs text-muted-foreground">
            Google Calendar, Outlook on the web and the new Outlook need a
            Danbyte that can be reached from the internet. If yours can't,
            download the file and import it. It doesn't update by itself.
          </p>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">
          {madeAt
            ? `You made a link on ${formatDateTime(madeAt)}.`
            : "You have no link yet."}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {madeAt || link ? (
          <>
            <Button
              size="sm"
              variant="outline"
              writes={makes}
              onClick={() => setAsking("new")}
            >
              Make a new link
            </Button>
            <Button
              size="sm"
              variant="outline"
              writes={removes}
              onClick={() => setAsking("remove")}
            >
              Remove
            </Button>
          </>
        ) : (
          <Button
            size="sm"
            disabled={make.isPending}
            writes={makes}
            onClick={() => make.mutate()}
          >
            {make.isPending ? "Making…" : "Make link"}
          </Button>
        )}
        <a
          href={docsUrl("monitoring/on-call/#calendar")}
          target="_blank"
          rel="noreferrer"
          className="ml-auto text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
        >
          How to add it
        </a>
      </div>
      <ConfirmDialog
        open={asking === "new"}
        onOpenChange={() => setAsking(null)}
        title="Make a new link?"
        description="The link you have now stops working. Add the new one to your calendar program."
        confirmLabel="Make a new link"
        pendingLabel="Making…"
        destructive={false}
        pending={make.isPending}
        writes={makes}
        onConfirm={() => make.mutate()}
      />
      <ConfirmDialog
        open={asking === "remove"}
        onOpenChange={() => setAsking(null)}
        title="Remove the link?"
        description="It stops working at once. Your calendar program gets no more changes."
        confirmLabel="Remove"
        pendingLabel="Removing…"
        pending={remove.isPending}
        writes={removes}
        onConfirm={() => remove.mutate()}
      />
    </div>
  )
}

/** On the page of a team, and beside the schedule for one's own turns. */
export function CalendarLinkButton({ team }: { team?: Team }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        <CalendarPlus className="h-3.5 w-3.5" /> Calendar link
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="md">
          <DialogHeader>
            <DialogTitle>
              {team ? `Calendar link: ${team.name}` : "Calendar link"}
            </DialogTitle>
          </DialogHeader>
          <CalendarLink team={team} />
        </DialogContent>
      </Dialog>
    </>
  )
}

/** In the preferences, for who may see on-call. */
export function OnCallCalendarCard() {
  const { canDo } = useMe()
  if (!canDo("oncallteam", "view")) return null
  return (
    <SettingsCard title="On-call calendar">
      <CalendarLink />
    </SettingsCard>
  )
}
