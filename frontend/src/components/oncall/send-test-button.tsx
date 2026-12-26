import { useMutation } from "@tanstack/react-query"
import { Send } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { reachNow } from "@/lib/oncall"
import type { OnCallTeam, OnCallTestAnswer } from "@/lib/oncall"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useRefreshOnCall } from "./use-oncall"

/** A test mail to whoever an alert would go to now, and what became of it. */
export function SendTestButton({
  team,
}: {
  team: Pick<OnCallTeam, "id" | "now" | "fallback" | "outside_hours">
}) {
  const refresh = useRefreshOnCall()
  const send = useMutation({
    mutationFn: () =>
      api<OnCallTestAnswer>(`/api/oncall/teams/${team.id}/test/`, {
        method: "POST",
      }),
    onSuccess: (r) => {
      const who = [r.contact?.name, r.address].filter(Boolean).join(", ")
      if (r.status === "sent") toast.success(`Test sent to ${who}`)
      else
        toast.error(who ? `Test not sent to ${who}` : "Test not sent", {
          description: r.error,
          // Long enough to read what the mail server said.
          duration: 20_000,
        })
      void refresh()
    },
    onError: (e) => apiErrorToast(e),
  })
  const { now, fallback } = team
  const to =
    now &&
    reachNow({
      ...now,
      fallback,
      uses_fallback: team.outside_hours === "fallback",
    })
  const nobody = !!now && !to
  const button = (
    <Button
      size="sm"
      variant="outline"
      disabled={send.isPending || nobody}
      writes="POST /api/oncall/teams/{}/test/"
      onClick={() => send.mutate()}
    >
      <Send className="h-3.5 w-3.5" />
      {send.isPending ? "Sending…" : "Send test"}
    </Button>
  )
  if (!now) return button
  return (
    <Tooltip>
      {/* A disabled button gets no pointer, so the span carries the tooltip. */}
      <TooltipTrigger asChild>
        <span className="inline-flex" tabIndex={nobody ? 0 : undefined}>
          {button}
        </span>
      </TooltipTrigger>
      <TooltipContent>
        {!to
          ? "Off hours, nobody gets alerts now"
          : now.state === "on"
            ? `To ${to.name}`
            : `To ${to.name}, the fallback`}
      </TooltipContent>
    </Tooltip>
  )
}
