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

import { readAreaNameStyle, resolveAreaNameLook } from "./area-name-style"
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

/** The plan's view preferences by the key they have in `plan.state`. */
export interface ViewPrefs {
  label_fit: boolean
  show_fov: boolean
  /** Blind spots over the floor. */
  show_fov_coverage: boolean
  /** Racks standing in the cameras' way. */
  fov_racks_block: boolean
  show_zone_labels: boolean
  /** Every device and rack with a photo drawn as it, whatever each tile's
   * own saved `display` says - a view, not an edit. */
  show_photos: boolean
  /** A photo tile's coloured outline while it is not selected. */
  show_photo_outlines: boolean
  show_trays: boolean
  show_cable_links: boolean
  cable_color_by: CableColorBy
  show_cable_labels: boolean
  bundle_cables: boolean
  show_objects: boolean
  /** What rack tiles are coloured by, in 2D and in the room (#247). A rack
   * measure brings the rack table (`show_racks`) up under the plan. */
  color_by: ColorBy
  show_racks: boolean
  object_size: ObjectSize
  icon_tiles: boolean
  tile_icons: boolean
  callouts: CalloutMode
  direction_lines: DirectionLines
  detail: DetailMode
  mute_background: boolean
  area_names: AreaNameStyle
  show_3d_u: boolean
  show_3d_names: boolean
  show_3d_names_scope: "all" | "selected"
  show_3d_names_edge: boolean
  show_3d_cables: boolean
  show_3d_airflow: boolean
  show_3d_floor_peek: boolean
  show_3d_walls: boolean
  show_3d_ceiling: boolean
  show_3d_labels: boolean
  show_3d_area_names: boolean
  shell_3d: ShellMode3D
}

export type ViewPrefKey = keyof ViewPrefs

/** A plan's saved view preferences, each key it does not hold at its
 * default - so an empty state reads as the defaults themselves. */
export function readViewPrefs(state: Record<string, unknown>): ViewPrefs {
  const on = (key: ViewPrefKey, fallback: boolean) =>
    (state[key] as boolean | undefined) ?? fallback
  return {
    label_fit: Boolean(state.label_fit),
    show_fov: on("show_fov", true),
    show_fov_coverage: on("show_fov_coverage", false),
    fov_racks_block: on("fov_racks_block", false),
    show_zone_labels: on("show_zone_labels", true),
    show_photos: on("show_photos", false),
    show_photo_outlines: on("show_photo_outlines", false),
    show_trays: on("show_trays", true),
    show_cable_links: on("show_cable_links", false),
    cable_color_by: readCableColorBy(state.cable_color_by),
    show_cable_labels: on("show_cable_labels", true),
    // Parallel runs bundle by default: a big plan is a hairball otherwise.
    bundle_cables: on("bundle_cables", true),
    show_objects: on("show_objects", false),
    color_by: readColorBy(state.color_by),
    show_racks: on("show_racks", true),
    object_size: readObjectSize(state.object_size),
    icon_tiles: readIconTiles(state.icon_tiles),
    tile_icons: readTileIcons(state.tile_icons),
    callouts: readCallouts(state.callouts),
    direction_lines: readDirectionLines(state.direction_lines),
    detail: readDetailMode(state.detail),
    // Muted by default: a map or a photo at full colour drowns the racks,
    // trays and cables drawn over it.
    mute_background: on("mute_background", true),
    area_names: readAreaNameStyle(state.area_names),
    show_3d_u: on("show_3d_u", false),
    show_3d_names: on("show_3d_names", false),
    show_3d_names_scope:
      (state.show_3d_names_scope as "all" | "selected" | undefined) ?? "all",
    show_3d_names_edge: on("show_3d_names_edge", false),
    show_3d_cables: on("show_3d_cables", false),
    show_3d_airflow: on("show_3d_airflow", false),
    show_3d_floor_peek: on("show_3d_floor_peek", false),
    // On by default: a wall or a text someone placed must show up without
    // a hunt through the menu.
    show_3d_walls: on("show_3d_walls", true),
    show_3d_ceiling: on("show_3d_ceiling", false),
    show_3d_labels: on("show_3d_labels", true),
    show_3d_area_names: on("show_3d_area_names", true),
    shell_3d: SHELL_MODES_3D.includes(state.shell_3d as ShellMode3D)
      ? (state.shell_3d as ShellMode3D)
      : "cutaway",
  }
}

