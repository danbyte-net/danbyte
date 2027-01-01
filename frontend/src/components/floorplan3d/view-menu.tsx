import { useEffect, useMemo, useState } from "react"
import {
  ArrowLeft,
  Crosshair,
  Footprints,
  Focus,
  MousePointer2,
  Rotate3d,
  Scan,
  ScanSearch,
  X,
} from "lucide-react"

import { PointerMenu, PointerMenuFooter } from "@/components/pointer-menu"
import {
  DropdownMenuCheckboxItem,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from "@/components/ui/dropdown-menu"
import { setCameraMode, useCameraMode } from "@/lib/camera-mode"
import type { CameraMode } from "@/lib/camera-mode"

import type { MenuSpot, ViewControl } from "./view-control"

export type ViewAction =
  | "select"
  | "look"
  | "walk"
  | "centre"
  | "go"
  | "straight"
  | "deselect"
  | "top"
  | "front"
  | "fit"
  | "back"

/** The view's items for a spot, in their groups: only those that can do
 * something there. */
export function viewMenuGroups(o: {
  spot: Pick<MenuSpot["spot"], "kind" | "normal">
  /** The view is a room one can walk in. */
  walk: boolean
  /** It has a whole plan to look at from a side. */
  plan: boolean
  marked: boolean
  jumps: number
}): ViewAction[][] {
  const there = o.spot.kind !== "free"
  const groups: (ViewAction | false)[][] = [
    ["select", "look", o.walk && "walk"],
    [
      there && "centre",
      there && "go",
      there && !!o.spot.normal && "straight",
      o.marked && "deselect",
    ],
    [o.plan && "top", o.plan && "front", "fit", o.jumps > 0 && "back"],
  ]
  return groups
    .map((g) => g.filter((a): a is ViewAction => a !== false))
    .filter((g) => g.length > 0)
}

const LABEL: Record<ViewAction, string> = {
  select: "Select",
  look: "Look around",
  walk: "Walk from here",
  centre: "Set centre here",
  go: "Go here",
  straight: "Look straight at this",
  deselect: "Deselect",
  top: "From above",
  front: "From the front",
  fit: "Fit all",
  back: "Back to the last view",
}
const KEY: Partial<Record<ViewAction, string>> = {
  select: "1",
  look: "2",
  walk: "3",
  deselect: "Esc",
  fit: "0",
  back: "Alt+←",
}
const ICON: Partial<Record<ViewAction, React.ReactNode>> = {
  select: <MousePointer2 />,
  look: <Rotate3d />,
  walk: <Footprints />,
  centre: <Crosshair />,
  go: <ScanSearch />,
  straight: <Focus />,
  deselect: <X />,
  fit: <Scan />,
  back: <ArrowLeft />,
}

interface ViewMenuOptions {
  view: ViewControl
  /** The view shows a whole plan. */
  plan?: boolean
  /** Starts walking at the spot; left out where one can't. */
  onWalk?: (at: MenuSpot) => void
}

function Items({
  view,
  plan = false,
  onWalk,
  at,
  only,
}: ViewMenuOptions & {
  at: MenuSpot
  /** Leaves out the items for the spot (the object menu shows them). */
  only?: "spot" | "rest"
}) {
  const mode = useCameraMode()
  const run = (a: ViewAction) => {
    const nav = view.nav
    switch (a) {
      case "select":
      case "look":
        return setCameraMode(a satisfies CameraMode)
      case "walk":
        return onWalk?.(at)
      case "centre":
        return nav?.setCentre(at.spot.point)
      case "go":
        return nav?.goTo(at.spot)
      case "straight":
        return nav?.lookAt(at.spot)
      case "deselect":
        return view.deselect?.()
      case "top":
      case "front":
        return nav?.fitFrom(a)
      case "fit":
        return nav?.fitAll()
      case "back":
        return void nav?.back()
    }
  }
  const groups = viewMenuGroups({
    spot: at.spot,
    walk: !!onWalk,
    plan,
    marked: !!view.deselect,
    jumps: view.jumps,
  }).filter((g) => {
    const spot = g.some((a) => a === "centre" || a === "deselect")
    return !only || (only === "spot") === spot
  })
  return groups.map((g, i) => (
    <div key={g[0]} role="group">
      {i > 0 && <DropdownMenuSeparator />}
      {g.map((a) =>
        a === "select" || a === "look" ? (
          <DropdownMenuCheckboxItem
            key={a}
            checked={mode === a}
            onSelect={() => run(a)}
          >
            {ICON[a]}
            {LABEL[a]}
            <DropdownMenuShortcut>{KEY[a]}</DropdownMenuShortcut>
          </DropdownMenuCheckboxItem>
        ) : (
          <DropdownMenuItem key={a} onSelect={() => run(a)}>
            {ICON[a] ?? <span className="size-4" />}
            {LABEL[a]}
            {KEY[a] && <DropdownMenuShortcut>{KEY[a]}</DropdownMenuShortcut>}
          </DropdownMenuItem>
        )
      )}
    </div>
  ))
}

/** What the view adds to the menu of a port, a bay or a part. */
function Footer(o: ViewMenuOptions) {
  const at = o.view.asked
  if (!at) return null
  return (
    <>
      <DropdownMenuSeparator />
      <Items {...o} at={at} only="spot" />
      <DropdownMenuSub>
        <DropdownMenuSubTrigger inset>View</DropdownMenuSubTrigger>
        <DropdownMenuSubContent className="w-56">
          <Items {...o} at={at} only="rest" />
        </DropdownMenuSubContent>
      </DropdownMenuSub>
    </>
  )
}

/**
 * The menu at the mouse of a 3D view: what a click does, the ways to go from
 * the spot that was clicked, and the views to jump to. Opened by a
 * right-click that is no drag, or the menu key (`ViewControl.askMenu`).
 *
 * `children` are the menus of the objects in the view: each gets the same
 * items under its own.
 */
export function ViewMenu({
  children,
  ...o
}: ViewMenuOptions & { children?: React.ReactNode }) {
  const { view, plan, onWalk } = o
  const [menu, setMenu] = useState<MenuSpot | null>(null)
  useEffect(() => {
    view.openMenu = setMenu
    return () => {
      view.openMenu = null
    }
  }, [view])
  const footer = useMemo(
    () => <Footer view={view} plan={plan} onWalk={onWalk} />,
    [view, plan, onWalk]
  )
  return (
    <>
      <PointerMenu menu={menu} onClose={() => setMenu(null)} label="View">
        {(at) => <Items {...o} at={at} />}
      </PointerMenu>
      <PointerMenuFooter value={footer}>{children}</PointerMenuFooter>
    </>
  )
}
