import { useState } from "react"
import { ChevronDown } from "lucide-react"
import { toast } from "sonner"

import {
  DISPLAY_CONTROL,
  DisplayDivider,
  DisplayPopover,
  DisplayRow,
  DisplaySelect,
  DisplaySlider,
  DisplaySwitch,
} from "@/components/display-row"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import { InfoTip } from "@/components/ui/info-tip"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { setBlanksShown, useBlanksShown } from "@/lib/blanks-pref"
import {
  CABLE_SHAPE_DEFAULT,
  CABLE_SHAPE_LABEL,
  CABLE_SHAPES,
  CABLE_WAYS_LABEL,
  CABLE_WAYS_MODES,
  setCableShape,
  setCableWaysFill,
  setCableWaysMode,
  useCableShape,
  useCableShapeChoice,
  useCableWaysFill,
  useCableWaysMode,
} from "@/lib/cable-ways-pref"
import { setLidsShown, useLidsChoice } from "@/lib/lids-pref"
import {
  PLUGGABLES_LABEL,
  PLUGGABLES_MODES,
  setPluggablesMode,
  usePluggablesMode,
} from "@/lib/pluggables-pref"
import { setPortsOutlined, usePortsOutlined } from "@/lib/ports-outlined"
import { setPortLabelsShown, usePortLabelsShown } from "@/lib/port-labels-pref"
import {
  CABLE_SCALE_MAX,
  CABLE_SCALE_MIN,
  roomQuality,
} from "@/lib/render-quality"
import { useDrawnRoomQuality } from "@/lib/room-quality"
import {
  STACKS_LABEL,
  STACKS_MODES,
  setStacksMode,
  useStacksMode,
} from "@/lib/stacks-pref"
import { LidsRow } from "@/components/rack-display-menu"
import { useMe } from "@/lib/use-me"
import { cn } from "@/lib/utils"

import { AREA_NAME_SIZES, resolveAreaNameLook } from "./area-name-style"
import { AreaNameStyleFields, POSITION_NAME } from "./area-name-style-fields"
import { CABLE_COLOR_BY, CABLE_COLOR_BY_LABEL } from "./cable-draw"
import {
  DISPLAY_TABS,
  readDisplayTab,
  storeDisplayTab,
  tabLabel,
} from "./display-tab"
import type { DisplayTab } from "./display-tab"
import { COLOR_BY_LABEL } from "./tile-paint"
import type { ColorBy } from "./tile-paint"
import type { PlanViewPrefs, ViewPrefKey } from "./use-plan-view-prefs"

/** Color by in groups: the plan's own look, how full a rack is, and the
 * rack's catalog colours. */
const COLOR_GROUPS = (
  [
    ["type"],
    ["space", "power", "cooling", "ports", "panel_ports"],
    ["role", "status"],
  ] satisfies ColorBy[][]
).map((group) => group.map((c) => ({ value: c, label: COLOR_BY_LABEL[c] })))

/** What both views' menus show. */
const SHARED_KEYS = [
  "color_by",
  "object_size",
  "icon_tiles",
  "callouts",
  "show_zone_labels",
  "show_fov",
  "fov_racks_block",
  "mute_background",
] as const satisfies ViewPrefKey[]

/** The plan preferences each view's menu shows, which its Reset takes. */
const KEYS_2D: readonly ViewPrefKey[] = [
  ...SHARED_KEYS,
  "detail",
  "tile_icons",
  "direction_lines",
  "label_fit",
  "show_photos",
  "show_photo_outlines",
  "show_trays",
  "show_cable_links",
  "cable_color_by",
  "show_cable_labels",
  "bundle_cables",
  "area_names",
  "show_fov_coverage",
]
const KEYS_3D: readonly ViewPrefKey[] = [
  ...SHARED_KEYS,
  "shell_3d",
  "show_3d_names",
  "show_3d_names_scope",
  "show_3d_names_edge",
  "show_3d_u",
  "show_3d_airflow",
  "show_3d_cables",
  "show_3d_walls",
  "show_3d_ceiling",
  "show_3d_floor_peek",
  "show_3d_labels",
  "show_3d_area_names",
]

