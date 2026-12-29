import { SlidersHorizontal } from "lucide-react"

import { FormCheckbox } from "@/components/forms"
import { BarMenuTrigger } from "@/components/map-toolbar"
import { SegmentedTabs } from "@/components/segmented-tabs"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { InfoTip } from "@/components/ui/info-tip"
import { Slider } from "@/components/ui/slider"
import { setPortLabelsShown, usePortLabelsShown } from "@/lib/port-labels-pref"
import {
  PLUGGABLES_LABEL,
  PLUGGABLES_MODES,
  setPluggablesMode,
  usePluggablesMode,
} from "@/lib/pluggables-pref"
import type { PluggablesMode } from "@/lib/pluggables-pref"
import {
  STACKS_LABEL,
  STACKS_MODES,
  setStacksMode,
  useStacksMode,
} from "@/lib/stacks-pref"
import type { StacksMode } from "@/lib/stacks-pref"
import {
  CABLE_WAYS_LABEL,
  CABLE_WAYS_MODES,
  setCableWaysFill,
  setCableWaysMode,
  useCableWaysFill,
  useCableWaysMode,
} from "@/lib/cable-ways-pref"
import type { CableWaysMode } from "@/lib/cable-ways-pref"
import { setBlanksShown, useBlanksShown } from "@/lib/blanks-pref"
import { CABLE_SCALE_MAX, CABLE_SCALE_MIN } from "@/lib/render-quality"
import type { CableLook, RenderQualitySetting } from "@/lib/render-quality"
import { useMe } from "@/lib/use-me"
import { cn } from "@/lib/utils"

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

import {
  CABLE_COLOR_BY,
  CABLE_COLOR_BY_LABEL,
  readCableColorBy,
} from "./cable-draw"
import { resolveAreaNameLook } from "./area-name-style"
import { AreaNameStyleFields } from "./area-name-style-fields"
import { ColorBySelect } from "./color-by-select"
import type { CalloutMode, DirectionLines, ObjectSize } from "./readable"
import type { DetailMode } from "./plan-detail"
import type { PlanViewPrefs, ShellMode3D } from "./use-plan-view-prefs"

/** The bar's Display popover: what the 2D plan draws, and - in 3D - what the
 * room shows up close, its cabinet shell, cables and render quality. */
