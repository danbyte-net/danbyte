import { useCallback, useEffect, useState } from "react"
import type { ReactNode } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Check, Eye, EyeOff } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  BackgroundRun,
  DiscoveryFinding,
  FindingsAccepted,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import {
  isRunActive,
  progressText,
  useBackgroundRun,
} from "@/components/background-run"
import { AddHostMenu } from "@/components/discovery/add-host"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// Accept, ignore and take back findings: the same on the findings list and on
// the page of the device or VM they are about.

const count = (n: number) => n.toLocaleString()

/** Refresh what findings add to: services, software and platforms as well. */
function useRefresh() {
  const qc = useQueryClient()
  return useCallback(() => {
    for (const key of [
      "discovery",
      "services",
      "services-list",
      "installed-software",
      "device",
      "virtual-machine",
      "ip",
    ])
      void qc.invalidateQueries({ queryKey: [key] })
  }, [qc])
}

/** At most this many in one request. */
const AT_ONCE = 500

/** Take accepted findings back. `ignore`: they stay ignored; Undo right after
 * an accept leaves them open. */
export function useTakeBack({
  ignore = true,
  onDone,
}: { ignore?: boolean; onDone?: () => void } = {}) {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: async (ids: string[]) => {
      const all: { done: string[]; refused: { id: string; reason: string }[] } =
        { done: [], refused: [] }
      for (let i = 0; i < ids.length; i += AT_ONCE) {
        const r = await api<typeof all>("/api/discovery/findings/take-back/", {
          method: "POST",
          body: JSON.stringify({ ids: ids.slice(i, i + AT_ONCE), ignore }),
        })
        all.done.push(...r.done)
        all.refused.push(...r.refused)
      }
      return all
    },
    onSuccess: (r) => {
      if (r.done.length) toast.success(`${count(r.done.length)} taken back`)
      if (r.refused.length)
        toast.warning(`${count(r.refused.length)} kept: ${r.refused[0].reason}`)
      onDone?.()
    },
    onError: (e) => apiErrorToast(e),
    onSettled: refresh,
  })
}

export function useFindingActions({
  onAccepted,
}: {
  /** The findings that were refused, once an accept is through. */
  onAccepted?: (refused: ReadonlySet<string>) => void
} = {}) {
  const refresh = useRefresh()
  const [reasons, setReasons] = useState<ReadonlyMap<string, string>>(new Map())
  const [runId, setRunId] = useState("")
  const run = useBackgroundRun(runId)

  const undo = useTakeBack({ ignore: false })

  const accept = useMutation({
    mutationFn: (rows: DiscoveryFinding[]) =>
      api<FindingsAccepted | { run: BackgroundRun }>(
        "/api/discovery/findings/accept/",
        {
          method: "POST",
          body: JSON.stringify({
            ids: rows.map((f) => f.id),
            background: true,
          }),
        }
      ),
    onSuccess: (r) => {
      if ("run" in r) {
        setRunId(r.run.id)
        return
      }
      const n = r.created.length + r.already.length
      const made = r.created.map((c) => c.accepted)
      if (n)
        toast.success(`${count(n)} accepted`, {
          action: made.length
            ? { label: "Undo", onClick: () => undo.mutate(made) }
            : undefined,
        })
      if (r.refused.length)
        toast.warning(
          `${count(r.refused.length)} not accepted: ${r.refused[0].reason}`
        )
      setReasons(new Map(r.refused.map((x) => [x.id, x.reason])))
      onAccepted?.(new Set(r.refused.map((x) => x.id)))
    },
    onError: (e) => apiErrorToast(e),
    onSettled: refresh,
  })

  const going = !!runId && (!run.data || isRunActive(run.data))
  const ended = !!runId && !!run.data && !isRunActive(run.data)
  useEffect(() => {
    if (!ended || !run.data) return
    const { accepted = 0, failed = 0 } = run.data.counts as Record<
      string,
      number | undefined
    >
    const say = failed ? toast.warning : toast.success
    say(
      `${count(accepted)} accepted${failed ? `, ${count(failed)} not accepted` : ""}`
    )
    setReasons(
      new Map(run.data.issues.map((i) => [String(i.id ?? ""), i.error]))
    )
    onAccepted?.(new Set(run.data.issues.map((i) => String(i.id ?? ""))))
    setRunId("")
    refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ended])

  const ignore = useMutation({
    mutationFn: ({ rows, on }: { rows: DiscoveryFinding[]; on: boolean }) =>
      api<{ done: string[]; refused: { id: string; reason: string }[] }>(
        "/api/discovery/findings/ignore/",
        {
          method: "POST",
          body: JSON.stringify({ ids: rows.map((f) => f.id), ignore: on }),
        }
      ),
    onSuccess: (r, v) => {
      if (r.done.length)
        toast.success(
          `${count(r.done.length)} ${v.on ? "ignored" : "shown again"}`
        )
      if (r.refused.length)
        toast.warning(
          `${count(r.refused.length)} not ignored: ${r.refused[0].reason}`
        )
    },
    onError: (e) => apiErrorToast(e),
    onSettled: refresh,
  })

  return {
    accept,
    ignore,
    reasons,
    busy: accept.isPending || ignore.isPending || undo.isPending || going,
    /** "Accepting 300 of 1,200" while a long accept goes on. */
    progress: going
      ? run.data?.done
        ? `Accepting ${progressText(run.data)}…`
        : "Accepting…"
      : accept.isPending
        ? "Accepting…"
        : "",
  }
}

