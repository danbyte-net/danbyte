import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { TimeCell } from "@/components/cells/time-ago"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { FormText } from "@/components/forms/text"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { PersonLink } from "@/components/user-avatar"

export interface OpenTerminal {
  ref: string
  user_id: number
  user: string
  tenant_id: string
  tenant: string
  site: string
  host: { kind: "device" | "virtualmachine"; id: string | null; name: string }
  login: string
  username: string
  since: string
  last_input: string | null
  waiting: boolean
}

const END = "POST /api/terminal-sessions/{}/end/"
const REFRESH_MS = 5_000

/** For administrators: the SSH terminals that are open now, everybody's or one
 * person's, and a way to end one. Nothing for who may not see them. */
export function OpenTerminals({
  userId,
  heading,
}: {
  userId?: number
  heading: (title: string, table: React.ReactNode) => React.ReactNode
}) {
  const qc = useQueryClient()
  const { me } = useMe()
  const [ending, setEnding] = useState<OpenTerminal | null>(null)
  const [reason, setReason] = useState("")
  const q = useQuery({
    queryKey: ["terminal-sessions", userId ?? "all"],
    queryFn: () =>
      api<{ count: number; results: OpenTerminal[] }>(
        `/api/terminal-sessions/${userId ? `?user=${userId}` : ""}`
      ),
    refetchInterval: REFRESH_MS,
    retry: false,
  })
  const end = useMutation({
    mutationFn: (t: OpenTerminal) =>
      api<{ ended: boolean }>(`/api/terminal-sessions/${t.ref}/end/`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }),
    onSuccess: () => {
      toast.success("Terminal closed")
      setEnding(null)
    },
    onError: (err) => apiErrorToast(err),
    onSettled: () => qc.invalidateQueries({ queryKey: ["terminal-sessions"] }),
  })
  if (!q.data) return null
  const rows = q.data.results
  const here = me.active_tenant?.id
  const columns: SimpleColumn<OpenTerminal>[] = [
    ...(userId
      ? []
      : [
          {
            id: "who",
            header: "User",
            cell: (t: OpenTerminal) => (
              <PersonLink name={t.user} id={t.user_id} />
            ),
          },
        ]),
    {
      id: "host",
      header: "Host",
      // The settings card is narrow: a name there scrolls, and is never cut.
      flex: !!userId,
      cell: (t) => <Machine terminal={t} link={t.tenant_id === here} />,
    },
    ...(rows.some((t) => t.tenant_id !== here)
      ? [
          {
            id: "tenant",
            header: "Tenant",
            cell: (t: OpenTerminal) => t.tenant,
          },
        ]
      : []),
    {
      id: "login",
      header: "Login",
      cell: (t) =>
        t.username ? <span className="font-mono">{t.username}</span> : t.login,
    },
    { id: "since", header: "Since", cell: (t) => <TimeCell iso={t.since} /> },
    {
      id: "input",
      header: "Last input",
      cell: (t) => (t.last_input ? <TimeCell iso={t.last_input} /> : "-"),
    },
    {
      id: "end",
      header: "",
      align: "right",
      cell: (t) => (
        <Button
          writes={END}
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            setReason("")
            setEnding(t)
          }}
        >
          Close
        </Button>
      ),
    },
  ]
  return (
    <>
      {heading(
        "Open terminals",
        <SimpleTable
          data={rows}
          getRowKey={(t) => t.ref}
          empty="None."
          columns={columns}
        />
      )}
      <ConfirmDialog
        open={!!ending}
        onOpenChange={(o) => !o && setEnding(null)}
        title={`Close the terminal of ${ending?.user ?? ""}?`}
        description={ending?.host.name || undefined}
        confirmLabel="Close terminal"
        pendingLabel="Closing…"
        pending={end.isPending}
        writes={END}
        onConfirm={() => ending && end.mutate(ending)}
      >
        <FormText
          label="Reason"
          value={reason}
          onChange={setReason}
          hint="The user sees this. It is also in the change log."
        />
      </ConfirmDialog>
    </>
  )
}

function Machine({
  terminal: { host },
  link,
}: {
  terminal: OpenTerminal
  link: boolean
}) {
  if (!host.id)
    return (
      <span className="text-muted-foreground">You can't see this host</span>
    )
  if (!link) return <>{host.name}</>
  return (
    <Link
      to={host.kind === "device" ? "/devices/$id" : "/virtual-machines/$id"}
      params={{ id: host.id }}
      className="link font-medium"
    >
      {host.name}
    </Link>
  )
}
