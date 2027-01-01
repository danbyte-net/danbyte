import { useEffect, useMemo, useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Search, Upload } from "lucide-react"

import { api } from "@/lib/api"
import type { LibraryPack, ModelPackLibrary } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { ModelPackInstallDialog } from "@/components/model-pack-install-dialog"
import { cn } from "@/lib/utils"

import { coveredByBundle, defaultPacks, filterPacks } from "./steps"
import type { SetupController } from "./use-setup"

/** Device library (tenant): pick packs from the public library; they
 * install in the background (`auto`). Offline: upload a .zip instead. */
export function LibraryStep({ c }: { c: SetupController }) {
  const { draft, update, errors } = c
  const [q, setQ] = useState("")
  const [upload, setUpload] = useState(false)
  const lib = useQuery({
    queryKey: ["model-packs", "library"],
    queryFn: () => api<ModelPackLibrary>("/api/model-packs/library/"),
    staleTime: 5 * 60_000,
  })
  const packs = useMemo(
    () => (lib.data && !lib.data.offline ? lib.data.packs : []),
    [lib.data]
  )

  // Preselect the starter bundle once, the first time the list arrives.
  const seeded = useRef(false)
  useEffect(() => {
    if (seeded.current || !packs.length) return
    seeded.current = true
    if (!draft.packs.length && !Object.keys(draft.startedPacks).length)
      update({ packs: defaultPacks(packs) })
  }, [packs, draft.packs.length, draft.startedPacks, update])

  if (lib.isError) return <QueryError error={lib.error} />
  if (lib.isLoading || !lib.data) return <Loading />

  if (lib.data.offline)
    return (
      <>
        <EmptyState title="The library needs internet access">
          <p>{lib.data.detail}</p>
          {lib.data.can_install && (
            <Button
              writes="POST /api/model-packs/"
              size="sm"
              variant="outline"
              className="mt-3"
              onClick={() => setUpload(true)}
            >
              <Upload className="h-3.5 w-3.5" /> Upload .zip…
            </Button>
          )}
        </EmptyState>
        <ModelPackInstallDialog open={upload} onOpenChange={setUpload} />
      </>
    )

  const covered = coveredByBundle(draft.packs, packs)
  const rows = filterPacks(packs, q)
  const toggle = (id: string, on: boolean) =>
    update({
      packs: on ? [...draft.packs, id] : draft.packs.filter((p) => p !== id),
    })

  return (
    <div className="space-y-3">
      <div className="relative">
        <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <Input
          aria-label="Search packs"
          placeholder="Search packs…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="pl-8"
        />
      </div>
      {rows.length === 0 ? (
        <EmptyState title="No packs match." />
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {rows.map((p) => (
            <PackRow
              key={p.id}
              pack={p}
              picked={draft.packs.includes(p.id)}
              started={p.id in draft.startedPacks}
              inBundle={covered.has(p.id)}
              error={errors[`pack:${p.id}`]}
              onToggle={(on) => toggle(p.id, on)}
            />
          ))}
        </ul>
      )}
    </div>
  )
}

function PackRow({
  pack,
  picked,
  started,
  inBundle,
  error,
  onToggle,
}: {
  pack: LibraryPack
  picked: boolean
  started: boolean
  inBundle: boolean
  error?: string
  onToggle: (on: boolean) => void
}) {
  const have = pack.status === "installed"
  const locked = have || started || !!pack.refused || (inBundle && !picked)
  const id = `setup-pack-${pack.id}`
  return (
    <li
      className={cn("flex items-start gap-3 px-3 py-2", locked && "opacity-70")}
    >
      <Checkbox
        id={id}
        className="mt-0.5"
        checked={picked || inBundle || have || started}
        disabled={locked}
        onCheckedChange={(v) => onToggle(v === true)}
        aria-label={pack.name}
      />
      <label htmlFor={id} className="min-w-0 flex-1 cursor-pointer">
        <span className="flex items-center gap-1.5">
          <span className="truncate text-sm font-medium">{pack.name}</span>
          {pack.kind === "bundle" && <Badge variant="secondary">Bundle</Badge>}
        </span>
        <span className="line-clamp-1 text-xs text-muted-foreground">
          {pack.refused || pack.description || `${pack.types} types`}
        </span>
        {error && (
          <span className="block text-xs text-destructive">{error}</span>
        )}
      </label>
      <span className="flex shrink-0 items-center gap-1.5">
        <span className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">
          {pack.types} types
        </span>
        {have ? (
          <Badge variant="success">Installed</Badge>
        ) : pack.status === "update_available" ? (
          <Badge variant="info">Update</Badge>
        ) : started ? (
          <Badge variant="secondary">Started</Badge>
        ) : inBundle && !picked ? (
          <Badge variant="outline">In bundle</Badge>
        ) : null}
      </span>
    </li>
  )
}