export type FindingActions = ReturnType<typeof useFindingActions>

/** A button that says why it is off. */
export function ReasonButton({
  reason,
  children,
  ...props
}: React.ComponentProps<typeof Button> & { reason?: string }) {
  const button = (
    <Button {...props} disabled={props.disabled || !!reason}>
      {children}
    </Button>
  )
  if (!reason) return button
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        {/* A disabled button gets no pointer events: the span does. */}
        <span tabIndex={0} className="inline-flex">
          {button}
        </span>
      </TooltipTrigger>
      <TooltipContent>{reason}</TooltipContent>
    </Tooltip>
  )
}

/** An icon-only row action, named by its tooltip and aria-label: the
 * queue's columns need the width. */
function RowAction({
  label,
  disabled,
  writes,
  onClick,
  children,
}: {
  label: string
  writes: string
  disabled?: boolean
  onClick: () => void
  children: ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          writes={writes}
          size="icon"
          variant="ghost"
          className="size-7"
          aria-label={label}
          disabled={disabled}
          onClick={onClick}
        >
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent variant="panel">{label}</TooltipContent>
    </Tooltip>
  )
}

/** Accept and Ignore on one finding. */
export function FindingRowActions({
  finding: f,
  actions: { accept, ignore, busy },
  addHost = false,
  onAccept = (one) => accept.mutate([one]),
}: {
  finding: DiscoveryFinding
  actions: FindingActions
  /** Offer the device or VM of an address without one; its own page has that
   * among its buttons. */
  addHost?: boolean
  /** Accept pressed, where a question may come first. */
  onAccept?: (f: DiscoveryFinding) => void
}) {
  // An address without a device: that can be added from here.
  const address = addHost && f.host?.kind === "ip_address" ? f.host.id : null
  if (!f.can_accept && !address) return null
  return (
    <span className="flex justify-end gap-0.5">
      {address && !f.ignored && <AddHostMenu ipId={address} icon />}
      {f.can_accept && !f.ignored && (
        <RowAction
          writes="POST /api/discovery/findings/accept/"
          label="Accept"
          disabled={busy}
          onClick={() => onAccept(f)}
        >
          <Check className="size-4" />
        </RowAction>
      )}
      {f.can_accept && (
        <RowAction
          writes="POST /api/discovery/findings/ignore/"
          label={f.ignored ? "Show again" : "Ignore"}
          disabled={busy}
          onClick={() => ignore.mutate({ rows: [f], on: !f.ignored })}
        >
          {f.ignored ? (
            <Eye className="size-4" />
          ) : (
            <EyeOff className="size-4" />
          )}
        </RowAction>
      )}
    </span>
  )
}
