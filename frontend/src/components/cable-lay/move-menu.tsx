import { ChevronDown } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

import { bundleName } from "./places"
import type { CableTarget } from "./places"

export interface MoveTo {
  id: string
  name: string
  /** Its bundles; null where cables don't lie in bundles. */
  bundles: readonly { number: number; name: string }[] | null
}

/** "Move to…" for the picked cables: the sections, under each its bundles,
 * and back to automatic. */
export function MoveMenu({
  places,
  disabled,
  onMove,
  onAutomatic,
}: {
  places: readonly MoveTo[]
  disabled: boolean
  onMove: (to: CableTarget) => void
  onAutomatic: () => void
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled}>
          Move to…
          <ChevronDown />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        {places.map((p) =>
          p.bundles ? (
            <div key={p.id} role="group" aria-label={p.name}>
              <DropdownMenuLabel className="truncate">
                {p.name}
              </DropdownMenuLabel>
              {p.bundles.map((b) => (
                <DropdownMenuItem
                  key={b.number}
                  className="pl-5"
                  onSelect={() => onMove({ section: p.id, bundle: b.number })}
                >
                  <span className="truncate">{bundleName(b)}</span>
                </DropdownMenuItem>
              ))}
              <DropdownMenuItem
                className="pl-5"
                onSelect={() => onMove({ section: p.id, bundle: "new" })}
              >
                New bundle
              </DropdownMenuItem>
            </div>
          ) : (
            <DropdownMenuItem
              key={p.id}
              onSelect={() => onMove({ section: p.id, bundle: null })}
            >
              <span className="truncate">{p.name}</span>
            </DropdownMenuItem>
          )
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={onAutomatic}>Automatic</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