/** Whether two values of a preference draw the same. */
function samePref<TKey extends ViewPrefKey>(
  key: TKey,
  a: ViewPrefs[TKey],
  b: ViewPrefs[TKey]
): boolean {
  if (key !== "area_names") return a === b
  const [x, y] = [resolveAreaNameLook(a), resolveAreaNameLook(b)]
  return (
    x.position === y.position &&
    x.size === y.size &&
    x.color === y.color &&
    x.plate === y.plate
  )
}

const NO_STATE: Record<string, unknown> = {}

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

  // The plan's default look for its areas' names (each area may override
  // it in its inspector).
  const [areaNamesLocal, setAreaNamesLocal] = useState<AreaNameStyle | null>(
    null
  )
  useEffect(() => setAreaNamesLocal(null), [id])

  // Each preference: the session's choice, else what the plan has saved,
  // else its default.
  const state = plan?.state ?? NO_STATE
  const saved = useMemo(() => readViewPrefs(state), [state])
  // Kept while it is: the canvas lays its names out again on a new one.
  const savedAreaNames = useMemo(
    () => readAreaNameStyle(state.area_names),
    [state.area_names]
  )
  const now: ViewPrefs = {
    label_fit: labelFitLocal ?? saved.label_fit,
    show_fov: showFovLocal ?? saved.show_fov,
    show_fov_coverage: coverageLocal ?? saved.show_fov_coverage,
    fov_racks_block: racksBlockLocal ?? saved.fov_racks_block,
    show_zone_labels: showZoneLabelsLocal ?? saved.show_zone_labels,
    show_photos: showPhotosLocal ?? saved.show_photos,
    show_photo_outlines: photoOutlinesLocal ?? saved.show_photo_outlines,
    show_trays: showTraysLocal ?? saved.show_trays,
    show_cable_links: showLinksLocal ?? saved.show_cable_links,
    cable_color_by: cableColorByLocal ?? saved.cable_color_by,
    show_cable_labels: cableLabelsLocal ?? saved.show_cable_labels,
    bundle_cables: bundleCablesLocal ?? saved.bundle_cables,
    show_objects: showObjectsLocal ?? saved.show_objects,
    color_by: colorByLocal ?? saved.color_by,
    show_racks: showRacksLocal ?? saved.show_racks,
    object_size: objectSizeLocal ?? saved.object_size,
    icon_tiles: iconTilesLocal ?? saved.icon_tiles,
    tile_icons: tileIconsLocal ?? saved.tile_icons,
    callouts: calloutsLocal ?? saved.callouts,
    direction_lines: directionLocal ?? saved.direction_lines,
    detail: detailLocal ?? saved.detail,
    mute_background: muteBackgroundLocal ?? saved.mute_background,
    area_names: areaNamesLocal ?? savedAreaNames,
    show_3d_u: show3dULocal ?? saved.show_3d_u,
    show_3d_names: show3dNamesLocal ?? saved.show_3d_names,
    show_3d_names_scope: names3dScopeLocal ?? saved.show_3d_names_scope,
    show_3d_names_edge: names3dEdgeLocal ?? saved.show_3d_names_edge,
    show_3d_cables: show3dCablesLocal ?? saved.show_3d_cables,
    show_3d_airflow: show3dAirflowLocal ?? saved.show_3d_airflow,
    show_3d_floor_peek: floorPeekLocal ?? saved.show_3d_floor_peek,
    show_3d_walls: show3dWallsLocal ?? saved.show_3d_walls,
    show_3d_ceiling: show3dCeilingLocal ?? saved.show_3d_ceiling,
    show_3d_labels: show3dLabelsLocal ?? saved.show_3d_labels,
    show_3d_area_names: show3dAreaNamesLocal ?? saved.show_3d_area_names,
    shell_3d: shell3dLocal ?? saved.shell_3d,
  }
  const setLocal: {
    [TKey in ViewPrefKey]: (v: ViewPrefs[TKey] | null) => void
  } = {
    label_fit: setLabelFitLocal,
    show_fov: setShowFovLocal,
    show_fov_coverage: setCoverageLocal,
    fov_racks_block: setRacksBlockLocal,
    show_zone_labels: setShowZoneLabelsLocal,
    show_photos: setShowPhotosLocal,
    show_photo_outlines: setPhotoOutlinesLocal,
    show_trays: setShowTraysLocal,
    show_cable_links: setShowLinksLocal,
    cable_color_by: setCableColorByLocal,
    show_cable_labels: setCableLabelsLocal,
    bundle_cables: setBundleCablesLocal,
    show_objects: setShowObjectsLocal,
    color_by: setColorByLocal,
    show_racks: setShowRacksLocal,
    object_size: setObjectSizeLocal,
    icon_tiles: setIconTilesLocal,
    tile_icons: setTileIconsLocal,
    callouts: setCalloutsLocal,
    direction_lines: setDirectionLocal,
    detail: setDetailLocal,
    mute_background: setMuteBackgroundLocal,
    area_names: setAreaNamesLocal,
    show_3d_u: setShow3dULocal,
    show_3d_names: setShow3dNamesLocal,
    show_3d_names_scope: setNames3dScopeLocal,
    show_3d_names_edge: setNames3dEdgeLocal,
    show_3d_cables: setShow3dCablesLocal,
    show_3d_airflow: setShow3dAirflowLocal,
    show_3d_floor_peek: setFloorPeekLocal,
    show_3d_walls: setShow3dWallsLocal,
    show_3d_ceiling: setShow3dCeilingLocal,
    show_3d_labels: setShow3dLabelsLocal,
    show_3d_area_names: setShow3dAreaNamesLocal,
    shell_3d: setShell3dLocal,
  }

  /** Change some preferences: at once here and, for an editor, on the plan
   * in one save. */
  const setViewPrefs = (patch: Partial<ViewPrefs>) => {
    for (const key of Object.keys(patch) as ViewPrefKey[])
      (setLocal[key] as (v: unknown) => void)(patch[key])
    if (canEdit && plan) saveDefaults?.(patch)
  }
  const setViewPref = <TKey extends ViewPrefKey>(
    key: TKey,
    value: ViewPrefs[TKey]
  ) => setViewPrefs({ [key]: value })

  /** Cables off and on for a quick look, in the view shown: this visit
   * only, never saved on the plan (Display does that). */
  const toggleCables = (view3d: boolean) =>
    view3d
      ? setShow3dCablesLocal(!now.show_3d_cables)
      : setShowLinksLocal(!now.show_cable_links)

  // Reset goes back to the defaults for an editor, whose choices are the
  // plan's, and to the plan as saved for everyone else.
  const base = canEdit ? readViewPrefs(NO_STATE) : saved
  /** Those of `keys` that are not at their default, with their value. */
  const changedPrefs = (keys: readonly ViewPrefKey[]): Partial<ViewPrefs> =>
    Object.fromEntries(
      keys
        .filter((key) => !samePref(key, now[key], base[key]))
        .map((key) => [key, now[key]])
    )
  const resetPrefs = (keys: readonly ViewPrefKey[]) => {
    const changed = Object.keys(changedPrefs(keys)) as ViewPrefKey[]
    if (!changed.length) return
    if (canEdit)
      setViewPrefs(Object.fromEntries(changed.map((key) => [key, base[key]])))
    else for (const key of changed) setLocal[key](null)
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
    labelFit: now.label_fit,
    showFov: now.show_fov,
    showCoverage: now.show_fov_coverage,
    fovRacksBlock: now.fov_racks_block,
    showZoneLabels: now.show_zone_labels,
    showTrays: now.show_trays,
    showCableLinks: now.show_cable_links,
    showPhotos: now.show_photos,
    showPhotoOutlines: now.show_photo_outlines,
    /** Turn the cable links on for this session only (a trace). */
    setShowLinksLocal,
    hidden,
    setHiddenPref,
    showObjects: now.show_objects,
    show3dU: now.show_3d_u,
    show3dNames: now.show_3d_names,
    names3dScope: now.show_3d_names_scope,
    names3dEdge: now.show_3d_names_edge,
    show3dCables: now.show_3d_cables,
    show3dAirflow: now.show_3d_airflow,
    floorPeek: now.show_3d_floor_peek,
    show3dWalls: now.show_3d_walls,
    show3dCeiling: now.show_3d_ceiling,
    show3dLabels: now.show_3d_labels,
    show3dAreaNames: now.show_3d_area_names,
    shell3d: now.shell_3d,
    colorBy: now.color_by,
    showRacks: now.show_racks,
    cableColorBy: now.cable_color_by,
    showCableLabels: now.show_cable_labels,
    bundleCables: now.bundle_cables,
    objectSize: now.object_size,
    iconTiles: now.icon_tiles,
    tileIcons: now.tile_icons,
    callouts: now.callouts,
    directionLines: now.direction_lines,
    detail: now.detail,
    muteBackground: now.mute_background,
    quality3d,
    setQuality3d,
    cableScale,
    setCableScale,
    cableLook,
    setCableLook,
    areaNames: now.area_names,
    setViewPref,
    toggleCables,
    setViewPrefs,
    changedPrefs,
    resetPrefs,
  }
}

export type PlanViewPrefs = ReturnType<typeof usePlanViewPrefs>
