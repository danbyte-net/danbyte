import type { ReactNode, RefObject } from "react"
import { PanelRight } from "lucide-react"

import type {
  FloorPlan,
  FloorPlanCablePath,
  FloorPlanLiveState,
  FloorplanPopoverConfig,
  FloorPlanTile,
  FloorPlanTray,
  FloorPlanWall,
} from "@/lib/api"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

import { CadLayer } from "./cad-layer"
import type { CadSource } from "./cad-layer"
import type { CadTheme } from "./cad-colour"
import { CadPanel } from "./cad-panel"
import { CalibrateBar, CalibrateMarks } from "./cad-calibrate"
import type { CadCalibration } from "./cad-calibrate"
import { CabinetPanel } from "./cabinet-panel"
import type { CableRoute, CableStub } from "./cable-draw"
import { CablePopover, useCablePopover } from "./cable-popover"
import { CanvasHints } from "./canvas-hints"
import { FloorCanvas, tileIsZone } from "./floor-canvas"
import { BESIDE_LEVELS } from "./level-mode"
import type { OnionSkin } from "./onion-layer"
import type { BuildingView } from "./building-frame"
import type {
  FloorCanvasApi,
  FloorCanvasProps,
  PaletteEntry,
} from "./floor-canvas"
import { LinkedObjectLink } from "./linked-object-link"
import { OutlinePanel, OutlinePreview } from "./outline-tool"
import type { OutlineDetect } from "./outline-tool"
import { isLiveView, viewBackgroundFrame, viewMask } from "./snapshot"
import { LineUpPreview } from "./line-up-row"
import type { LineUp } from "./line-up-row"
import { SelectionBar } from "./selection-bar"
import { TilePopover, shownCard } from "./tile-popover"
import type { useTilePopover } from "./tile-popover"
import type { CadDrawingState } from "./use-cad-drawing"
import type { PlanCapacity } from "./use-plan-capacity"
import type { PlanShape } from "./shapes"
import type { PlanEditState } from "./use-plan-edit-state"
import type { ShapeEdits } from "./use-shape-edits"
import type { PlanViewPrefs } from "./use-plan-view-prefs"
import { usePlanCallouts } from "./use-plan-callouts"
import type { StructureEdits } from "./use-structure-edits"
import { structureLists } from "./structure"
import type { RaisedRow } from "./structure"
import type { TileEdits } from "./use-tile-edits"

/** Arms the canvas's drag-rect painter while drawing a raised-floor area -
 * the ghost rect reuses the palette machinery, nothing else reads this. */
const AREA_PSEUDO_ENTRY = {
  key: "structure:raised-floor",
  kind: "tile_type",
  id: "raised-floor",
  name: "Raised floor",
  color: "#71717a",
  icon: "",
  defaultWidth: 4,
  defaultHeight: 3,
  isZone: false,
  hasFov: false,
} as const satisfies PaletteEntry

/** The 2D plan: the canvas with its layers wired to the editor, and what
 * floats over it - the drawing's panel and badges, the bulk bar, the
 * drawing hints, the tile popover and a cabinet's panel. */
