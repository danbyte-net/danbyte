import { ChevronDown } from "lucide-react"

import { bundleName } from "@/components/cable-lay/places"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

import { bundlesOf, canLeave, toInside } from "./manager-edit"
import type { ManagerCables, ManagerDraft, WayOut } from "./manager-edit"

/** "Move to…" for the picked cables: what at least one of them may use. */
export function MoveCablesMenu({
  m,
  draft,
  picked,
  onOpening,
  onOut,
  onInside,
  onAutomatic,
}: {
  m: ManagerCables
  draft: ManagerDraft
  picked: ReadonlySet<string>
  onOpening: (name: string) => void
  onOut: (out: WayOut, bundle: number | "new" | null) => void
  onInside: () => void
  onAutomatic: () => void
}) {
  const sides = new Set(
    m.cables
      .filter((c) => picked.has(c.id))
      .flatMap((c) => c.ends.map((e) => e.side))
  )
  const outs = m.ways_out.filter((o) =>
    [...picked].some(canLeave(m, draft, o.way_out))
  )
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" disabled={!picked.size}>
          Move to…
          <ChevronDown />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-52">
        {(["top", "bottom"] as const).map((side) => {
          const gaps = m.openings.filter((o) => o.side === side)
          return (
            sides.has(side) &&
            gaps.length > 0 && (
              <DropdownMenuSub key={side}>
                <DropdownMenuSubTrigger>
                  {side === "top"
                    ? "Opening at the top"
                    : "Opening at the bottom"}
                </DropdownMenuSubTrigger>
                <DropdownMenuSubContent className="max-h-80 overflow-y-auto">
                  {gaps.map((o) => (
                    <DropdownMenuItem
                      key={o.name}
                      onSelect={() => onOpening(o.name)}
                    >
                      {o.label}
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuSubContent>
              </DropdownMenuSub>
            )
          )
        })}
        {outs.map((o) => (
          <DropdownMenuSub key={o.way_out}>
            <DropdownMenuSubTrigger>{o.label}</DropdownMenuSubTrigger>
            <DropdownMenuSubContent className="max-h-80 overflow-y-auto">
              {bundlesOf(m, draft, o.way_out).map((b) => (
                <DropdownMenuItem
                  key={b.number}
                  onSelect={() => onOut(o.way_out, b.number)}
                >
                  <span className="truncate">{bundleName(b)}</span>
                </DropdownMenuItem>
              ))}
              <DropdownMenuItem onSelect={() => onOut(o.way_out, "new")}>
                New bundle
              </DropdownMenuItem>
            </DropdownMenuSubContent>
          </DropdownMenuSub>
        ))}
        {toInside(m, draft, [...picked]) !== draft && (
          <DropdownMenuItem onSelect={onInside}>
            Stay between its ports
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={onAutomatic}>Automatic</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