/** The bar's Display menu: Color by, then what the present view draws in
 * three tabs. Only settings with an effect in that view are listed; one that
 * waits for another is greyed and says for which. */
export function DisplayMenu({
  view3d,
  prefs,
}: {
  view3d: boolean
  prefs: PlanViewPrefs
}) {
  const [tab, setTab] = useState<DisplayTab>(readDisplayTab)
  return (
    <DisplayPopover>
      <DisplaySettings
        view3d={view3d}
        prefs={prefs}
        tab={tab}
        onTabChange={setTab}
      />
    </DisplayPopover>
  )
}

/** What the open menu holds. */
function DisplaySettings({
  view3d,
  prefs,
  tab,
  onTabChange,
}: {
  view3d: boolean
  prefs: PlanViewPrefs
  tab: DisplayTab
  onTabChange: (tab: DisplayTab) => void
}) {
  const browser = useBrowserPrefs(prefs)
  const keys = view3d ? KEYS_3D : KEYS_2D
  const changed = prefs.changedPrefs(keys)
  const changedHere = view3d ? browser.filter((p) => p.changed) : []
  const isDefault = !Object.keys(changed).length && !changedHere.length

  const reset = () => {
    prefs.resetPrefs(keys)
    for (const p of changedHere) p.reset()
    toast.success("Display reset", {
      action: {
        label: "Undo",
        onClick: () => {
          if (Object.keys(changed).length) prefs.setViewPrefs(changed)
          for (const p of changedHere) p.restore()
        },
      },
    })
  }

  const Tab = (view3d ? TABS_3D : TABS_2D)[tab]
  return (
    <>
      <DisplaySelect
        label="Color by"
        value={prefs.colorBy}
        options={COLOR_GROUPS}
        onChange={(v) => prefs.setViewPref("color_by", v)}
      />
      <SegmentedTabs<DisplayTab>
        className="mt-1.5 mb-1"
        label="Display settings"
        value={tab}
        onValueChange={(v) => {
          onTabChange(v)
          storeDisplayTab(v)
        }}
        items={DISPLAY_TABS.map((t) => ({
          value: t,
          label: tabLabel(t, view3d),
        }))}
      />
      {/* As tall as the view's longest tab, so the menu keeps its size
          from tab to tab. */}
      <section
        aria-label={tabLabel(tab, view3d)}
        className={view3d ? "min-h-[23.75rem]" : "min-h-[19.125rem]"}
      >
        <Tab prefs={prefs} />
      </section>
      <DisplayDivider />
      <Button
        variant="ghost"
        size="sm"
        className="h-7 self-start px-2 text-xs text-muted-foreground"
        disabled={isDefault}
        onClick={reset}
      >
        Reset to default
      </Button>
    </>
  )
}

interface TabProps {
  prefs: PlanViewPrefs
}

/** The settings kept in this browser, all of them 3D: whether each is off
 * its default, and how to put it there and back. */
function useBrowserPrefs(prefs: PlanViewPrefs) {
  const one = <TValue,>(
    value: TValue,
    base: TValue,
    set: (v: TValue) => void
  ) => ({
    changed: value !== base,
    reset: () => set(base),
    restore: () => set(value),
  })
  const { faceplatePortLabels } = useMe()
  const portLabels = usePortLabelsShown()
  return [
    // Not in the menu, so not reset, while the installation has them off.
    one(portLabels || !faceplatePortLabels, true, setPortLabelsShown),
    one(usePluggablesMode(), "show", setPluggablesMode),
    one(usePortsOutlined(), false, setPortsOutlined),
    one(useBlanksShown(), true, setBlanksShown),
    one(useStacksMode(), "show", setStacksMode),
    one(useCableShape(), CABLE_SHAPE_DEFAULT, setCableShape),
    one(useCableWaysMode(), "show", setCableWaysMode),
    one(useCableWaysFill(), false, setCableWaysFill),
    one(useLidsChoice(), null, setLidsShown),
    one(prefs.cableScale, 1, prefs.setCableScale),
    one(prefs.cableLook, "auto", prefs.setCableLook),
    one(prefs.quality3d, "auto", prefs.setQuality3d),
  ]
}

