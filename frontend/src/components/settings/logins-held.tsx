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
  conn: { logins_held: boolean; logins_to: string },
  url: string,
  queryKey: string
): KvRow[] {
  return conn.logins_held
    ? [
        {
          label: "Saved logins",
          value: (
            <LoginsHeld to={conn.logins_to} url={url} queryKey={queryKey} />
          ),
        },
      ]
    : []
}

function LoginsHeld({
  to,
  url,
  queryKey,
}: {
  to: string
  url: string
  queryKey: string
}) {
  const qc = useQueryClient()
  const go = useMutation({
    mutationFn: () =>
      api(url, {
        method: "PATCH",
        // What this page showed: the server refuses when it is another one.
        body: JSON.stringify({ logins_held: false, logins_to: to }),
      }),
    onSuccess: () => toast.success("Saved logins are used again"),
    onError: (err) => apiErrorToast(err),
    onSettled: () => qc.invalidateQueries({ queryKey: [queryKey] }),
  })
  return (
    <span className="flex flex-wrap items-center gap-2 whitespace-normal">
      <span>
        Saved logins are not sent because the address or key changed. The new
        address is{" "}
        <span className="font-mono text-xs [overflow-wrap:anywhere]">{to}</span>
        .
      </span>
      <Button
        size="sm"
        variant="outline"
        disabled={go.isPending}
        onClick={() => go.mutate()}
      >
        {go.isPending ? "Saving…" : "Send logins to the new address"}
      </Button>
    </span>
  )
}
