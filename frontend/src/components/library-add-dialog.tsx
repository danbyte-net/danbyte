import { useEffect, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"

import type { LibraryAddResult, LibrarySource, LibraryType } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { addTypes } from "@/lib/library-browser"
import { FormCheckbox } from "@/components/forms/checkbox"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

/** What an import made, by the importer's key: one, several. */
const PARTS: Record<string, [string, string]> = {
  interfaces: ["interface", "interfaces"],
  console_ports: ["console port", "console ports"],
  console_server_ports: ["console server port", "console server ports"],
  aux_ports: ["aux port", "aux ports"],
  power_ports: ["power port", "power ports"],
  power_outlets: ["power outlet", "power outlets"],
  rear_ports: ["rear port", "rear ports"],
  front_ports: ["front port", "front ports"],
  module_bays: ["module bay", "module bays"],
  device_bays: ["device bay", "device bays"],
  inventory_items: ["inventory item", "inventory items"],
}

export function madeText(created: Record<string, number>): string {
  const parts = Object.entries(created)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => {
      const words = (PARTS as Partial<typeof PARTS>)[k]
      return `${n} ${words ? words[n === 1 ? 0 : 1] : k.replaceAll("_", " ")}`
    })
  return parts.length ? parts.join(", ") : "no ports or bays"
}

const names = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`

/** Add community types from the library: what to add, two choices, then what
 * came of it. */
export function LibraryAddDialog({
  types,
  source,
  catalogUrl,
  onClose,
  onAdded,
}: {
  /** What to add; null while closed. */
  types: LibraryType[] | null
  source: LibrarySource
  catalogUrl: string
  onClose: () => void
  /** Some were added: the ticks can go. */
  onAdded: () => void
}) {
  const qc = useQueryClient()
  const [images, setImages] = useState(false)
  const [stack, setStack] = useState(false)
  const [done, setDone] = useState(0)
  const [results, setResults] = useState<LibraryAddResult[] | null>(null)

  useEffect(() => {
    if (!types) return
    setImages(false)
    setStack(false)
    setDone(0)
    setResults(null)
  }, [types])

  const add = useMutation({
    mutationFn: () =>
      addTypes(types ?? [], {
        source,
        catalogUrl,
        stackPositions: stack,
        images,
        onProgress: setDone,
      }),
    onSuccess: (r) => {
      setResults(r)
      if (r.some((x) => x.ok)) {
        for (const key of [
          "library-types",
          "device-types",
          "device-types-picker",
          "module-types",
          "manufacturers",
          "catalyst-models",
          "servicenow-models",
        ])
          void qc.invalidateQueries({ queryKey: [key] })
        onAdded()
      }
    },
    onError: (e) => apiErrorToast(e),
  })

  const n = types?.length ?? 0
  const one = n === 1 ? types?.[0] : undefined
  const devices = types?.some((t) => t.kind === "device") ?? false
  const ported = types?.some((t) => t.kind === "device" && t.ports > 0) ?? false
  const ok = results?.filter((r) => r.ok) ?? []
  const failed = results?.filter((r) => !r.ok) ?? []
  // The library doesn't say which modules fit a chassis, so none is offered:
  // the maker's modules are one click away instead.
  const withBays = ok.find((r) => (r.type?.created.module_bays ?? 0) > 0)
  const maker = withBays
    ? types?.find((t) => t.id === withBays.id)?.vendor
    : undefined

  return (
    <Dialog
      open={!!types}
      onOpenChange={(o) => {
        if (!o && !add.isPending) onClose()
      }}
    >
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>
            {results
              ? failed.length === 0
                ? `Added ${names(ok.length, "type", "types")}`
                : `Added ${ok.length} of ${results.length}`
              : n === 1
                ? `Add ${types?.[0].model}`
                : `Add ${n} types`}
          </DialogTitle>
        </DialogHeader>

        {!results ? (
          <div className="space-y-3">
            {one && (
              <p className="text-sm text-muted-foreground">
                {[
                  one.vendor,
                  one.part_number !== one.model && one.part_number,
                  one.u_height && `${one.u_height}U`,
                  one.ports && names(one.ports, "port", "ports"),
                  one.bays && names(one.bays, "bay", "bays"),
                ]
                  .filter(Boolean)
                  .join(", ")}
              </p>
            )}
            {n > 1 && (
              <p className="text-sm text-muted-foreground">
                {types
                  ?.slice(0, 6)
                  .map((t) => t.model)
                  .join(", ")}
                {n > 6 && ` and ${n - 6} more`}
              </p>
            )}
            {devices && source === "server" && (
              <FormCheckbox
                label="Get pictures"
                checked={images}
                onChange={setImages}
                disabled={add.isPending}
                info="Front and rear pictures from the community project on GitHub, where it has them. They are not part of the library."
              />
            )}
            {ported && (
              <FormCheckbox
                label="Used in stacks"
                checked={stack}
                onChange={setStack}
                disabled={add.isPending}
                info="Port names take the member's number: Gi1/0/1 becomes Gi2/0/1 on the second switch of a stack."
              />
            )}
          </div>
        ) : (
          <div className="max-h-96 space-y-3 overflow-auto text-sm">
            <ul className="divide-y divide-border">
              {[...failed, ...ok].map((r) => (
                <li key={r.id} className="space-y-0.5 py-2 first:pt-0">
                  <div className="flex items-center gap-2">
                    {r.type ? (
                      <Link
                        to={
                          r.type.kind === "module"
                            ? "/module-types/$id"
                            : "/device-types/$id"
                        }
                        params={{ id: r.type.id }}
                        className="link font-medium"
                        onClick={onClose}
                      >
                        {r.type.name}
                      </Link>
                    ) : (
                      <span className="font-medium">{r.name || r.id}</span>
                    )}
                    {!r.ok && <Badge variant="destructive">Not added</Badge>}
                  </div>
                  <p className="text-muted-foreground">
                    {r.type ? `With ${madeText(r.type.created)}.` : r.error}
                  </p>
                  {r.type?.notes.map((note) => (
                    <p key={note} className="text-xs text-muted-foreground">
                      {note}
                    </p>
                  ))}
                </li>
              ))}
            </ul>
          </div>
        )}

        <DialogFooter>
          {results ? (
            <>
              {maker && (
                <Button size="sm" variant="outline" asChild>
                  <Link
                    to="/settings/device-library/browse"
                    search={{ tab: "types", vendor: maker, kind: "module" }}
                    onClick={onClose}
                  >
                    Modules by {maker}
                  </Link>
                </Button>
              )}
              <Button size="sm" onClick={onClose}>
                Done
              </Button>
            </>
          ) : (
            <>
              <Button
                size="sm"
                variant="outline"
                onClick={onClose}
                disabled={add.isPending}
              >
                Cancel
              </Button>
              <Button
                writes="POST /api/model-packs/library/add/"
                size="sm"
                onClick={() => add.mutate()}
                disabled={add.isPending}
              >
                {add.isPending
                  ? n > 1
                    ? `Adding ${done} of ${n}…`
                    : "Adding…"
                  : n > 1
                    ? `Add ${n}`
                    : "Add"}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