const CALLOUTS_INFO =
  "A name that doesn't fit goes in a box beside the object, with a line to it."
const RACKS_BLOCK_INFO =
  "Walls always stop a camera's view, and doors let it through. With this on, racks and cabinets stop it too."

// ── 2D ───────────────────────────────────────────────────────────────

function Objects2D({ prefs }: TabProps) {
  const { setViewPref } = prefs
  return (
    <>
      <DisplaySelect
        label="Object size"
        info="Readable keeps small objects large enough to see. Real draws their true size."
        value={prefs.objectSize}
        options={[
          { value: "readable", label: "Readable" },
          { value: "real", label: "Real" },
        ]}
        onChange={(v) => setViewPref("object_size", v)}
      />
      <DisplaySelect
        label="Detail"
        info="Auto shows rooms from afar, rows closer and every rack up close. Always full draws everything at every zoom."
        value={prefs.detail}
        options={[
          { value: "auto", label: "Auto" },
          { value: "full", label: "Always full" },
        ]}
        onChange={(v) => setViewPref("detail", v)}
      />
      <DisplaySelect
        label="Direction line"
        info="The line along the front of a tile. Racks counts cabinets too. A selected tile always shows it."
        value={prefs.directionLines}
        options={[
          { value: "all", label: "All" },
          { value: "racks", label: "Racks" },
          { value: "off", label: "Off" },
        ]}
        onChange={(v) => setViewPref("direction_lines", v)}
      />
      <DisplayDivider />
      <DisplaySwitch
        label="Tile icons"
        checked={prefs.tileIcons}
        onChange={(v) => setViewPref("tile_icons", v)}
      />
      <DisplaySwitch
        label="Icons when zoomed out"
        checked={prefs.iconTiles}
        onChange={(v) => setViewPref("icon_tiles", v)}
      />
      <DisplaySwitch
        label="Callouts"
        info={CALLOUTS_INFO}
        checked={prefs.callouts === "auto"}
        onChange={(v) => setViewPref("callouts", v ? "auto" : "off")}
      />
      <DisplaySwitch
        label="Fit labels to tiles"
        checked={prefs.labelFit}
        onChange={(v) => setViewPref("label_fit", v)}
      />
      <DisplayDivider />
      <DisplaySwitch
        label="Photos"
        checked={prefs.showPhotos}
        onChange={(v) => setViewPref("show_photos", v)}
      />
      {/* Never greyed: a tile can be shown as its photo on its own. */}
      <DisplaySwitch
        label="Photo outlines"
        checked={prefs.showPhotoOutlines}
        onChange={(v) => setViewPref("show_photo_outlines", v)}
      />
    </>
  )
}

function Cables2D({ prefs }: TabProps) {
  const { setViewPref } = prefs
  const needsCables =
    !prefs.showCableLinks && "Only with Cables between objects on"
  return (
    <>
      <DisplaySwitch
        label="Cable trays"
        checked={prefs.showTrays}
        onChange={(v) => setViewPref("show_trays", v)}
      />
      <DisplaySwitch
        label="Cables between objects"
        checked={prefs.showCableLinks}
        onChange={(v) => setViewPref("show_cable_links", v)}
      />
      <DisplayDivider />
      <DisplaySelect
        label="Color cables by"
        disabled={needsCables}
        value={prefs.cableColorBy}
        options={CABLE_COLOR_BY.map((c) => ({
          value: c,
          label: CABLE_COLOR_BY_LABEL[c],
        }))}
        onChange={(v) => setViewPref("cable_color_by", v)}
      />
      <DisplaySwitch
        label="Cable labels"
        disabled={needsCables}
        checked={prefs.showCableLabels}
        onChange={(v) => setViewPref("show_cable_labels", v)}
      />
      <DisplaySwitch
        label="Bundle parallel runs"
        disabled={needsCables}
        checked={prefs.bundleCables}
        onChange={(v) => setViewPref("bundle_cables", v)}
      />
    </>
  )
}

