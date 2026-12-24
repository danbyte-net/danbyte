import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DiscoveryFinding, FindingPlace } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { useFindingActions } from "@/components/discovery/finding-actions"
import { loginNote } from "@/components/columns/service-scan-columns"
import { TimeCell } from "@/components/cells/time-ago"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// What a source read about a field of a host, at the field itself: on the
// Overview with Accept and Ignore, in the edit form with Use.

/** The value a finding would record. */
export function foundValue(f: DiscoveryFinding): string {
  return f.kind === "platform"
    ? (f.proposal.platform?.name ?? f.proposal.platform_name ?? "")
    : (f.proposal.value ?? "")
}

/** Who read the value, and when. */
function sourcesOf(f: DiscoveryFinding) {
  if (f.os) return [{ label: "Discovery", seen_at: f.os.collected_at }]
  return f.proposal.sources ?? []
}

function Sources({ finding }: { finding: DiscoveryFinding }) {
  return (
    <>
      {sourcesOf(finding).map((s) => (
        <span
          key={s.label}
          className="text-[11px] whitespace-nowrap text-muted-foreground"
        >
          {s.label} <TimeCell iso={s.seen_at} />
        </span>
      ))}
    </>
  )
}

/** A recorded value with what was found for it below, or that alone when
 * nothing is recorded (`empty`). Each found value has
 * Accept and Ignore; the recorded one stays until somebody accepts. */
export function WithFound({
  findings,
  place,
  empty,
  children,
}: {
  findings: DiscoveryFinding[]
  place: FindingPlace
  empty?: boolean
  children: React.ReactNode
}) {
  const here = findings.filter((f) => f.place === place)
  if (here.length === 0) return children
  return (
    <span className="flex flex-col items-start gap-1">
      {!empty && children}
      {here.map((f) => (
        <FoundLine key={f.id} finding={f} />
      ))}
    </span>
  )
}

function FoundLine({ finding: f }: { finding: DiscoveryFinding }) {
  const { accept, ignore, busy } = useFindingActions()
  const note = loginNote(f)
  const mono = f.kind !== "platform"
  return (
    <span className="flex flex-col gap-0.5">
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-xs">
          <span className={mono ? "font-mono" : undefined}>
            {foundValue(f)}
          </span>{" "}
          found
        </span>
        <Sources finding={f} />
        <span className="flex gap-1">
          <Button
            writes="POST /api/discovery/findings/accept/"
            size="xs"
            variant="outline"
            disabled={busy}
            onClick={() => accept.mutate([f])}
          >
            {accept.isPending ? "Accepting…" : "Accept"}
          </Button>
          <Button
            writes="POST /api/discovery/findings/ignore/"
            size="xs"
            variant="ghost"
            disabled={busy}
            onClick={() => ignore.mutate({ rows: [f], on: true })}
          >
            {ignore.isPending ? "Ignoring…" : "Ignore"}
          </Button>
        </span>
      </span>
      {note && (
        <span className="text-xs text-amber-600 dark:text-amber-400">
          {note}
        </span>
      )}
    </span>
  )
}

/** Under a field of the edit form: "Found: Windows 11 26H2 · Use". Nothing when
 * the field already has the value. */
export function FoundHint({
  findings,
  place,
  value,
  onUse,
}: {
  findings: DiscoveryFinding[]
  place: FindingPlace
  value: string
  onUse: (value: string) => void
}) {
  const here = findings.filter(
    (f) => f.place === place && foundValue(f) !== value.trim()
  )
  return here.map((f) => (
    <HintLine key={f.id} finding={f}>
      <UseButton onClick={() => onUse(foundValue(f))} />
    </HintLine>
  ))
}

/** The same under Platform. Use picks the tenant's platform, or makes it with
 * the rights of the user, end-of-life dates included. The host itself changes
 * when the form is saved. */
export function FoundPlatformHint({
  findings,
  value,
  scope,
  onUse,
}: {
  findings: DiscoveryFinding[]
  /** The platform picked in the form. */
  value: string | null
  /** What a new platform gets: its site, for a site editor. */
  scope?: Record<string, unknown>
  onUse: (id: string) => void
}) {
  const { canDo } = useMe()
  const qc = useQueryClient()
  const make = useMutation({
    mutationFn: async (f: DiscoveryFinding) => {
      const p = await api<{ id: string; name: string }>("/api/platforms/", {
        method: "POST",
        body: JSON.stringify({
          ...scope,
          name: f.proposal.platform_name,
          manufacturer_id: f.proposal.manufacturer_id ?? undefined,
        }),
      })
      if (f.proposal.eol)
        // The platform is there either way: its dates can be set on its page.
        await api(`/api/eol/platforms/${p.id}/`, {
          method: "PUT",
          body: JSON.stringify({ source: "endoflife_date", ...f.proposal.eol }),
        }).catch(() => undefined)
      return p
    },
    onSuccess: async (p) => {
      await qc.invalidateQueries({ queryKey: ["platforms-picker"] })
      toast.success(`Platform ${p.name} added`)
      onUse(p.id)
    },
    onError: (e) => apiErrorToast(e),
  })
  const f = findings.find((x) => x.place === "platform")
  const found = f?.proposal.platform?.id ?? make.data?.id
  if (!f || (value !== null && found === value)) return null
  const there = f.proposal.platform
  return (
    <HintLine finding={f}>
      {there ? (
        <UseButton onClick={() => onUse(there.id)} />
      ) : canDo("platform", "add") ? (
        <UseButton
          writes={
            f.proposal.eol
              ? "PUT /api/eol/platforms/{}/"
              : "POST /api/platforms/"
          }
          disabled={make.isPending}
          onClick={() => make.mutate(f)}
        >
          {make.isPending ? "Adding…" : "Add and use"}
        </UseButton>
      ) : (
        <span>You need permission to add this platform.</span>
      )}
    </HintLine>
  )
}

function UseButton({
  children = "Use",
  ...props
}: React.ComponentProps<typeof Button>) {
  return (
    <Button
      type="button"
      size="xs"
      variant="link"
      className="h-auto p-0 text-xs text-foreground underline"
      {...props}
    >
      {children}
    </Button>
  )
}

function HintLine({
  finding: f,
  children,
}: {
  finding: DiscoveryFinding
  children: React.ReactNode
}) {
  const note = loginNote(f)
  return (
    <span className="-mt-1 flex flex-col gap-0.5 text-xs text-muted-foreground">
      <span className="flex flex-wrap items-center gap-x-1.5">
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="cursor-default">
              Found:{" "}
              <span
                className={
                  f.kind === "platform"
                    ? "text-foreground"
                    : "font-mono text-foreground"
                }
              >
                {foundValue(f)}
              </span>
            </span>
          </TooltipTrigger>
          <TooltipContent variant="panel">
            {sourcesOf(f).map((s) => (
              <div key={s.label}>
                {s.label} <TimeCell iso={s.seen_at} />
              </div>
            ))}
          </TooltipContent>
        </Tooltip>
        <span aria-hidden>·</span>
        {children}
      </span>
      {note && (
        <span className="text-amber-600 dark:text-amber-400">{note}</span>
      )}
    </span>
  )
}
