import type { ReactNode } from "react"
import {
  Cable,
  Ellipsis,
  Grid3x3,
  Image as ImageIcon,
  Layers,
  Maximize,
  PanelBottom,
  PanelRight,
  Route,
  Settings2,
} from "lucide-react"

import type { FloorPlan } from "@/lib/api"
import {
  BarButton,
  BarIconButton,
  BarMenuTrigger,
  BarTip,
  BarToggle,
} from "@/components/map-toolbar"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { HistoryButtons } from "@/components/topology/history-buttons"

import { DisplayMenu } from "./display-menu"
import type { PlanHit } from "./plan-search"
import { PlanSearch } from "./tile-search"
import type { EditorMode } from "./use-plan-edit-state"
import type { PlanViewPrefs } from "./use-plan-view-prefs"

/** Second-bar controls that move into More once the bar is too narrow for
 * all of them, so none is clipped or scrolled out of sight. While a plan is
 * edited the bar holds more, so they move sooner, and the panels' switches
 * follow them. */
const VIEWING = {
  wide: "hidden @min-[52rem]:inline-flex",
  narrow: "@min-[52rem]:hidden",
  panel: "",
}
const EDITING = {
  wide: "hidden @min-[86rem]:inline-flex",
  narrow: "@min-[86rem]:hidden",
  panel: "hidden @min-[64rem]:inline-flex",
}
/** With the Racks or Drawing switch on it too. */
const EDITING_MORE = {
  wide: "hidden @min-[96rem]:inline-flex",
  narrow: "@min-[96rem]:hidden",
  panel: "hidden @min-[74rem]:inline-flex",
}

/** The editor's second bar: find and view on the left, the panel, display
 * and file actions on the right - the topology map's split. */
