import { useEffect, useMemo, useState } from "react"

import type { AreaNameStyle, FloorPlan } from "@/lib/api"
import {
  storeCableLook,
  storeCableScale,
  storedCableLook,
  storedCableScale,
  storedQualitySetting,
  storeQualitySetting,
} from "@/lib/render-quality"
import type { CableLook, RenderQualitySetting } from "@/lib/render-quality"

import { readAreaNameStyle } from "./area-name-style"
import { readCableColorBy } from "./cable-draw"
import type { CableColorBy } from "./cable-draw"
import { readFloorHidden } from "./hidden"
import {
  readCallouts,
  readDirectionLines,
  readIconTiles,
  readObjectSize,
  readTileIcons,
} from "./readable"
import type { CalloutMode, DirectionLines, ObjectSize } from "./readable"
import { readDetailMode } from "./plan-detail"
import type { DetailMode } from "./plan-detail"
import type { FloorHidden } from "./hidden"
import { readColorBy } from "./tile-paint"
import type { ColorBy } from "./tile-paint"

/** 3D cabinet-shell modes - persisted in plan.state.shell_3d; anything else
 * stored there falls back to cutaway. */
export const SHELL_MODES_3D = ["solid", "cutaway", "xray"] as const
export type ShellMode3D = (typeof SHELL_MODES_3D)[number]

export type ViewPrefKey =
  | "label_fit"
  | "show_fov"
  | "show_zone_labels"
  | "show_photos"
  | "show_photo_outlines"
  | "show_trays"
  | "show_cable_links"
  | "show_objects"
  | "show_3d_u"
  | "show_3d_names"
  | "show_3d_cables"
  | "show_3d_airflow"
  | "show_3d_floor_peek"
  | "show_3d_walls"
  | "show_3d_ceiling"
  | "show_3d_labels"
  | "show_3d_area_names"
  | "show_3d_names_scope"
  | "show_3d_names_edge"
  | "color_by"
  | "show_racks"
  | "cable_color_by"
  | "show_cable_labels"
  | "bundle_cables"
  | "object_size"
  | "icon_tiles"
  | "tile_icons"
  | "callouts"
  | "direction_lines"
  | "detail"
  | "mute_background"
  | "show_fov_coverage"
  | "fov_racks_block"

/** The plan's view preferences: seeded from plan.state, a session override
 * on top, persisted back to the plan for editors - only the key changed
 * (`saveDefaults`, use-plan-mutations.ts `useViewDefaults`). An editor's
 * overrides last until the plan's saved state next changes, which then
 * holds them; another editor's change read on a refetch shows through. The
 * 3D effects budget and the cable look are per device instead
 * (localStorage). */