function Plan2D({ prefs }: TabProps) {
  const { setViewPref } = prefs
  return (
    <>
      <AreaNamesRow prefs={prefs} />
      <DisplaySwitch
        label="Zone labels"
        checked={prefs.showZoneLabels}
        onChange={(v) => setViewPref("show_zone_labels", v)}
      />
      <DisplayDivider />
      <DisplaySwitch
        label="Camera cones"
        checked={prefs.showFov}
        onChange={(v) => setViewPref("show_fov", v)}
      />
      <DisplaySwitch
        label="Camera coverage"
        info="Marks the floor that no camera sees."
        checked={prefs.showCoverage}
        onChange={(v) => setViewPref("show_fov_coverage", v)}
      />
      <DisplaySwitch
        label="Racks block view"
        info={RACKS_BLOCK_INFO}
        disabled={
          !prefs.showFov &&
          !prefs.showCoverage &&
          "Only with Camera cones or Camera coverage on"
        }
        checked={prefs.fovRacksBlock}
        onChange={(v) => setViewPref("fov_racks_block", v)}
      />
      <DisplayDivider />
      <DisplaySwitch
        label="Muted background"
        checked={prefs.muteBackground}
        onChange={(v) => setViewPref("mute_background", v)}
      />
    </>
  )
}

/** The names' style behind one control that reads what is chosen. */
function AreaNamesRow({ prefs }: TabProps) {
  const look = resolveAreaNameLook(prefs.areaNames)
  const size = AREA_NAME_SIZES.find((s) => s.key === look.size)?.label
  const style = `${POSITION_NAME[look.position]}, ${size}`
  return (
    <DisplayRow label="Room and area names">
      {({ id }) => (
        <Popover>
          <PopoverTrigger asChild>
            <Button
              id={id}
              aria-label={`Room and area names: ${style}`}
              variant="outline"
              size="sm"
              className={cn(
                DISPLAY_CONTROL,
                "h-7 justify-between px-2.5 text-xs font-normal"
              )}
            >
              {style}
              <ChevronDown className="size-3.5 text-muted-foreground" />
            </Button>
          </PopoverTrigger>
          <PopoverContent
            align="end"
            aria-label="Room and area names"
            className="w-72 gap-3 p-3"
          >
            <span className="flex items-center gap-1 text-[13px] font-medium">
              Room and area names
              <InfoTip>
                For the whole plan. An area can have its own style, in its
                panel.
              </InfoTip>
            </span>
            <AreaNameStyleFields
              value={prefs.areaNames}
              look={look}
              onChange={(v) => prefs.setViewPref("area_names", v)}
            />
          </PopoverContent>
        </Popover>
      )}
    </DisplayRow>
  )
}

// ── 3D ───────────────────────────────────────────────────────────────

