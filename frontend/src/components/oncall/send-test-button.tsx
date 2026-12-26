import { useMutation } from "@tanstack/react-query"
import { Send } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import type { OnCallTeam, OnCallTestAnswer } from "@/lib/oncall"
import { Button } from "@/components/ui/button"
import { useRefreshOnCall } from "./use-oncall"

/** A test mail to the person on call now, and what became of it. */
export function SendTestButton({ team }: { team: Pick<OnCallTeam, "id"> }) {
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
  return (
    <Button
      size="sm"
      variant="outline"
      disabled={send.isPending}
      writes="POST /api/oncall/teams/{}/test/"
      onClick={() => send.mutate()}
    >
      <Send className="h-3.5 w-3.5" />
      {send.isPending ? "Sending…" : "Send test"}
    </Button>
  )
}
