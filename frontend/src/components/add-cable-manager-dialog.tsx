import { useMemo, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Plus } from "lucide-react"
import { toast } from "sonner"

import { useMe } from "@/lib/use-me"
import { CabinetPicker } from "@/components/cabinet-picker"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import {
  PathwayEditor,
  usePathwayRights,
  usePathwayWrites,
  usePathways,
} from "@/components/rack-pathways-pane"
import { RackPicker } from "@/components/rack-picker"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

const PRESET = { kind: "horizontal", face: "front" } as const

/** Adds a cable manager from the list of them all: pick the rack, then the
 * model and its units. A cabinet has wiring ducts, drawn on its plate. */
export function AddCableManagerDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>Add cable manager</DialogTitle>
        </DialogHeader>
        {open && <Steps onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function Steps({ onDone }: { onDone: () => void }) {
  const { canDo } = useMe()
  const cabinets = canDo("cabinet", "change")
  const [where, setWhere] = useState<"rack" | "cabinet">("rack")
  const [rack, setRack] = useState<string | null>(null)
  const [cabinet, setCabinet] = useState<string | null>(null)
  return (
    <div className="grid gap-4">
      {cabinets && (
        <SegmentedTabs
          label="Where"
          value={where}
          onValueChange={setWhere}
          items={[
            { value: "rack", label: "In a rack" },
            { value: "cabinet", label: "In a cabinet" },
          ]}
        />
      )}
      {where === "rack" ? (
        <>
          <div className="lg:w-[29rem]">
            <RackPicker value={rack} onChange={setRack} required />
          </div>
          {rack && <InRack key={rack} rackId={rack} onDone={onDone} />}
        </>
      ) : (
        <div className="grid gap-4 lg:w-[29rem]">
          <CabinetPicker value={cabinet} onChange={setCabinet} required />
          <p className="text-sm text-muted-foreground">
            A cabinet has wiring ducts. You draw them on its plate.
          </p>
          <div className="flex justify-end">
            {cabinet ? (
              <Button asChild>
                <Link
                  to="/cabinets/$id"
                  params={{ id: cabinet }}
                  search={{ plate: "ducts" }}
                >
                  Open the plate
                </Link>
              </Button>
            ) : (
              <Button disabled>Open the plate</Button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function InRack({ rackId, onDone }: { rackId: string; onDone: () => void }) {
  const qc = useQueryClient()
  const owner = useMemo(() => ({ rackId }), [rackId])
  const q = usePathways(owner)
  const rights = usePathwayRights("rack")
  const { overlay, invalidate } = usePathwayWrites(owner)
  const saved = () => {
    void invalidate()
    void qc.invalidateQueries({ queryKey: ["cable-managers"] })
    void qc.invalidateQueries({ queryKey: ["rack-scene", rackId] })
  }
  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return null
  // What its kit has room for and nobody added yet.
  const own = q.data.items.filter(
    (p) => p.kind === "vertical" && p.addon && p.hidden && rights.canOverlay(p)
  )
  return (
    <>
      {own.length > 0 && (
        <div className="grid gap-1.5">
          <span className="text-sm font-medium">Made for this rack</span>
          <div className="flex flex-wrap gap-2">
            {own.map((p) => (
              <Button
                key={p.key}
                type="button"
                size="sm"
                variant="outline"
                disabled={overlay.isPending}
                onClick={() =>
                  overlay.mutate(
                    { p, body: { hidden: false } },
                    {
                      onSuccess: () => {
                        toast.success(`${p.label} added`)
                        saved()
                      },
                    }
                  )
                }
              >
                <Plus className="h-3.5 w-3.5" /> {p.label}
              </Button>
            ))}
          </div>
        </div>
      )}
      <PathwayEditor
        owner={owner}
        level="rack"
        pathway={null}
        preset={PRESET}
        defaultFill={q.data.fill_limit_pct}
        managersOnly
        onCancel={onDone}
        onSaved={() => {
          saved()
          onDone()
        }}
      />
    </>
  )
}