function Racks3D({ prefs }: TabProps) {
  const { setViewPref, setViewPrefs } = prefs
  // Port labels on this screen - the viewer's switch over the deployment's
  // choice, shared with the device page.
  const { faceplatePortLabels } = useMe()
  const portLabels = usePortLabelsShown()
  const pluggables = usePluggablesMode()
  const ports = usePortsOutlined()
  const blanks = useBlanksShown()
  const names = prefs.show3dNames ? prefs.names3dScope : "off"
  return (
    <>
      <DisplaySelect
        label="Cabinets"
        info="Cutaway leaves the doors and sides off. X-ray also makes walls and floors see-through."
        value={prefs.shell3d}
        options={[
          { value: "solid", label: "Solid" },
          { value: "cutaway", label: "Cutaway" },
          { value: "xray", label: "X-ray" },
        ]}
        onChange={(v) => setViewPref("shell_3d", v)}
      />
      <DisplayDivider />
      <DisplaySelect
        label="Object names"
        info="Readable gives all names the same size on the screen. Real writes them on the objects. In 2D this is Object size."
        value={prefs.objectSize}
        options={[
          { value: "readable", label: "Readable" },
          { value: "real", label: "Real" },
        ]}
        onChange={(v) => setViewPref("object_size", v)}
      />
      <DisplaySwitch
        label="Icons at the names"
        info="In 2D this is Icons when zoomed out."
        disabled={
          prefs.objectSize !== "readable" && "Only with Object names Readable"
        }
        checked={prefs.iconTiles}
        onChange={(v) => setViewPref("icon_tiles", v)}
      />
      <DisplaySwitch
        label="Callouts"
        info={CALLOUTS_INFO}
        checked={prefs.callouts === "auto"}
        onChange={(v) => setViewPref("callouts", v ? "auto" : "off")}
      />
      <DisplayDivider />
      <DisplaySelect
        label="Device names"
        info="The names on devices in racks. They show when you are close, as do port labels and U numbers."
        value={names}
        options={[
          { value: "off", label: "Off" },
          { value: "selected", label: "Highlighted rack" },
          { value: "all", label: "All racks" },
        ]}
        onChange={(v) =>
          setViewPrefs(
            v === "off"
              ? { show_3d_names: false }
              : { show_3d_names: true, show_3d_names_scope: v }
          )
        }
      />
      <DisplaySwitch
        label="Names beside the devices"
        disabled={!prefs.show3dNames && "Only with Device names on"}
        checked={prefs.names3dEdge}
        onChange={(v) => setViewPref("show_3d_names_edge", v)}
      />
      {faceplatePortLabels && (
        <DisplaySwitch
          label="Port labels"
          checked={portLabels}
          onChange={setPortLabelsShown}
        />
      )}
      <DisplaySwitch
        label="U numbers"
        checked={prefs.show3dU}
        onChange={(v) => setViewPref("show_3d_u", v)}
      />
      <DisplayDivider />
      <DisplaySelect
        label="Pluggables"
        value={pluggables}
        options={PLUGGABLES_MODES.map((m) => ({
          value: m,
          label: PLUGGABLES_LABEL[m],
        }))}
        onChange={setPluggablesMode}
      />
      <DisplaySwitch
        label="Ports"
        info="Outlines every port and makes the plugs and cables see-through."
        checked={ports}
        onChange={setPortsOutlined}
      />
      <DisplaySwitch
        label="Blank panels"
        checked={blanks}
        onChange={setBlanksShown}
      />
      <DisplaySwitch
        label="Airflow"
        checked={prefs.show3dAirflow}
        onChange={(v) => setViewPref("show_3d_airflow", v)}
      />
    </>
  )
}

function Cables3D({ prefs }: TabProps) {
  const { cableScale, setViewPref } = prefs
  const ways = useCableWaysMode()
  const fill = useCableWaysFill()
  const stacks = useStacksMode()
  const drawn = useDrawnRoomQuality()
  const shape = useCableShapeChoice(drawn ?? roomQuality(prefs.quality3d))
  const needsCables = !prefs.show3dCables && "Only with Cables on"
  return (
    <>
      <DisplaySwitch
        label="Cables"
        shortcut="K"
        checked={prefs.show3dCables}
        onChange={(v) => setViewPref("show_3d_cables", v)}
      />
      <DisplaySelect
        label="Shape"
        info="Natural lets short cables hang from port to port in the racks near you."
        disabled={
          needsCables ||
          (shape.disabled && prefs.quality3d === "auto"
            ? "Auto draws this room at 3D quality Low"
            : shape.disabled)
        }
        value={shape.value}
        options={CABLE_SHAPES.map((s) => ({
          value: s,
          label: CABLE_SHAPE_LABEL[s],
        }))}
        onChange={setCableShape}
      />
      <DisplaySlider
        label="Thickness"
        disabled={needsCables}
        value={cableScale}
        valueText={cableScale === 1 ? "Real size" : `× ${cableScale}`}
        min={CABLE_SCALE_MIN}
        max={CABLE_SCALE_MAX}
        step={0.25}
        onChange={prefs.setCableScale}
      />
      <DisplaySelect
        label="Draw as"
        info="Auto draws tubes, and lines when there are very many cables."
        disabled={needsCables}
        value={prefs.cableLook}
        options={[
          { value: "auto", label: "Auto" },
          { value: "tubes", label: "Tubes" },
          { value: "lines", label: "Lines" },
        ]}
        onChange={prefs.setCableLook}
      />
      <DisplayDivider />
      <DisplaySelect
        label="Cables in racks"
        info="Cables with a route in the rack."
        disabled={needsCables}
        value={ways}
        options={CABLE_WAYS_MODES.map((m) => ({
          value: m,
          label: CABLE_WAYS_LABEL[m],
        }))}
        onChange={setCableWaysMode}
      />
      <DisplaySelect
        label="Stack cables"
        disabled={needsCables}
        value={stacks}
        options={STACKS_MODES.map((m) => ({
          value: m,
          label: STACKS_LABEL[m],
        }))}
        onChange={setStacksMode}
      />
      <LidsRow cables={prefs.show3dCables ? ways : "hide"} />
      <DisplaySwitch
        label="Cable manager fill"
        info="Colors each cable manager in the racks by how full it is."
        checked={fill}
        onChange={setCableWaysFill}
      />
    </>
  )
}

