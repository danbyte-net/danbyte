import { useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { ArrowDownUp, ChevronDown, Upload } from "lucide-react"

import { api } from "@/lib/api"
import type { IOFormat, IOTypeMeta } from "@/lib/api"
import {
  ImportActions,
  ImportOutcome,
  sourceOf,
  useImport,
} from "@/components/import-steps"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { InfoTip } from "@/components/ui/info-tip"
import { saveExport } from "@/lib/run-export"

/** A further export in the menu, under the round-trip formats - e.g. the
 * device list's SBOM. */
export interface ExtraExport {
  key: string
  label: string
  disabled?: boolean
  onSelect: () => void
}

export interface TableIOOptions {
  slug: string
  name?: string
  selectedIds?: string[]
  /** Narrow the export by model field, e.g. `{ prefix: id }` to export only a
   * prefix's IPs. */
  exportFilter?: Record<string, string>
  /** Further exports listed under the formats. */
  extraExports?: ExtraExport[]
}

/**
 * The round-trip export/import menu's parts, for a host that draws its own
 * menu: `items` go inside a `DropdownMenuContent`, `dialog` outside it (a
 * menu's content unmounts when it closes, and the import dialog must not).
 * `available` is false until the backend reports the type as IO-capable for
 * the user - then render neither.
 */
export function useTableIO({
  slug,
  name,
  selectedIds = [],
  exportFilter,
  extraExports = [],
}: TableIOOptions) {
  const [importing, setImporting] = useState(false)
  const types = useQuery({
    queryKey: ["io-types"],
    queryFn: () =>
      api<{ object_types: IOTypeMeta[] }>("/api/io/types/").then(
        (r) => r.object_types
      ),
    staleTime: 5 * 60_000,
  })
  const meta = types.data?.find((t) => t.slug === slug)
  const available = !!meta && (meta.can_export || meta.can_import)
  const ids = selectedIds.length ? selectedIds : undefined
  // The menu closes on a choice, so a toast says the file is being made.
  const save = (fmt: IOFormat) =>
    saveExport(slug, { fmt, ids, filter: exportFilter })
  const fmts: [IOFormat, string][] = [
    ["csv", "CSV (.csv)"],
    ["xlsx", "Excel (.xlsx)"],
    ["json", "JSON (.json)"],
  ]

  const items = meta && (
    <>
      {meta.can_export && (
        <>
          <DropdownMenuLabel className="text-[10px] tracking-wider uppercase">
            Export {ids ? `${ids.length} selected` : "all rows"}
          </DropdownMenuLabel>
          {fmts.map(([fmt, label]) => (
            <DropdownMenuItem key={fmt} onSelect={() => void save(fmt)}>
              {label}
            </DropdownMenuItem>
          ))}
          {extraExports.length > 0 && <DropdownMenuSeparator />}
          {extraExports.map((x) => (
            <DropdownMenuItem
              key={x.key}
              disabled={x.disabled}
              onSelect={x.onSelect}
            >
              {x.label}
            </DropdownMenuItem>
          ))}
        </>
      )}
      {meta.can_import && (
        <>
          {meta.can_export && <DropdownMenuSeparator />}
          <OutsideSet what="Imports" className="block [&>*]:w-full">
            {(blocked) => (
              <DropdownMenuItem
                disabled={blocked}
                onSelect={() => setImporting(true)}
              >
                <Upload className="h-3.5 w-3.5" /> Import…
              </DropdownMenuItem>
            )}
          </OutsideSet>
        </>
      )}
    </>
  )

  const dialog = meta && (
    <TableIODialog
      slug={slug}
      name={name}
      naturalKey={meta.natural_key}
      open={importing}
      onOpenChange={setImporting}
    />
  )

  return { available, ids, items, dialog }
}

/**
 * The round-trip *data* export/import control - distinct from the pretty
 * `Export` dropdown (share with a colleague). Exports include ids + stable keys
 * so the file can be edited and re-uploaded to update rows. Renders nothing
 * unless the backend reports this type as IO-capable for the user.
 */
export function TableIO({
  prominent = false,
  ...opts
}: TableIOOptions & {
  /** Render as a full-size header button ("Import / Export") rather than the
   * compact toolbar control. Use in page headers next to "Add …". */
  prominent?: boolean
}) {
  const io = useTableIO(opts)
  if (!io.available) return null
  const ids = io.ids

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          {prominent ? (
            <Button variant="outline" size="sm">
              <ArrowDownUp className="h-3.5 w-3.5" />
              Import / Export
              {ids && (
                <span className="ml-1 text-muted-foreground">
                  ({ids.length})
                </span>
              )}
              <ChevronDown className="h-3 w-3 opacity-60" />
            </Button>
          ) : (
            <Button variant="ghost" size="sm" className="h-6 px-2 text-xs">
              <ArrowDownUp className="mr-1 h-3 w-3" />
              Data
              {ids && (
                <span className="ml-1 text-muted-foreground">
                  ({ids.length})
                </span>
              )}
              <ChevronDown className="ml-1 h-3 w-3" />
            </Button>
          )}
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-56">
          {io.items}
        </DropdownMenuContent>
      </DropdownMenu>
      {io.dialog}
    </>
  )
}
function TableIODialog({
  slug,
  name,
  naturalKey,
  open,
  onOpenChange,
}: {
  slug: string
  name?: string
  naturalKey: string[]
  open: boolean
  onOpenChange: (o: boolean) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const job = useImport(slug, () => onOpenChange(false))

  const onPick = async (f: File | null) => {
    if (f) job.check(await sourceOf(f))
    else job.reset()
  }
  const over = !!job.run || (!!job.result && !job.result.dry_run)

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        // A run goes on without the dialog; opening it again starts afresh.
        if (!o) job.reset()
        onOpenChange(o)
      }}
    >
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            Import {name ?? slug}
            <InfoTip>
              Rows are matched by id
              {naturalKey.length > 0 && `, else by ${naturalKey.join(" + ")}`}.
              A match is updated, any other row is created. An export has the
              right columns.
            </InfoTip>
          </DialogTitle>
          <DialogDescription>
            {job.run ? job.run.input_name : "CSV, Excel or JSON file"}
          </DialogDescription>
        </DialogHeader>

        <div className="grid min-w-0 gap-4">
          {!job.run && (
            <input
              aria-label="Import file"
              ref={inputRef}
              type="file"
              accept=".csv,.json,.xlsx"
              onChange={(e) => void onPick(e.target.files?.[0] ?? null)}
              className="block w-full text-xs file:mr-3 file:rounded-md file:border file:border-border file:bg-muted file:px-3 file:py-1.5 file:text-xs"
            />
          )}

          <ImportOutcome job={job} hint="Closing this does not stop it." />

          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                job.reset()
                onOpenChange(false)
              }}
            >
              {over ? "Close" : "Cancel"}
            </Button>
            <ImportActions job={job} />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