export function PlanCanvas({
  plan,
  shownTiles,
  shownShapes,
  shapeEdits,
  onOpenShape,
  canEdit,
  ed,
  edits,
  structure,
  prefs,
  liveState,
  trays,
  walls,
  areas,
  cablePaths,
  cableRoutes,
  cablePreviews,
  cableStubs,
  tileTypes,
  roles,
  popover,
  popoverFields,
  panelTileId,
  capacity,
  racksOpen,
  colorLegend,
  canvasApi,
  exportRef,
  cad,
  cadSource,
  cadPxPerMm,
  calibration,
  theme,
  openTile,
  clickTile = openTile,
  onDropRows,
  selectionToolbar,
  overlays,
  lineUp,
  onLineUp,
  onSnapshotRect,
  onSnapshotShape,
  lockedIds,
  trayPick,
  onOpenLanes,
  tilePick,
  onConnectTile,
  emptyActions,
  structureToolbar,
  onRerouteCable,
  onOpenCable,
  outline,
  onion = null,
  building,
  filter,
}: {
  /** The plan's filter: the tiles and areas it keeps (null: off), Hide
   * others, and what the rooms' facts count under it. */
  filter?: {
    ids: ReadonlySet<string> | null
    hide: boolean
    areaIds: ReadonlySet<string> | null
    factKey: (tile: FloorPlanTile) => string | undefined
  }
  /** Another level of an aligned floor plan, faintly under this one. */
  onion?: OnionSkin | null
  /** A level of a building: what its view opens on and keeps. */
  building?: BuildingView | null
  /** A cable clicked: its panel opens and it is traced; null clears. */
  onOpenCable: (cableId: string | null) => void
  /** Edit, the Detect outline tool in hand: its picks, preview and card. */
  outline?: OutlineDetect
  /** Edit: "Re-route" on an out-of-date route's popover. */
  onRerouteCable?: (cableId: string) => void
  /** Edit: floats above the selected wall, door, tray or raised floor. */
  structureToolbar?: ReactNode
  /** The right-click menu on empty plan space. */
  emptyActions?: FloorCanvasProps["emptyActions"]
  /** Picking a cable's trays on the plan ("After placing"). */
  trayPick?: FloorCanvasProps["trayPick"]
  onOpenLanes?: FloorCanvasProps["onOpenLanes"]
  /** Picking objects to connect to on the plan (Connect to…). */
  tilePick?: FloorCanvasProps["tilePick"]
  /** Edit: "Connect to…" on a tile's menu. */
  onConnectTile?: FloorCanvasProps["onConnectTile"]
  /** Edit, the Snapshot tool in hand: the dragged rectangle. */
  onSnapshotRect?: FloorCanvasProps["onSnapshotRect"]
  /** Edit: "Snapshot this room…" on an area's menu. */
  onSnapshotShape?: FloorCanvasProps["onSnapshotShape"]
  /** Line up row, while it is open: its new places are drawn. */
  lineUp?: LineUp | null
  onLineUp?: (ids: string[]) => void
  /** A live view's rows crossing its edge: shown, not editable here. */
  lockedIds?: ReadonlySet<string>
  /** Edit: rows dragged from the Place picker or the unplaced list. */
  onDropRows?: FloorCanvasProps["onDropRows"]
  /** Edit: floats above the selection. */
  selectionToolbar?: ReactNode
  /** Drawn over the canvas: the room prompt, the empty floor's guidance. */
  overlays?: ReactNode
  plan: FloorPlan
  shownTiles: FloorPlanTile[]
  /** The areas and labels on show. */
  shownShapes: PlanShape[]
  shapeEdits: ShapeEdits
  /** Viewing: an area or label clicked. */
  onOpenShape: (shape: PlanShape) => void
  canEdit: boolean
  ed: PlanEditState
  edits: TileEdits
  structure: StructureEdits
  prefs: PlanViewPrefs
  liveState: FloorPlanLiveState | null
  trays: FloorPlanTray[]
  walls: FloorPlanWall[]
  areas: RaisedRow[]
  cablePaths: FloorPlanCablePath[]
  /** Each cable's route (use-cable-routes.ts). */
  cableRoutes: ReadonlyMap<string, CableRoute>
  /** Routes computed but not saved, drawn dotted. */
  cablePreviews?: ReadonlyMap<string, CableRoute>
  /** Cables with one end on this plan, drawn as stubs. */
  cableStubs?: readonly CableStub[]
  tileTypes: Parameters<typeof SelectionBar>[0]["tileTypes"]
  roles: Parameters<typeof SelectionBar>[0]["roles"]
  popover: ReturnType<typeof useTilePopover>
  popoverFields: FloorplanPopoverConfig["fields"]
  /** The tile whose detail panel is open: a hover shows no card for it. */
  panelTileId?: string | null
  capacity: PlanCapacity
  racksOpen: boolean
  colorLegend: ReactNode
  canvasApi: RefObject<FloorCanvasApi | null>
  exportRef: RefObject<HTMLDivElement | null>
  cad: CadDrawingState
  cadSource: CadSource
  cadPxPerMm: number
  calibration: CadCalibration
  theme: CadTheme
  openTile: (tile: FloorPlanTile) => void
  /** A plain click while viewing, when that is not the same as opening. */
  clickTile?: (tile: FloorPlanTile) => void
}) {
  // A live view made from a room: outside the room reads dimmed.
  const mask = viewMask(plan)
  const {
    tiles,
    selectedId,
    setSelectedId,
    armed,
    areaArmed,
    selectedAreaId,
    setSelectedAreaId,
    selectedWallId,
    setSelectedWallId,
    doorArmed: doorArmedState,
    selectedDoor,
    setSelectedDoor,
    structSel,
    setStructSel,
    areaSel,
    setAreaSel,
    multiSel,
    setMultiSel,
    showGrid,
    drawingOpen,
    setDrawingOpen,
    cabinetTileId,
    setCabinetTileId,
    setDeepTile,
    highlightCableIds,
    setHighlightCableIds,
    trayEditMode,
    setTrayEditMode,
    mode,
    selectedTrayId,
    setSelectedTrayId,
    drawPoints,
    draft,
    tool,
    selectedShapeId,
  } = ed
  const {
    changeTile,
    changeTileGuarded,
    moveSelectionBy,
    rotateSelectionTurn,
    createAt,
    deleteTile,
    setTileFacing,
  } = edits
  const { createAreaAt, addDrawPoint, finishDraw } = structure
  // The Door tool holds the door arm while it is in hand.
  const doorArmed = doorArmedState || tool === "door"
  const {
    colorBy,
    labelFit,
    showFov,
    showCoverage,
    fovRacksBlock,
    showZoneLabels,
    showPhotoOutlines,
    objectSize,
    iconTiles,
    tileIcons,
    areaNames,
    callouts,
    directionLines,
    detail,
    muteBackground,
    showTrays,
    showCableLinks,
    cableColorBy,
    showCableLabels,
    bundleCables,
    setViewPref,
  } = prefs
  // The cable popover: a hover previews a run, a click pins it.
  const cablePopover = useCablePopover()
  // The lines under the callouts' names, while callouts are on.
  const calloutLines = usePlanCallouts(plan.id, callouts === "auto")

  // The panel follows its tile - its label as edited, and gone with the
  // tile, its cabinet link or its eye.
  const cabinetPanelTile =
    shownTiles.find(
      (t) => t.id === cabinetTileId && t.linked?.kind === "cabinet"
    ) ?? null

  return (
    <>
      <FloorCanvas
        plan={plan}
        onion={onion}
        building={building}
        tiles={shownTiles}
        selectedId={selectedId}
        editable={canEdit}
        showGrid={showGrid}
        armed={
          mode === "structure"
            ? areaArmed === "rect"
              ? AREA_PSEUDO_ENTRY
              : null
            : armed
        }
        onSelect={(id) => {
          setSelectedId(id)
          // A plain click always collapses the multi-selection - it
          // means "work with THIS one now".
          setMultiSel((prev) => (prev.size ? new Set() : prev))
          // Editing, the inspector is the selected tile's panel: no card
          // over it. Else a click pins the card (the pointer is already over
          // the tile, so the hook has the anchor point) and the background
          // dismisses it.
          if (canEdit || !id || !popover.pinCurrent()) popover.close()
        }}
        multiSelectedIds={multiSel}
        onToggleSelect={(tid) => {
          setMultiSel((prev) => {
            // The tile selected by a plain click is the first of
            // the selection a Shift- or Ctrl/⌘-click grows.
            const next = new Set(
              prev.size === 0 && selectedId && selectedId !== tid
                ? [selectedId]
                : prev
            )
            if (next.has(tid)) next.delete(tid)
            else next.add(tid)
            // Exactly one tile selected → open the full inspector
            // (Linked object, facing, label…); the bulk bar alone
            // is a dead end for per-tile work like linking.
            setSelectedId(next.size === 1 ? [...next][0] : null)
            return next
          })
        }}
        onMarquee={(rect) => {
          // Non-zone tiles intersecting the sweep join the selection.
          const hit = shownTiles.filter(
            (t) =>
              !tileIsZone(t) &&
              t.x < rect.x + rect.w &&
              rect.x < t.x + t.width &&
              t.y < rect.y + rect.h &&
              rect.y < t.y + t.height
          )
          if (hit.length) {
            setSelectedId(null)
            setMultiSel(new Set(hit.map((t) => t.id)))
          }
        }}
        onHoverTile={popover.onHover}
        onChangeTile={changeTileGuarded}
        onFitToSize={edits.fitToSize}
        onLineUp={onLineUp}
        onMoveSelection={moveSelectionBy}
        onGestureStart={draft.beginGesture}
        onGestureEnd={draft.endGesture}
        onCreateRect={mode === "structure" ? createAreaAt : createAt}
        raisedFloors={areas}
        raisedPolygonTool={mode === "structure" && areaArmed === "polygon"}
        onCreateRaisedPolygon={structure.createRaisedPolygon}
        selectedAreaId={selectedAreaId}
        onSelectArea={(aid) => {
          setSelectedAreaId(aid)
          if (aid) {
            setSelectedWallId(null)
            setSelectedDoor(null)
          }
        }}
        walls={walls}
        selectedWallId={selectedWallId}
        onSelectWall={(wid) => {
          setSelectedWallId(wid)
          setStructSel((prev) => (prev.size ? new Set() : prev))
          if (wid) setSelectedAreaId(null)
        }}
        doorArmed={doorArmed}
        structure={ed.structure}
        onCommitStructure={structure.commit}
        onAddDoor={structure.addDoor}
        selectedDoor={selectedDoor}
        onSelectDoor={setSelectedDoor}
        structSel={structSel}
        onToggleStruct={(sid) =>
          setStructSel((prev) => {
            // The run selected with a plain click is the first one picked.
            const cur = mode === "cable" ? selectedTrayId : selectedWallId
            const next = new Set(
              prev.size === 0 && cur && cur !== sid ? [cur] : prev
            )
            if (next.has(sid)) next.delete(sid)
            else next.add(sid)
            return next
          })
        }
        structureActions={{
          addDoorAt: structure.placeDoor,
          addBendAt: structure.addBend,
          splitAt: structure.splitAt,
          join: structure.join,
          flipDoor: structure.flipDoor,
          deleteDoor: structure.deleteDoor,
          deleteRow: structure.deleteRow,
          removePoint: structure.removePoint,
          wallsAround: structure.wallsAroundAreas,
          raisedFromArea: structure.raisedFromArea,
        }}
        structureToolbar={structureToolbar}
        areaSel={areaSel}
        onToggleArea={(aid) =>
          setAreaSel((prev) => {
            const next = new Set(
              prev.size === 0 && selectedShapeId && selectedShapeId !== aid
                ? [selectedShapeId]
                : prev
            )
            if (next.has(aid)) next.delete(aid)
            else next.add(aid)
            return next
          })
        }
        onOpenTile={openTile}
        // A click on a device or rack opens its detail panel; other tiles
        // open as they always have.
        onClickTile={(tile) => {
          popover.close()
          clickTile(tile)
        }}
        exportRef={exportRef}
        liveState={liveState}
        colorBy={colorBy}
        rackFigures={capacity.figures}
        highlightTileIds={capacity.highlightTileIds}
        dimTileIds={racksOpen ? capacity.dimTileIds : undefined}
        filterIds={filter?.ids ?? null}
        filterHide={!!filter?.hide}
        filterAreaIds={filter?.areaIds ?? null}
        filterFactKey={filter?.factKey}
        // Inside the export area, so the PNG carries the key.
        overlay={colorLegend}
        labelFit={labelFit}
        showFov={showFov}
        showCoverage={showCoverage}
        fovRacksBlock={fovRacksBlock}
        showZoneLabels={showZoneLabels}
        photoOutlines={showPhotoOutlines}
        objectSize={objectSize}
        iconTiles={iconTiles}
        tileIcons={tileIcons}
        directionLines={directionLines}
        areaNameDefault={areaNames}
        callouts={callouts}
        calloutLines={calloutLines}
        detail={detail}
        muteBackground={muteBackground}
        mode={mode}
        trays={trays}
        showTrays={showTrays}
        selectedTrayId={selectedTrayId}
        onSelectTray={(tid) => {
          setSelectedTrayId(tid)
          setStructSel((prev) => (prev.size ? new Set() : prev))
        }}
        drawPoints={drawPoints ?? undefined}
        onAddDrawPoint={addDrawPoint}
        onFinishDraw={finishDraw}
        trayEditMode={trayEditMode}
        trayPick={trayPick}
        onOpenLanes={onOpenLanes}
        tilePick={tilePick}
        onConnectTile={onConnectTile}
        cablePaths={cablePaths}
        showCableLinks={showCableLinks}
        highlightCableIds={highlightCableIds}
        onSelectCable={(cid) => {
          // A click traces the cable and opens its panel; the popover
          // stays a hover preview.
          cablePopover.close()
          onOpenCable(cid)
        }}
        cableRoutes={cableRoutes}
        cablePreviews={cablePreviews}
        cableStubs={cableStubs}
        cableColorBy={cableColorBy}
        showCableLabels={showCableLabels}
        bundleCables={bundleCables}
        onHoverCable={cablePopover.onHover}
        onHighlightCables={(ids) => {
          setHighlightCableIds(ids)
          if (ids.length && !showCableLinks)
            setViewPref("show_cable_links", true)
        }}
        apiRef={canvasApi}
        underlay={
          cad.drawing?.status === "ready" && (
            <CadLayer
              drawing={cad.drawing}
              source={cadSource}
              placement={cad.placement}
              pxPerMm={cadPxPerMm}
              theme={theme}
            />
          )
        }
        worldOverlay={
          <>
            {outline && <OutlinePreview od={outline} />}
            {lineUp && (
              <LineUpPreview plan={lineUp.plan} cell={plan.cell_mm || 600} />
            )}
            {calibration.active && cad.drawing && (
              <CalibrateMarks
                drawing={cad.drawing}
                placement={cad.placement}
                pxPerMm={cadPxPerMm}
                points={calibration.points}
              />
            )}
          </>
        }
        onPickPoint={
          calibration.active
            ? calibration.pick
            : canEdit && outline?.active
              ? outline.pick
              : undefined
        }
        shapes={shownShapes}
        selectedShapeId={selectedShapeId}
        shapeTool={
          canEdit && (tool === "rect" || tool === "polygon" || tool === "label")
            ? tool
            : null
        }
        onSelectShape={shapeEdits.select}
        onChangeShape={shapeEdits.changeShape}
        onCreateArea={shapeEdits.createArea}
        onCreateLabel={shapeEdits.createLabel}
        onDeleteShape={shapeEdits.deleteShape}
        onRestackShape={shapeEdits.restack}
        onOpenShape={onOpenShape}
        onDropRows={onDropRows}
        emptyActions={emptyActions}
        selectionToolbar={selectionToolbar}
        onSnapshotRect={onSnapshotRect}
        onSnapshotShape={onSnapshotShape}
        lockedIds={lockedIds}
        clipToGrid={isLiveView(plan)}
        maskOutline={mask}
        backgroundFrame={viewBackgroundFrame(plan)}
      />
      {overlays}
      {cad.drawing?.status === "ready" &&
        (cadSource.mode === "image" || cadSource.error) && (
          <div
            className={cn(
              BESIDE_LEVELS,
              "pointer-events-none absolute top-3 z-10"
            )}
          >
            <Badge variant={cadSource.error ? "destructive" : "secondary"}>
              {cadSource.error
                ? cadSource.error
                : cadSource.loading
                  ? "Rendering…"
                  : "Layers flattened"}
            </Badge>
          </div>
        )}
      {calibration.active && <CalibrateBar cal={calibration} />}
      {canEdit && outline?.active && !calibration.active && (
        <OutlinePanel od={outline} />
      )}
      {drawingOpen && plan.drawing && (
        <CadPanel
          cad={cad}
          plan={plan}
          canEdit={canEdit && !isLiveView(plan)}
          onCalibrate={calibration.start}
          onClose={() => setDrawingOpen(false)}
        />
      )}
      {canEdit && mode === "layout" && multiSel.size > 0 && !lineUp && (
        <SelectionBar
          multiSel={multiSel}
          setMultiSel={setMultiSel}
          tiles={tiles}
          tileTypes={tileTypes}
          roles={roles}
          setTileFacing={setTileFacing}
          rotateSelectionTurn={rotateSelectionTurn}
          changeTile={changeTile}
          deleteTile={deleteTile}
          mountTarget={{
            ceilingMm: plan.ceiling_mm,
            trays: structureLists(ed.structure).trays,
            areas,
          }}
          setMounting={edits.setMounting}
          fitToSize={edits.fitToSize}
          onLineUp={onLineUp}
          plan={plan}
        />
      )}
      <CanvasHints
        mode={mode}
        drawPoints={drawPoints}
        doorArmed={doorArmed}
        trayEditMode={trayEditMode}
        setTrayEditMode={setTrayEditMode}
        placing={armed?.kind === "object" ? armed.name : undefined}
      />
      {/* Replaces the SVG <title> the browser used to draw: anchored to the
          tile, styled, links out, and pinnable so it can actually be read. */}
      <TilePopover
        target={shownCard(popover.target, canEdit, panelTileId)}
        live={
          popover.target ? liveState?.tiles[popover.target.tile.id] : undefined
        }
        planRack={
          popover.target?.tile.linked?.kind === "rack" &&
          popover.target.tile.linked.id
            ? capacity.rackById.get(popover.target.tile.linked.id)
            : undefined
        }
        fields={popoverFields}
        onOpenChange={(open) => !open && popover.close()}
        renderLinked={(tile) =>
          tile.linked ? <LinkedObjectLink linked={tile.linked} /> : null
        }
        renderActions={(tile) =>
          !tile.linked?.hidden &&
          (tile.linked?.kind === "rack" ||
            tile.linked?.kind === "cabinet" ||
            tile.linked?.kind === "device") ? (
            <Button
              variant="outline"
              size="sm"
              className="mt-3 w-full"
              onClick={() => {
                popover.close()
                openTile(tile)
              }}
            >
              <PanelRight className="h-3.5 w-3.5" />
              {tile.linked.kind === "cabinet" ? "Contents & trace" : "Details"}
            </Button>
          ) : null
        }
      />
      <CablePopover
        target={showCableLinks ? cablePopover.target : null}
        cablePaths={cablePaths}
        routes={cableRoutes}
        stubs={cableStubs}
        trays={trays}
        cellMm={plan.cell_mm}
        onOpenChange={(open) => !open && cablePopover.close()}
        onReroute={
          onRerouteCable
            ? (cid) => {
                cablePopover.close()
                onRerouteCable(cid)
              }
            : undefined
        }
      />
      {cabinetPanelTile && (
        <CabinetPanel
          key={cabinetPanelTile.id}
          tile={cabinetPanelTile}
          live={liveState?.tiles[cabinetPanelTile.id]}
          onClose={() => setCabinetTileId(null)}
          // A device's paths open in the deep view, as a racked
          // device's do; the panel waits underneath.
          onTraceDevice={(d) =>
            setDeepTile({
              ...cabinetPanelTile,
              linked: {
                kind: "device",
                id: d.id,
                name: d.name,
                route: `/devices/${d.id}`,
              },
            })
          }
        />
      )}
    </>
  )
}
