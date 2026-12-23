import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import type { KvRow } from "@/components/kv-card"
import { Button } from "@/components/ui/button"

/** A PRTG or Zabbix connection whose address or key was changed by somebody
 * who may not send stored logins on: none goes out until somebody who may says
 * so (core/secret_routes.py). */
export function loginsHeldRow(
  held: boolean,
  url: string,
  queryKey: string
): KvRow[] {
  return held
    ? [
        {
          label: "Stored logins",
          value: <LoginsHeld url={url} queryKey={queryKey} />,
        },
      ]
    : []
}

function LoginsHeld({ url, queryKey }: { url: string; queryKey: string }) {
  const qc = useQueryClient()
  const go = useMutation({
    mutationFn: () =>
      api(url, {
        method: "PATCH",
        body: JSON.stringify({ logins_held: false }),
      }),
    onSuccess: () => {
      toast.success("Stored logins are sent again")
      void qc.invalidateQueries({ queryKey: [queryKey] })
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <span className="flex flex-wrap items-center gap-2 whitespace-normal">
      <span>Not sent: the address or key changed.</span>
      <Button
        size="sm"
        variant="outline"
        disabled={go.isPending}
        onClick={() => go.mutate()}
      >
        {go.isPending ? "Saving…" : "Send them again"}
      </Button>
    </span>
  )
}
