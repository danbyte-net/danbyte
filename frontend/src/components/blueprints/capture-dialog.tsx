import { useEffect, useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { toast } from "sonner"

import { api, apiErrorMessage } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  BlueprintCapture,
  BlueprintCaptureAvailable,
  BlueprintCaptureKind,
} from "@/lib/api"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormCheckbox, FormCombobox } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { KIND_TITLE } from "@/components/blueprints/kinds"
import { putDraft } from "@/components/blueprints/draft"

// Save as blueprint (docs/features/blueprints.md): pick what to take from a
// site, and the body opens in the editor to review. Nothing is saved here.

const KINDS: BlueprintCaptureKind[] = [
  "rack",
  "device",
  "interface",
  "cable",
  "vlan",
  "prefix",
  "ip",
]
/** What a kind needs ticked to come along. */
const NEEDS: Partial<Record<BlueprintCaptureKind, BlueprintCaptureKind>> = {
  interface: "device",
  cable: "device",
  ip: "prefix",
}
const KIND_NOTE: Partial<Record<BlueprintCaptureKind, string>> = {
  interface: "Added beyond the device types",
  cable: "Between captured devices",
  ip: "On captured interfaces, and gateways",
}

export function CaptureBlueprintDialog({
  open,
  onOpenChange,
  siteId,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  siteId?: string
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && <CaptureBody siteId={siteId} onOpenChange={onOpenChange} />}
    </Dialog>
  )
}

function CaptureBody({
  siteId,
  onOpenChange,
}: {
  siteId?: string
  onOpenChange: (o: boolean) => void
}) {
  const nav = useNavigate()
  const [site, setSite] = useState<string | null>(siteId ?? null)
  const [picked, setPicked] = useState<Set<BlueprintCaptureKind>>(
    () => new Set(KINDS)
  )
  const [asParams, setAsParams] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const sites = useQuery({
    queryKey: ["sites-picker"],
    queryFn: () => apiAll<{ id: string; name: string }>("/api/sites/"),
    staleTime: 10 * 60_000,
    enabled: !siteId,
  })
  useEffect(() => {
    const all = sites.data?.results ?? []
    if (!site && all.length === 1) setSite(all[0].id)
  }, [site, sites.data])

  const avail = useQuery({
    queryKey: ["blueprint-capture", site],
    queryFn: () =>
      api<BlueprintCaptureAvailable>(`/api/blueprints/capture/?site=${site}`),
    enabled: !!site,
  })
  const counts = avail.data?.counts
  const has = (k: BlueprintCaptureKind) => counts?.[k] !== 0
  const on = (k: BlueprintCaptureKind): boolean =>
    picked.has(k) && has(k) && (!NEEDS[k] || on(NEEDS[k]))
  const chosen = KINDS.filter(on)
  const total = chosen.reduce((n, k) => n + (counts?.[k] ?? 0), 0)
  const max = avail.data?.max_objects ?? 500

  const capture = useMutation({
    mutationFn: () =>
      api<BlueprintCapture>("/api/blueprints/capture/", {
        method: "POST",
        body: JSON.stringify({
          site_id: site,
          include: chosen,
          as_parameters: asParams,
        }),
      }),
    onSuccess: (r) => {
      putDraft({ name: r.name, description: r.description, body: r.body })
      if (r.notes.length)
        toast.warning(
          r.notes.length === 1 ? r.notes[0] : `${r.notes.length} left out`,
          r.notes.length > 1
            ? { description: r.notes.slice(0, 4).join(" ") }
            : undefined
        )
      onOpenChange(false)
      void nav({ to: "/blueprints/new", search: { draft: 1 } })
    },
    onError: (err) => setError(apiErrorMessage(err)),
  })

  return (
    <DialogContent size="lg">
      <DialogHeader>
        <DialogTitle>Save as blueprint</DialogTitle>
        <DialogDescription>
          Opens in the editor to review before it is saved.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-4">
        {!siteId && (
          <FormCombobox
            label="Site"
            required
            value={site}
            onChange={(v) => {
              setSite(v)
              setError(null)
            }}
            options={(sites.data?.results ?? []).map((s) => ({
              value: s.id,
              label: s.name,
            }))}
            placeholder="Pick a site"
          />
        )}
        {site &&
          (avail.isLoading ? (
            <Loading />
          ) : avail.isError ? (
            <QueryError error={avail.error} />
          ) : (
            <div className="grid gap-2">
              {KINDS.map((k) => {
                const need = NEEDS[k]
                const blocked = !!need && !on(need)
                const n = counts?.[k]
                return (
                  <FormCheckbox
                    key={k}
                    label={
                      <span className="whitespace-nowrap">
                        {KIND_TITLE[k]}
                        <span className="ml-1.5 text-muted-foreground tabular-nums">
                          {n ?? "…"}
                        </span>
                      </span>
                    }
                    hint={
                      blocked
                        ? `Needs ${KIND_TITLE[need].toLowerCase()}`
                        : KIND_NOTE[k]
                    }
                    checked={on(k)}
                    disabled={n === 0 || blocked}
                    onChange={(v) => {
                      const next = new Set(picked)
                      if (v) next.add(k)
                      else next.delete(k)
                      setPicked(next)
                      setError(null)
                    }}
                  />
                )
              })}
              <FormCheckbox
                className="mt-2"
                label="Ask for device types and roles when deploying"
                info="Otherwise the blueprint names them by model and slug, which must exist where it is deployed."
                checked={asParams}
                onChange={setAsParams}
                disabled={!on("device")}
              />
              <p
                className={
                  total > max
                    ? "text-[12px] text-destructive"
                    : "text-[12px] text-muted-foreground"
                }
              >
                {total > max
                  ? `${total} objects; a blueprint holds at most ${max}. Untick some.`
                  : `${total} ${total === 1 ? "object" : "objects"}`}
              </p>
            </div>
          ))}
        {error && <p className="text-[12px] text-destructive">{error}</p>}
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={() => onOpenChange(false)}>
          Cancel
        </Button>
        <Button
          writes="POST /api/blueprints/capture/"
          disabled={
            !site ||
            chosen.length === 0 ||
            total > max ||
            !avail.data ||
            capture.isPending
          }
          onClick={() => capture.mutate()}
        >
          {capture.isPending ? "Reading…" : "Open in editor"}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}
