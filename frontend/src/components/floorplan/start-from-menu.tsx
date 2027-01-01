import { useState } from "react"
import type { ReactNode } from "react"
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
import { LanesPicture, START } from "./lane-pictures"
import type { Lane } from "./tray-lanes"

/** More types than this are searched, not listed. */
const LISTED = 8

/** A choice with its picture. */
function Choice({
  label,
  text,
  picture,
  disabled,
  onSelect,
}: {
  label: string
  text?: string
  picture: ReactNode
  disabled?: boolean
  onSelect: () => void
}) {
  return (
    <DropdownMenuItem
      aria-label={label}
      className="gap-3 py-1"
      disabled={disabled}
      onSelect={onSelect}
    >
      {/* At its own size: a menu makes its icons small. */}
      <span className="shrink-0 [&_svg]:h-[50px]! [&_svg]:w-[88px]!">
        {picture}
      </span>
      <span className="grid min-w-0">
        <span className="truncate">{label}</span>
        {text && <span className="text-xs text-muted-foreground">{text}</span>}
      </span>
    </DropdownMenuItem>
  )
}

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
        <DropdownMenuContent align="end" className="w-88">
          {types.length > 0 && (
            <>
              <DropdownMenuLabel>Tray types</DropdownMenuLabel>
              {types.length > LISTED ? (
                <DropdownMenuItem onSelect={() => setSearching(true)}>
                  Choose a tray type…
                </DropdownMenuItem>
              ) : (
                types.map((t) => (
                  <Choice
                    key={t.id}
                    label={t.name}
                    text={t.lanes.map((l) => l.name).join(", ")}
                    picture={<LanesPicture lanes={t.lanes} />}
                    onSelect={() => onLanes(t.lanes)}
                  />
                ))
              )}
              <DropdownMenuSeparator />
            </>
          )}
          <Choice
            label="Power and data"
            text="Power by itself, the rest in round bundles"
            picture={START.data}
            onSelect={() => onPreset("data")}
          />
          <Choice
            label="Power, copper, fiber"
            text="One lane for each kind of cable"
            picture={START.fiber}
            onSelect={() => onPreset("fiber")}
          />
          <Choice
            label="Lanes of another run…"
            text="Without its cables"
            picture={START.run}
            onSelect={onOtherRun}
          />
          <Choice
            label="No lanes"
            picture={START.none}
            disabled={!hasLanes}
            onSelect={() => onPreset("none")}
          />
          {hasLanes && (
            <p className="border-t border-border px-2 pt-2 pb-1 text-xs text-muted-foreground">
              Replaces the lanes you have, and cables moved by hand.
            </p>
          )}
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