export function usePlanViewPrefs({
  id,
  plan,
  canEdit,
  saveDefaults,
}: {
  id: string
  plan: FloorPlan | undefined
  canEdit: boolean
  /** Writes the given keys of the plan's view defaults; editors only. */
  saveDefaults?: (patch: Record<string, unknown>) => void
}) {
  // View prefs - seeded from plan.state, persisted back for editors.
  const [labelFitLocal, setLabelFitLocal] = useState<boolean | null>(null)
  const [showFovLocal, setShowFovLocal] = useState<boolean | null>(null)
  const [coverageLocal, setCoverageLocal] = useState<boolean | null>(null)
  const [racksBlockLocal, setRacksBlockLocal] = useState<boolean | null>(null)
  const [showZoneLabelsLocal, setShowZoneLabelsLocal] = useState<
    boolean | null
  >(null)
  const [showTraysLocal, setShowTraysLocal] = useState<boolean | null>(null)
  const [showLinksLocal, setShowLinksLocal] = useState<boolean | null>(null)
  const [showObjectsLocal, setShowObjectsLocal] = useState<boolean | null>(null)
  const [showPhotosLocal, setShowPhotosLocal] = useState<boolean | null>(null)
  const [photoOutlinesLocal, setPhotoOutlinesLocal] = useState<boolean | null>(
    null
  )
  // 3D overlay prefs - same persistence pattern as the 2D ones.
  const [show3dULocal, setShow3dULocal] = useState<boolean | null>(null)
  const [show3dNamesLocal, setShow3dNamesLocal] = useState<boolean | null>(null)
  const [names3dScopeLocal, setNames3dScopeLocal] = useState<
    "all" | "selected" | null
  >(null)
  const [names3dEdgeLocal, setNames3dEdgeLocal] = useState<boolean | null>(null)
  const [show3dCablesLocal, setShow3dCablesLocal] = useState<boolean | null>(
    null
  )
  const [show3dAirflowLocal, setShow3dAirflowLocal] = useState<boolean | null>(
    null
  )
  const [floorPeekLocal, setFloorPeekLocal] = useState<boolean | null>(null)
  const [show3dWallsLocal, setShow3dWallsLocal] = useState<boolean | null>(null)
  const [show3dCeilingLocal, setShow3dCeilingLocal] = useState<boolean | null>(
    null
  )
  // The plan's own text in the room: its labels (and trays' names), and
  // its rooms' and areas' names.
  const [show3dLabelsLocal, setShow3dLabelsLocal] = useState<boolean | null>(
    null
  )
  const [show3dAreaNamesLocal, setShow3dAreaNamesLocal] = useState<
    boolean | null
  >(null)
  // Cabinet shell (3D): solid / cutaway / x-ray - a mode, not a checkbox.
  const [shell3dLocal, setShell3dLocal] = useState<ShellMode3D | null>(null)
  // Color by (#247) and the rack table it opens - plan prefs like the rest.
  const [colorByLocal, setColorByLocal] = useState<ColorBy | null>(null)
  const [showRacksLocal, setShowRacksLocal] = useState<boolean | null>(null)
  // How the 2D cables draw: their colour, their names, their bundles.
  const [cableColorByLocal, setCableColorByLocal] =
    useState<CableColorBy | null>(null)
  const [cableLabelsLocal, setCableLabelsLocal] = useState<boolean | null>(null)
  const [bundleCablesLocal, setBundleCablesLocal] = useState<boolean | null>(
    null
  )
  // The background image muted (greyed, darkened in dark mode) so the
  // plan's own content reads first.
  const [muteBackgroundLocal, setMuteBackgroundLocal] = useState<
    boolean | null
  >(null)
  // Object size: true size, or a readable least size from afar.
  const [objectSizeLocal, setObjectSizeLocal] = useState<ObjectSize | null>(
    null
  )
  // Icons when zoomed out: a device, rack or cabinet too small to read
  // draws as its icon tile.
  const [iconTilesLocal, setIconTilesLocal] = useState<boolean | null>(null)
  // Tile icons: tiles solid in their colour with a glyph of what they are.
  const [tileIconsLocal, setTileIconsLocal] = useState<boolean | null>(null)
  // Callouts: a name that will not sit cleanly by its tile in a box off
  // to the side - Auto unless the plan chose Off.
  const [calloutsLocal, setCalloutsLocal] = useState<CalloutMode | null>(null)
  const [directionLocal, setDirectionLocal] = useState<DirectionLines | null>(
    null
  )
  // Detail: Auto draws one clear picture per zoom (plan-detail.ts), Always
  // full everything at every zoom.
  const [detailLocal, setDetailLocal] = useState<DetailMode | null>(null)
  // 3D effects budget - PER-DEVICE (localStorage), not a plan pref: the
  // workstation's High must not follow the plan onto a weak laptop.
  const [quality3d, setQuality3dState] = useState<RenderQualitySetting>(() =>
    storedQualitySetting()
  )
  const setQuality3d = (v: RenderQualitySetting) => {
    setQuality3dState(v)
    storeQualitySetting(v)
  }
  // Cable thickness in the room - per device too: a fat cable that reads on
  // a laptop at arm's length is a rope on a 4K wall screen.
  const [cableScale, setCableScaleState] = useState<number>(() =>
    storedCableScale()
  )
  const setCableScale = (v: number) => {
    setCableScaleState(v)
    storeCableScale(v)
  }
  const [cableLook, setCableLookState] = useState<CableLook>(() =>
    storedCableLook()
  )
  const setCableLook = (v: CableLook) => {
    setCableLookState(v)
    storeCableLook(v)
  }

  // Switching floors re-uses the mounted editor - one floor's session
  // overrides never bleed into another.
  useEffect(() => {
    setLabelFitLocal(null)
    setShowFovLocal(null)
    setCoverageLocal(null)
    setRacksBlockLocal(null)
    setShowTraysLocal(null)
    setShowLinksLocal(null)
    setShowPhotosLocal(null)
    setPhotoOutlinesLocal(null)
    setShell3dLocal(null)
    setColorByLocal(null)
    setShowRacksLocal(null)
    setCableColorByLocal(null)
    setCableLabelsLocal(null)
    setBundleCablesLocal(null)
    setObjectSizeLocal(null)
    setIconTilesLocal(null)
    setTileIconsLocal(null)
    setCalloutsLocal(null)
    setDirectionLocal(null)
    setMuteBackgroundLocal(null)
  }, [id])

  // View prefs: seeded from the plan's saved state; editors persist toggles.
  const labelFit = labelFitLocal ?? Boolean(plan?.state.label_fit)
  const showFov =
    showFovLocal ?? (plan?.state.show_fov as boolean | undefined) ?? true
  // Blind spots over the floor, and racks standing in the cameras' way.
  const showCoverage =
    coverageLocal ??
    (plan?.state.show_fov_coverage as boolean | undefined) ??
    false
  const fovRacksBlock =
    racksBlockLocal ??
    (plan?.state.fov_racks_block as boolean | undefined) ??
    false
  const showZoneLabels =
    showZoneLabelsLocal ??
    (plan?.state.show_zone_labels as boolean | undefined) ??
    true
  const showTrays =
    showTraysLocal ?? (plan?.state.show_trays as boolean | undefined) ?? true
  const showCableLinks =
    showLinksLocal ??
    (plan?.state.show_cable_links as boolean | undefined) ??
    false
  // Every device and rack with a photo drawn as it, whatever each tile's
  // own saved `display` says - a view, not an edit.
  const showPhotos =
    showPhotosLocal ?? (plan?.state.show_photos as boolean | undefined) ?? false
  // A photo tile's coloured outline while it is not selected - off unless
  // asked for: the photo reads on its own.
  const showPhotoOutlines =
    photoOutlinesLocal ??
    (plan?.state.show_photo_outlines as boolean | undefined) ??
    false
  // The eyes (#hide): a type, a role or one tile off the plan. Lives on the
  // plan like the other view preferences, with the same session override,
  // and only ever narrows what is drawn - `tiles` (all of them) keeps
  // feeding the save path.
  const [hiddenLocal, setHiddenLocal] = useState<FloorHidden | null>(null)
  const hidden = hiddenLocal ?? readFloorHidden(plan?.state.hidden)
  const setHiddenPref = (next: FloorHidden) => {
    setHiddenLocal(next)
    if (canEdit && plan) saveDefaults?.({ hidden: next })
  }
  const showObjects =
    showObjectsLocal ??
    (plan?.state.show_objects as boolean | undefined) ??
    false
  const show3dU =
    show3dULocal ?? (plan?.state.show_3d_u as boolean | undefined) ?? false
  const show3dNames =
    show3dNamesLocal ??
    (plan?.state.show_3d_names as boolean | undefined) ??
    false
  const names3dScope =
    names3dScopeLocal ??
    (plan?.state.show_3d_names_scope as "all" | "selected" | undefined) ??
    "all"
  const names3dEdge =
    names3dEdgeLocal ??
    (plan?.state.show_3d_names_edge as boolean | undefined) ??
    false
  const show3dCables =
    show3dCablesLocal ??
    (plan?.state.show_3d_cables as boolean | undefined) ??
    false
  const show3dAirflow =
    show3dAirflowLocal ??
    (plan?.state.show_3d_airflow as boolean | undefined) ??
    false
  const floorPeek =
    floorPeekLocal ??
    (plan?.state.show_3d_floor_peek as boolean | undefined) ??
    false
  // Walls default ON: a wall someone drew must show up without a hunt
  // through the View popover - hiding the shell is the deliberate act.
  const show3dWalls =
    show3dWallsLocal ??
    (plan?.state.show_3d_walls as boolean | undefined) ??
    true
  const show3dCeiling =
    show3dCeilingLocal ??
    (plan?.state.show_3d_ceiling as boolean | undefined) ??
    false
  // On unless the plan turned them off: text someone placed must show.
  const show3dLabels =
    show3dLabelsLocal ??
    (plan?.state.show_3d_labels as boolean | undefined) ??
    true
  const show3dAreaNames =
    show3dAreaNamesLocal ??
    (plan?.state.show_3d_area_names as boolean | undefined) ??
    true
  const shell3dRaw =
    shell3dLocal ?? (plan?.state.shell_3d as string | undefined) ?? "cutaway"
  const shell3d: ShellMode3D = SHELL_MODES_3D.includes(
    shell3dRaw as ShellMode3D
  )
    ? (shell3dRaw as ShellMode3D)
    : "cutaway"
  const setShellMode = (v: ShellMode3D) => {
    setShell3dLocal(v)
    if (canEdit && plan) saveDefaults?.({ shell_3d: v })
  }

  // Color by (#247): what rack tiles are coloured by, in 2D and in the 3D
  // room - Type, the default, is the plan as it always looked. A rack
  // measure brings the rack table up under the plan, which then lists the
  // racks the Objects sidebar otherwise would.
  const colorBy = colorByLocal ?? readColorBy(plan?.state.color_by)
  const showRacks =
    showRacksLocal ?? (plan?.state.show_racks as boolean | undefined) ?? true
  const cableColorBy =
    cableColorByLocal ?? readCableColorBy(plan?.state.cable_color_by)
  const showCableLabels =
    cableLabelsLocal ??
    (plan?.state.show_cable_labels as boolean | undefined) ??
    true
  // Parallel runs bundle by default: a big plan is a hairball otherwise.
  const bundleCables =
    bundleCablesLocal ??
    (plan?.state.bundle_cables as boolean | undefined) ??
    true

  // Readable unless the plan chose Real (zoomed in the two look the same).
  const objectSize = objectSizeLocal ?? readObjectSize(plan?.state.object_size)
  // On unless the plan turned it off.
  const iconTiles = iconTilesLocal ?? readIconTiles(plan?.state.icon_tiles)
  const tileIcons = tileIconsLocal ?? readTileIcons(plan?.state.tile_icons)
  const callouts = calloutsLocal ?? readCallouts(plan?.state.callouts)
  const directionLines =
    directionLocal ?? readDirectionLines(plan?.state.direction_lines)
  const detail = detailLocal ?? readDetailMode(plan?.state.detail)
  // Muted unless the plan turned it off: a map or a photo at full colour
  // drowns the racks, trays and cables drawn over it.
  const muteBackground =
    muteBackgroundLocal ??
    (plan?.state.mute_background as boolean | undefined) ??
    true

  // The plan's default look for its areas' names (each area may override
  // it in its inspector) - top left, M, Auto, no plate unless set.
  const [areaNamesLocal, setAreaNamesLocal] = useState<AreaNameStyle | null>(
    null
  )
  useEffect(() => setAreaNamesLocal(null), [id])
  const storedAreaNames = plan?.state.area_names
  const areaNamesStored = useMemo(
    () => readAreaNameStyle(storedAreaNames),
    [storedAreaNames]
  )
  const areaNames = areaNamesLocal ?? areaNamesStored
  const setAreaNames = (next: AreaNameStyle) => {
    setAreaNamesLocal(next)
    if (canEdit && plan) saveDefaults?.({ area_names: next })
  }

  const setViewPref = (
    key: ViewPrefKey,
    value:
      | boolean
      | "all"
      | "selected"
      | ColorBy
      | CableColorBy
      | ObjectSize
      | CalloutMode
      | DirectionLines
      | DetailMode
  ) => {
    if (key === "object_size") setObjectSizeLocal(value as ObjectSize)
    else if (key === "callouts") setCalloutsLocal(value as CalloutMode)
    else if (key === "direction_lines")
      setDirectionLocal(value as DirectionLines)
    else if (key === "detail") setDetailLocal(value as DetailMode)
    else if (key === "icon_tiles") setIconTilesLocal(value as boolean)
    else if (key === "tile_icons") setTileIconsLocal(value as boolean)
    else if (key === "label_fit") setLabelFitLocal(value as boolean)
    else if (key === "mute_background") setMuteBackgroundLocal(value as boolean)
    else if (key === "cable_color_by")
      setCableColorByLocal(value as CableColorBy)
    else if (key === "show_cable_labels") setCableLabelsLocal(value as boolean)
    else if (key === "bundle_cables") setBundleCablesLocal(value as boolean)
    else if (key === "color_by") setColorByLocal(value as ColorBy)
    else if (key === "show_racks") setShowRacksLocal(value as boolean)
    else if (key === "show_fov") setShowFovLocal(value as boolean)
    else if (key === "show_fov_coverage") setCoverageLocal(value as boolean)
    else if (key === "fov_racks_block") setRacksBlockLocal(value as boolean)
    else if (key === "show_zone_labels")
      setShowZoneLabelsLocal(value as boolean)
    else if (key === "show_trays") setShowTraysLocal(value as boolean)
    else if (key === "show_photos") setShowPhotosLocal(value as boolean)
    else if (key === "show_photo_outlines")
      setPhotoOutlinesLocal(value as boolean)
    else if (key === "show_objects") setShowObjectsLocal(value as boolean)
    else if (key === "show_3d_u") setShow3dULocal(value as boolean)
    else if (key === "show_3d_names") setShow3dNamesLocal(value as boolean)
    else if (key === "show_3d_cables") setShow3dCablesLocal(value as boolean)
    else if (key === "show_3d_airflow") setShow3dAirflowLocal(value as boolean)
    else if (key === "show_3d_floor_peek") setFloorPeekLocal(value as boolean)
    else if (key === "show_3d_walls") setShow3dWallsLocal(value as boolean)
    else if (key === "show_3d_ceiling") setShow3dCeilingLocal(value as boolean)
    else if (key === "show_3d_labels") setShow3dLabelsLocal(value as boolean)
    else if (key === "show_3d_area_names")
      setShow3dAreaNamesLocal(value as boolean)
    else if (key === "show_3d_names_scope")
      setNames3dScopeLocal(value as "all" | "selected")
    else if (key === "show_3d_names_edge") setNames3dEdgeLocal(value as boolean)
    else setShowLinksLocal(value as boolean)
    if (canEdit && plan) saveDefaults?.({ [key]: value })
  }

  // An editor's choices are saved on the plan, whose cached state takes
  // them at once: once it changes, it holds them - and whatever another
  // editor saved meanwhile, read on the next refetch. A trace's cable
  // links stay a session override.
  const savedState = plan?.state
  useEffect(() => {
    if (!canEdit) return
    setLabelFitLocal(null)
    setShowFovLocal(null)
    setCoverageLocal(null)
    setRacksBlockLocal(null)
    setShowZoneLabelsLocal(null)
    setShowTraysLocal(null)
    setShowObjectsLocal(null)
    setShowPhotosLocal(null)
    setPhotoOutlinesLocal(null)
    setShow3dULocal(null)
    setShow3dNamesLocal(null)
    setNames3dScopeLocal(null)
    setNames3dEdgeLocal(null)
    setShow3dCablesLocal(null)
    setShow3dAirflowLocal(null)
    setFloorPeekLocal(null)
    setShow3dWallsLocal(null)
    setShow3dCeilingLocal(null)
    setShow3dLabelsLocal(null)
    setShow3dAreaNamesLocal(null)
    setShell3dLocal(null)
    setColorByLocal(null)
    setShowRacksLocal(null)
    setCableColorByLocal(null)
    setCableLabelsLocal(null)
    setBundleCablesLocal(null)
    setMuteBackgroundLocal(null)
    setObjectSizeLocal(null)
    setIconTilesLocal(null)
    setTileIconsLocal(null)
    setCalloutsLocal(null)
    setDirectionLocal(null)
    setDetailLocal(null)
    setHiddenLocal(null)
    setAreaNamesLocal(null)
  }, [canEdit, savedState])

  return {
    labelFit,
    showFov,
    showCoverage,
    fovRacksBlock,
    showZoneLabels,
    showTrays,
    showCableLinks,
    showPhotos,
    showPhotoOutlines,
    /** Turn the cable links on for this session only (a trace). */
    setShowLinksLocal,
    hidden,
    setHiddenPref,
    showObjects,
    show3dU,
    show3dNames,
    names3dScope,
    names3dEdge,
    show3dCables,
    show3dAirflow,
    floorPeek,
    show3dWalls,
    show3dCeiling,
    show3dLabels,
    show3dAreaNames,
    shell3d,
    setShellMode,
    colorBy,
    showRacks,
    cableColorBy,
    showCableLabels,
    bundleCables,
    objectSize,
    iconTiles,
    tileIcons,
    callouts,
    directionLines,
    detail,
    muteBackground,
    quality3d,
    setQuality3d,
    cableScale,
    setCableScale,
    cableLook,
    setCableLook,
    areaNames,
    setAreaNames,
    setViewPref,
  }
}

export type PlanViewPrefs = ReturnType<typeof usePlanViewPrefs>