function Room3D({ prefs }: TabProps) {
  const { setViewPref } = prefs
  const xray = prefs.shell3d === "xray"
  return (
    <>
      <DisplaySwitch
        label="Walls"
        checked={prefs.show3dWalls}
        onChange={(v) => setViewPref("show_3d_walls", v)}
      />
      <DisplaySwitch
        label="Ceiling"
        disabled={xray && "Not drawn with Cabinets X-ray"}
        checked={prefs.show3dCeiling}
        onChange={(v) => setViewPref("show_3d_ceiling", v)}
      />
      <DisplaySwitch
        label="Lift raised floor"
        disabled={xray && "Always lifted with Cabinets X-ray"}
        checked={prefs.floorPeek}
        onChange={(v) => setViewPref("show_3d_floor_peek", v)}
      />
      <DisplayDivider />
      <DisplaySwitch
        label="Room and area names"
        checked={prefs.show3dAreaNames}
        onChange={(v) => setViewPref("show_3d_area_names", v)}
      />
      <DisplaySwitch
        label="Labels"
        info="The labels placed on the plan, and the names of trays."
        checked={prefs.show3dLabels}
        onChange={(v) => setViewPref("show_3d_labels", v)}
      />
      <DisplaySwitch
        label="Zone labels"
        checked={prefs.showZoneLabels}
        onChange={(v) => setViewPref("show_zone_labels", v)}
      />
      <DisplayDivider />
      <DisplaySwitch
        label="Camera cones"
        checked={prefs.showFov}
        onChange={(v) => setViewPref("show_fov", v)}
      />
      <DisplaySwitch
        label="Racks block view"
        info={RACKS_BLOCK_INFO}
        disabled={!prefs.showFov && "Only with Camera cones on"}
        checked={prefs.fovRacksBlock}
        onChange={(v) => setViewPref("fov_racks_block", v)}
      />
      <DisplayDivider />
      <DisplaySwitch
        label="Muted background"
        checked={prefs.muteBackground}
        onChange={(v) => setViewPref("mute_background", v)}
      />
      <DisplaySelect
        label="3D quality"
        info="Shadows and shading. Auto picks by your graphics card. Flat has neither. Kept in this browser."
        value={prefs.quality3d}
        options={[
          { value: "auto", label: "Auto" },
          { value: "flat", label: "Flat" },
          { value: "low", label: "Low" },
          { value: "medium", label: "Medium" },
          { value: "high", label: "High" },
        ]}
        onChange={prefs.setQuality3d}
      />
    </>
  )
}

const TABS_2D = { objects: Objects2D, cables: Cables2D, room: Plan2D }
const TABS_3D = { objects: Racks3D, cables: Cables3D, room: Room3D }