export function PlanToolbar({
  plan,
  mode,
  view3d,
  canEdit,
  searchIn,
  search,
  onSearchChange,
  onPickHit,
  onFit,
  showGrid,
  onShowGridChange,
  prefs,
  hasRacks,
  drawingOpen,
  onToggleDrawing,
  backgroundControls,
  exportMenu,
  onOpenSettings,
  onOpenBackground,
  onDocumentRoutes,
  onUpdateStale,
  canUndo,
  canRedo,
  onUndo,
  onRedo,
  isDirty,
  saving,
  onSave,
  placeSlot,
  filterSlot,
}: {
  /** The plan's Filter, its saved Views and the active filter's chip. */
  filterSlot?: ReactNode
  /** Edit: the Place picker, first on the bar. */
  placeSlot?: ReactNode
  plan: FloorPlan
  mode: EditorMode
  view3d: boolean
  canEdit: boolean
  /** What Find searches: the tiles shown, the cables, trays and areas. */
  searchIn: Parameters<typeof PlanSearch>[0]["searchIn"]
  search: string
  onSearchChange: (v: string) => void
  onPickHit: (hit: PlanHit) => void
  onFit: () => void
  showGrid: boolean
  onShowGridChange: (v: boolean) => void
  prefs: PlanViewPrefs
  /** The plan holds racks - the rack table can open. */
  hasRacks: boolean
  drawingOpen: boolean
  onToggleDrawing: () => void
  /** None on a live view: its background is its source's. */
  backgroundControls?: ReactNode
  exportMenu: ReactNode
  onOpenSettings: () => void
  onOpenBackground: () => void
  /** Document routes on this plan; absent when the plan cannot. */
  onDocumentRoutes?: () => void
  /** Route every out-of-date route again; absent when none is. */
  onUpdateStale?: () => void
  canUndo: boolean
  canRedo: boolean
  onUndo: () => void
  onRedo: () => void
  isDirty: boolean
  saving: boolean
  onSave: () => void
}) {
  const { colorBy, showRacks, showObjects, setViewPref } = prefs
  const racksSwitch = colorBy !== "type" && hasRacks
  const drawingSwitch = !!plan.drawing && !view3d
  const at = !canEdit
    ? VIEWING
    : racksSwitch || drawingSwitch
      ? EDITING_MORE
      : EDITING
  const cablesShown = view3d ? prefs.show3dCables : prefs.showCableLinks
  return (
    // A container, so the overflow into More follows the bar's own width
    // (the app sidebar open or not) rather than the window's.
    <div className="@container flex h-10 shrink-0 items-center gap-2 border-b border-border px-4 lg:px-6">
      {/* What gives way when even that is not enough: never Save. */}
      <div className="flex min-w-0 items-center gap-2 overflow-x-clip">
        {placeSlot}
        {mode === "layout" && (
          <PlanSearch
            searchIn={searchIn}
            value={search}
            onChange={onSearchChange}
            onPick={onPickHit}
          />
        )}
        {filterSlot}
        <BarIconButton label="Fit to view" onClick={onFit}>
          <Maximize />
        </BarIconButton>
        <BarToggle
          pressed={showGrid}
          className={at.wide}
          onClick={() => onShowGridChange(!showGrid)}
        >
          <Grid3x3 /> Grid
        </BarToggle>
        <BarTip tip={cablesShown ? "Hide cables" : "Show cables"} shortcut="K">
          <BarToggle
            pressed={cablesShown}
            className={at.wide}
            onClick={() => prefs.toggleCables(view3d)}
          >
            <Cable /> Cables
          </BarToggle>
        </BarTip>
      </div>
      <div className="ml-auto flex shrink-0 items-center gap-2">
        {racksSwitch && (
          <BarToggle
            pressed={showRacks}
            className={at.panel}
            onClick={() => setViewPref("show_racks", !showRacks)}
          >
            <PanelBottom /> Racks
          </BarToggle>
        )}
        {drawingSwitch && (
          <BarToggle
            pressed={drawingOpen}
            className={at.panel}
            onClick={onToggleDrawing}
          >
            <Layers /> Drawing
          </BarToggle>
        )}
        <BarToggle
          pressed={showObjects}
          className={at.panel}
          onClick={() => setViewPref("show_objects", !showObjects)}
        >
          <PanelRight /> Objects
        </BarToggle>
        <DisplayMenu view3d={view3d} prefs={prefs} />
        {canEdit && backgroundControls && (
          <Popover>
            <PopoverTrigger asChild>
              <BarMenuTrigger className={at.wide}>
                <ImageIcon /> Background
              </BarMenuTrigger>
            </PopoverTrigger>
            <PopoverContent align="end" className="w-72 gap-3 p-3">
              {backgroundControls}
            </PopoverContent>
          </Popover>
        )}
        {exportMenu}
        {canEdit && (
          <BarIconButton
            label="Plan settings"
            className={at.wide}
            onClick={onOpenSettings}
          >
            <Settings2 />
          </BarIconButton>
        )}
        {/* What the wide header shows as its own buttons, gathered here
            when the header is too narrow for all of them. */}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <BarMenuTrigger
              className={
                onDocumentRoutes || onUpdateStale ? undefined : at.narrow
              }
            >
              <Ellipsis /> More
            </BarMenuTrigger>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44">
            <DropdownMenuCheckboxItem
              checked={showGrid}
              onCheckedChange={(v) => onShowGridChange(v)}
            >
              Grid
            </DropdownMenuCheckboxItem>
            <DropdownMenuCheckboxItem
              checked={cablesShown}
              onCheckedChange={() => prefs.toggleCables(view3d)}
            >
              Cables
            </DropdownMenuCheckboxItem>
            {canEdit && racksSwitch && (
              <DropdownMenuCheckboxItem
                checked={showRacks}
                onCheckedChange={(v) => setViewPref("show_racks", v)}
              >
                Racks
              </DropdownMenuCheckboxItem>
            )}
            {canEdit && drawingSwitch && (
              <DropdownMenuCheckboxItem
                checked={drawingOpen}
                onCheckedChange={onToggleDrawing}
              >
                Drawing
              </DropdownMenuCheckboxItem>
            )}
            {canEdit && (
              <DropdownMenuCheckboxItem
                checked={showObjects}
                onCheckedChange={(v) => setViewPref("show_objects", v)}
              >
                Objects
              </DropdownMenuCheckboxItem>
            )}
            {canEdit && <DropdownMenuSeparator />}
            {canEdit && backgroundControls && (
              <DropdownMenuItem onSelect={onOpenBackground}>
                <ImageIcon /> Background…
              </DropdownMenuItem>
            )}
            {canEdit && onDocumentRoutes && (
              <DropdownMenuItem onSelect={onDocumentRoutes} disabled={isDirty}>
                <Route /> Document routes…
              </DropdownMenuItem>
            )}
            {canEdit && onUpdateStale && (
              <DropdownMenuItem onSelect={onUpdateStale}>
                <Route /> Update out-of-date routes…
              </DropdownMenuItem>
            )}
            {canEdit && (
              <DropdownMenuItem onSelect={onOpenSettings}>
                <Settings2 /> Plan settings…
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
        {canEdit && (
          <HistoryButtons
            canUndo={canUndo}
            canRedo={canRedo}
            onUndo={onUndo}
            onRedo={onRedo}
          />
        )}
        {canEdit && (
          <BarButton
            variant="default"
            disabled={!isDirty || saving}
            onClick={onSave}
          >
            {saving ? "Saving…" : "Save"}
          </BarButton>
        )}
      </div>
    </div>
  )
}
