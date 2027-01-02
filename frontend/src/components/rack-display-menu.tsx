import {
  DisplayDivider,
  DisplayPopover,
  DisplaySelect,
  DisplaySwitch,
} from "@/components/display-row"
import { setBlanksShown, useBlanksShown } from "@/lib/blanks-pref"
import {
  CABLE_SHAPE_LABEL,
  CABLE_SHAPES,
  CABLE_WAYS_LABEL,
  CABLE_WAYS_MODES,
  setCableShape,
  setCableWaysFill,
  setCableWaysMode,
  useCableShapeChoice,
  useCableWaysFill,
  useCableWaysMode,
} from "@/lib/cable-ways-pref"
import { setLidsShown, useLidsShown } from "@/lib/lids-pref"
import {
  PLUGGABLES_LABEL,
  PLUGGABLES_MODES,
  setPluggablesMode,
  usePluggablesMode,
} from "@/lib/pluggables-pref"
import type { CableWaysMode } from "@/lib/cable-ways-pref"
import { setPortLabelsShown, usePortLabelsShown } from "@/lib/port-labels-pref"
import type { RenderQuality } from "@/lib/render-quality"
import {
  STACKS_LABEL,
  STACKS_MODES,
  setStacksMode,
  useStacksMode,
} from "@/lib/stacks-pref"
import { useMe } from "@/lib/use-me"

// The rows a rack's and a device's 3D view share with the room's Display
// menu: the same words for the same choices, kept in this browser.

const options = <TValue extends string>(
  values: readonly TValue[],
  labels: Record<TValue, string>
) => values.map((value) => ({ value, label: labels[value] }))

export function PluggablesRow() {
  return (
    <DisplaySelect
      label="Pluggables"
      info="Transceivers, plugs and cords in the ports."
      value={usePluggablesMode()}
      options={options(PLUGGABLES_MODES, PLUGGABLES_LABEL)}
      onChange={setPluggablesMode}
    />
  )
}

export function StackCablesRow({ disabled }: { disabled?: string | false }) {
  return (
    <DisplaySelect
      label="Stack cables"
      disabled={disabled}
      value={useStacksMode()}
      options={options(STACKS_MODES, STACKS_LABEL)}
      onChange={setStacksMode}
    />
  )
}

/** The lids of the cable managers and wiring ducts, in a view that shows its cables as
 * `cables`. */
export function LidsRow({ cables }: { cables: CableWaysMode }) {
  return (
    <DisplaySwitch
      label="Lids"
      info="The lids of the cable managers and wiring ducts."
      shortcut="L"
      checked={useLidsShown(cables)}
      onChange={setLidsShown}
    />
  )
}

/** The Display menu of a cabinet's 3D view. */
export function CabinetDisplayMenu({
  cables,
  onCables,
}: {
  /** Whether the view draws any cables. */
  cables: boolean
  onCables: (on: boolean) => void
}) {
  const { faceplatePortLabels } = useMe()
  const portLabels = usePortLabelsShown()
  const ways = useCableWaysMode()
  return (
    <DisplayPopover>
      <PluggablesRow />
      {faceplatePortLabels && (
        <DisplaySwitch
          label="Port labels"
          checked={portLabels}
          onChange={setPortLabelsShown}
        />
      )}
      <DisplayDivider />
      <DisplaySwitch
        label="Cables"
        shortcut="K"
        checked={cables}
        onChange={onCables}
      />
      <LidsRow cables={cables ? ways : "hide"} />
    </DisplayPopover>
  )
}

/** The Display menu of a rack's 3D view. */
export function RackDisplayMenu({
  quality,
  cables,
  onCables,
}: {
  quality: RenderQuality
  /** Whether the view draws any cables. */
  cables: boolean
  onCables: (on: boolean) => void
}) {
  const { faceplatePortLabels } = useMe()
  const portLabels = usePortLabelsShown()
  const shape = useCableShapeChoice(quality)
  const ways = useCableWaysMode()
  const fill = useCableWaysFill()
  const blanks = useBlanksShown()
  const needsCables = !cables && "Only with Cables on"
  return (
    <DisplayPopover>
      <PluggablesRow />
      {faceplatePortLabels && (
        <DisplaySwitch
          label="Port labels"
          checked={portLabels}
          onChange={setPortLabelsShown}
        />
      )}
      <DisplaySwitch
        label="Blank panels"
        checked={blanks}
        onChange={setBlanksShown}
      />
      <DisplayDivider />
      <DisplaySwitch
        label="Cables"
        shortcut="K"
        checked={cables}
        onChange={onCables}
      />
      <DisplaySelect
        label="Cables in racks"
        disabled={needsCables}
        value={ways}
        options={options(CABLE_WAYS_MODES, CABLE_WAYS_LABEL)}
        onChange={setCableWaysMode}
      />
      <DisplaySelect
        label="Cable shape"
        info="Natural lets short cables hang from port to port."
        disabled={needsCables || shape.disabled}
        value={shape.value}
        options={options(CABLE_SHAPES, CABLE_SHAPE_LABEL)}
        onChange={setCableShape}
      />
      <StackCablesRow disabled={needsCables} />
      <LidsRow cables={cables ? ways : "hide"} />
      <DisplaySwitch
        label="Cable manager fill"
        info="Colors each cable manager by how full it is."
        checked={fill}
        onChange={setCableWaysFill}
      />
    </DisplayPopover>
  )
}
