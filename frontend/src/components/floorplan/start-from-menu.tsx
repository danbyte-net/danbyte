import { useState } from "react"
import { ChevronDown } from "lucide-react"

import type { TrayType } from "@/lib/api"
import { useTrayTypes } from "@/lib/tray-types"
import { useMe } from "@/lib/use-me"
import { FormCombobox } from "@/components/forms"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

import type { Preset } from "./lane-edit"
import type { Lane } from "./tray-lanes"

/** More types than this are searched, not listed. */
const LISTED = 8

/** Start from: the lanes of a tray type, of a common split or of another
 * run; and, where there is a tray, save its lanes as a type. */
export function StartFromMenu({
  hasLanes,
  onLanes,
  onPreset,
  onOtherRun,
  onSaveType,
}: {
  hasLanes: boolean
  onLanes: (lanes: Lane[]) => void
  onPreset: (preset: Preset) => void
  onOtherRun: () => void
  /** Left out where what is edited is a type already. */
  onSaveType?: () => void
}) {
  const { canDo } = useMe()
  const [searching, setSearching] = useState(false)
  const types = useTrayTypes().types.filter((t) => t.lanes.length)
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm">
            Start from
            <ChevronDown />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-60">
          {types.length > 0 && (
            <>
              <DropdownMenuLabel>Tray types</DropdownMenuLabel>
              {types.length > LISTED ? (
                <DropdownMenuItem onSelect={() => setSearching(true)}>
                  Choose a tray type…
                </DropdownMenuItem>
              ) : (
                types.map((t) => (
                  <DropdownMenuItem
                    key={t.id}
                    onSelect={() => onLanes(t.lanes)}
                  >
                    <span className="truncate">{t.name}</span>
                  </DropdownMenuItem>
                ))
              )}
              <DropdownMenuSeparator />
            </>
          )}
          <DropdownMenuItem onSelect={() => onPreset("data")}>
            Power and data
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => onPreset("fiber")}>
            Power, copper, fiber
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={onOtherRun}>
            Lanes of another run…
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            disabled={!hasLanes}
            onSelect={() => onPreset("none")}
          >
            No lanes
          </DropdownMenuItem>
          {onSaveType && canDo("traytype", "add") && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={onSaveType}>
                Save as tray type…
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <ChooseType
        open={searching}
        types={types}
        onOpenChange={setSearching}
        onChoose={(t) => onLanes(t.lanes)}
      />
    </>
  )
}

function ChooseType({
  open,
  types,
  onOpenChange,
  onChoose,
}: {
  open: boolean
  types: readonly TrayType[]
  onOpenChange: (open: boolean) => void
  onChoose: (type: TrayType) => void
}) {
  const [id, setId] = useState<string | null>(null)
  const type = types.find((t) => t.id === id)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Lanes of a tray type</DialogTitle>
        </DialogHeader>
        <FormCombobox
          label="Tray type"
          value={id}
          placeholder="Choose a tray type…"
          options={types.map((t) => ({
            value: t.id,
            label: t.name,
            detail: t.lanes.map((l) => l.name).join(", "),
          }))}
          onChange={setId}
        />
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            disabled={!type}
            onClick={() => {
              if (type) onChoose(type)
              setId(null)
              onOpenChange(false)
            }}
          >
            Use these lanes
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