export function DisplayMenu({
  view3d,
  prefs,
}: {
  view3d: boolean
  prefs: PlanViewPrefs
}) {
  const {
    colorBy,
    labelFit,
    showFov,
    showCoverage,
    fovRacksBlock,
    showZoneLabels,
    showTrays,
    showCableLinks,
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
    showPhotos,
    showPhotoOutlines,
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
    cableScale,
    setCableScale,
    cableLook,
    setCableLook,
    quality3d,
    setQuality3d,
    areaNames,
    setAreaNames,
    setViewPref,
  } = prefs
  // Port labels on this screen - the viewer's switch over the deployment's
  // choice, shared with the device page.
  const { faceplatePortLabels } = useMe()
  const portLabelsShown = usePortLabelsShown()
  // The parts in the ports - this viewer's choice, shared with the device
  // viewer and the rack's 3D view.
  const pluggables = usePluggablesMode()
  const stacks = useStacksMode()
  const ways = useCableWaysMode()
  const waysFill = useCableWaysFill()
  const blanks = useBlanksShown()
  return (
    <Popover>
      <PopoverTrigger asChild>
        <BarMenuTrigger>
          <SlidersHorizontal /> Display
        </BarMenuTrigger>
      </PopoverTrigger>
      {/* Two columns once the 3D block is in play. As one 224px stack
          this ran past the bottom of a laptop viewport and had to be
          scrolled inside; side by side it fits on screen. */}
      <PopoverContent
        align="end"
        collisionPadding={12}
        className={cn(
          "gap-1 p-2",
          view3d ? "grid w-[30rem] grid-cols-2 gap-x-3" : "w-56"
        )}
      >
        <div className="grid content-start gap-1">
          <ColorBySelect
            value={colorBy}
            onChange={(v) => setViewPref("color_by", v)}
          />
          <div className="px-2 pt-1 pb-1.5">
            <span className="mb-1 block text-[10px] font-medium tracking-[0.08em] whitespace-nowrap text-muted-foreground uppercase">
              Object size
            </span>
            <SegmentedTabs<ObjectSize>
              value={objectSize}
              onValueChange={(v) => setViewPref("object_size", v)}
              items={[
                { value: "real", label: "Real" },
                { value: "readable", label: "Readable" },
              ]}
            />
          </div>
          <FormCheckbox
            label="Tile icons"
            checked={tileIcons}
            onChange={(v) => setViewPref("tile_icons", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <FormCheckbox
            label="Icons when zoomed out"
            checked={iconTiles}
            onChange={(v) => setViewPref("icon_tiles", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <div className="px-2 pt-1 pb-1.5">
            <span className="mb-1 flex items-center gap-1 text-[10px] font-medium tracking-[0.08em] whitespace-nowrap text-muted-foreground uppercase">
              Direction line
              <InfoTip>
                The line along the front of a tile. Racks counts cabinets too. A
                selected tile always shows its line.
              </InfoTip>
            </span>
            <SegmentedTabs<DirectionLines>
              value={directionLines}
              onValueChange={(v) => setViewPref("direction_lines", v)}
              items={[
                { value: "all", label: "All" },
                { value: "racks", label: "Racks" },
                { value: "off", label: "Off" },
              ]}
            />
          </div>
          <div className="px-2 pt-1 pb-1.5">
            <span className="mb-1 flex items-center gap-1 text-[10px] font-medium tracking-[0.08em] whitespace-nowrap text-muted-foreground uppercase">
              Callouts
              <InfoTip>
                A name that will not sit clearly by its tile goes in a box
                outside the room, with a line to the tile. Its extra lines come
                from Settings → Devices & maps → Floor plans → Detail panels.
              </InfoTip>
            </span>
            <SegmentedTabs<CalloutMode>
              value={callouts}
              onValueChange={(v) => setViewPref("callouts", v)}
              items={[
                { value: "auto", label: "Auto" },
                { value: "off", label: "Off" },
              ]}
            />
          </div>
          <div className="px-2 pt-1 pb-1.5">
            <span className="mb-1 flex items-center gap-1 text-[10px] font-medium tracking-[0.08em] whitespace-nowrap text-muted-foreground uppercase">
              Detail
              <InfoTip>
                Auto shows rooms from afar, rows closer and every rack up close.
                Always full draws everything at every zoom.
              </InfoTip>
            </span>
            <SegmentedTabs<DetailMode>
              value={detail}
              onValueChange={(v) => setViewPref("detail", v)}
              items={[
                { value: "auto", label: "Auto" },
                { value: "full", label: "Always full" },
              ]}
            />
          </div>
          <div className="px-2 pt-1 pb-1.5" data-part="area-names-menu">
            <span className="mb-1.5 flex items-center gap-1 text-[10px] font-medium tracking-[0.08em] whitespace-nowrap text-muted-foreground uppercase">
              Area names
              <InfoTip>
                The plan's default for room and area names. An area can set its
                own in its inspector.
              </InfoTip>
            </span>
            <AreaNameStyleFields
              value={areaNames}
              look={resolveAreaNameLook(areaNames)}
              onChange={setAreaNames}
            />
          </div>
          <div className="my-1 h-px bg-border" />
          <FormCheckbox
            label="Muted background"
            checked={muteBackground}
            onChange={(v) => setViewPref("mute_background", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <FormCheckbox
            label="Fit labels to tiles"
            checked={labelFit}
            onChange={(v) => setViewPref("label_fit", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <FormCheckbox
            label="Camera FOV cones"
            checked={showFov}
            onChange={(v) => setViewPref("show_fov", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <FormCheckbox
            label="Camera coverage"
            checked={showCoverage}
            onChange={(v) => setViewPref("show_fov_coverage", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          {(showFov || showCoverage) && (
            <div className="flex items-center gap-1 pl-4">
              <FormCheckbox
                label="Racks block view"
                checked={fovRacksBlock}
                onChange={(v) => setViewPref("fov_racks_block", v)}
                className="items-center rounded px-2 py-1 text-[13px] hover:bg-muted/60"
              />
              <InfoTip>
                Walls always stop a camera's view; doorways let it through. With
                this on, racks and cabinets stop it too.
              </InfoTip>
            </div>
          )}
          <FormCheckbox
            label="Zone labels"
            checked={showZoneLabels}
            onChange={(v) => setViewPref("show_zone_labels", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <FormCheckbox
            label="Photos"
            checked={showPhotos}
            onChange={(v) => setViewPref("show_photos", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <FormCheckbox
            label="Photo outlines"
            checked={showPhotoOutlines}
            onChange={(v) => setViewPref("show_photo_outlines", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <div className="my-1 h-px bg-border" />
          <FormCheckbox
            label="Cable trays"
            checked={showTrays}
            onChange={(v) => setViewPref("show_trays", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          <FormCheckbox
            label="Cable links (A↔B)"
            checked={showCableLinks}
            onChange={(v) => setViewPref("show_cable_links", v)}
            className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
          />
          {showCableLinks && (
            <>
              <div className="px-2 pt-1 pb-1.5">
                <span className="mb-1 block text-[10px] font-medium tracking-[0.08em] whitespace-nowrap text-muted-foreground uppercase">
                  Color cables by
                </span>
                <Select
                  value={cableColorBy}
                  onValueChange={(v) =>
                    setViewPref("cable_color_by", readCableColorBy(v))
                  }
                >
                  <SelectTrigger
                    size="sm"
                    className="w-full text-xs"
                    aria-label="Color cables by"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {CABLE_COLOR_BY.map((c) => (
                      <SelectItem key={c} value={c} className="text-xs">
                        {CABLE_COLOR_BY_LABEL[c]}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <FormCheckbox
                label="Cable labels"
                checked={showCableLabels}
                onChange={(v) => setViewPref("show_cable_labels", v)}
                className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
              />
              <FormCheckbox
                label="Bundle parallel runs"
                checked={bundleCables}
                onChange={(v) => setViewPref("bundle_cables", v)}
                className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
              />
            </>
          )}
        </div>
        {view3d && (
          <div className="grid content-start gap-1 border-l border-border pl-3">
            <span className="px-2 text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
              3D · shown up close
            </span>
            <FormCheckbox
              label="U numbers"
              checked={show3dU}
              onChange={(v) => setViewPref("show_3d_u", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            {faceplatePortLabels && (
              <FormCheckbox
                label="Port labels"
                checked={portLabelsShown}
                onChange={setPortLabelsShown}
                className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
              />
            )}
            <FormCheckbox
              label="Device names"
              checked={show3dNames}
              onChange={(v) => setViewPref("show_3d_names", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            {show3dNames && (
              <div className="grid gap-1.5 px-2 pb-1">
                <SegmentedTabs<"all" | "selected">
                  value={names3dScope}
                  onValueChange={(v) => setViewPref("show_3d_names_scope", v)}
                  items={[
                    { value: "all", label: "All racks" },
                    { value: "selected", label: "Highlighted rack" },
                  ]}
                />
                <FormCheckbox
                  label="Names off the gear"
                  checked={names3dEdge}
                  onChange={(v) => setViewPref("show_3d_names_edge", v)}
                  className="items-center rounded px-2 py-1 text-[13px] hover:bg-muted/60"
                />
              </div>
            )}
            <FormCheckbox
              label="Cables"
              checked={show3dCables}
              onChange={(v) => setViewPref("show_3d_cables", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <div className="px-2 pt-1 pb-1.5">
              <span className="mb-1 block text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
                Pluggables
              </span>
              <SegmentedTabs<PluggablesMode>
                value={pluggables}
                onValueChange={setPluggablesMode}
                label="Pluggables"
                items={PLUGGABLES_MODES.map((m) => ({
                  value: m,
                  label: PLUGGABLES_LABEL[m],
                }))}
              />
            </div>
            <div className="px-2 pt-1 pb-1.5">
              <span className="mb-1 block text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
                Stacks
              </span>
              <SegmentedTabs<StacksMode>
                value={stacks}
                onValueChange={setStacksMode}
                label="Stacks"
                items={STACKS_MODES.map((m) => ({
                  value: m,
                  label: STACKS_LABEL[m],
                }))}
              />
            </div>
            <div className="px-2 pt-1 pb-1.5">
              <span className="mb-1 block text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
                Cable routes
              </span>
              <SegmentedTabs<CableWaysMode>
                value={ways}
                onValueChange={setCableWaysMode}
                label="Cable routes"
                items={CABLE_WAYS_MODES.map((m) => ({
                  value: m,
                  label: CABLE_WAYS_LABEL[m],
                }))}
              />
            </div>
            <FormCheckbox
              label="Fill"
              checked={waysFill}
              onChange={setCableWaysFill}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <FormCheckbox
              label="Blanks"
              checked={blanks}
              onChange={setBlanksShown}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <FormCheckbox
              label="Airflow"
              checked={show3dAirflow}
              onChange={(v) => setViewPref("show_3d_airflow", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <FormCheckbox
              label="Lift raised floor"
              checked={floorPeek}
              onChange={(v) => setViewPref("show_3d_floor_peek", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <FormCheckbox
              label="Walls"
              checked={show3dWalls}
              onChange={(v) => setViewPref("show_3d_walls", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <FormCheckbox
              label="Ceiling"
              checked={show3dCeiling}
              onChange={(v) => setViewPref("show_3d_ceiling", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <FormCheckbox
              label="Labels"
              checked={show3dLabels}
              onChange={(v) => setViewPref("show_3d_labels", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <FormCheckbox
              label="Room & area names"
              checked={show3dAreaNames}
              onChange={(v) => setViewPref("show_3d_area_names", v)}
              className="items-center rounded px-2 py-1.5 text-[13px] hover:bg-muted/60"
            />
            <div className="px-2 pt-1.5 pb-1">
              <span className="mb-1 block text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
                Cabinet shell
              </span>
              <SegmentedTabs<ShellMode3D>
                value={shell3d}
                onValueChange={setShellMode}
                items={[
                  { value: "solid", label: "Solid" },
                  { value: "cutaway", label: "Cutaway" },
                  { value: "xray", label: "X-ray" },
                ]}
              />
            </div>
            <div className="px-2 pt-1.5 pb-1">
              <div className="mb-1 flex items-baseline justify-between">
                <span className="text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
                  Cable thickness
                </span>
                <span className="num text-[11px] text-muted-foreground">
                  {cableScale === 1 ? "life size" : `×${cableScale}`}
                </span>
              </div>
              <Slider
                min={CABLE_SCALE_MIN}
                max={CABLE_SCALE_MAX}
                step={0.25}
                value={[cableScale]}
                onValueChange={(v) => setCableScale(v[0])}
              />
              <SegmentedTabs<CableLook>
                className="mt-2"
                value={cableLook}
                onValueChange={setCableLook}
                items={[
                  { value: "auto", label: "Auto" },
                  { value: "tubes", label: "Tubes" },
                  { value: "lines", label: "Lines" },
                ]}
              />
            </div>
            <div className="px-2 pt-1.5 pb-1">
              <span className="mb-1 block text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
                Quality - this device
              </span>
              <SegmentedTabs<RenderQualitySetting>
                wrap
                value={quality3d}
                onValueChange={setQuality3d}
                items={[
                  { value: "auto", label: "Auto" },
                  { value: "flat", label: "Flat" },
                  { value: "low", label: "Low" },
                  { value: "medium", label: "Med" },
                  { value: "high", label: "High" },
                ]}
              />
              <p className="mt-1 text-[10px] leading-snug text-muted-foreground">
                Shadows and ambient occlusion. Flat turns the light rig off
                entirely. Saved per device, not on the plan - Auto probes the
                GPU.
              </p>
            </div>
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}
