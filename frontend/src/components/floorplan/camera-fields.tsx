import type {
  CameraAim,
  CameraJoint,
  FloorPlanTile,
  FovAnchor,
} from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Field, FormCheckbox } from "@/components/forms"
import { Input } from "@/components/ui/input"
import { Slider } from "@/components/ui/slider"
import { cn } from "@/lib/utils"

import { AIM_FIELD, jointAngle, jointAt } from "./camera-pose"
import { LENS_REACH_M, lensesOf, tileFov } from "./camera-view"

/** A drag of a slider: its edits between the two are one undo step. */
export interface EditGesture {
  start: () => void
  end: () => void
}

type Change = (patch: Partial<FloorPlanTile>) => void

const HEAD =
  "text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase"

/** No view of its own set by hand: the lens says it. The reach stays. */
const BY_LENS = {
  fov_deg: null,
  fov_direction: null,
  fov_anchor: "",
  fov_ptz: false,
} as const

const JOINT_LABEL: Record<CameraJoint["name"], string> = {
  pan: "Turn",
  tilt: "Tilt",
  roll: "Rotate",
}

/** The aim of a camera whose model turns: only the joints it has, within
 * their limits. With a view set by hand the camera is turned to that
 * (hand-view.ts): the sliders show it, and Turn or Tilt takes over from
 * there with the lens. Rotate goes with either. */
export function AimFields({
  tile,
  handAim,
  onChange,
  gesture,
}: {
  tile: FloorPlanTile
  /** How a view set by hand turns the camera (planHandAim). */
  handAim?: CameraAim | null
  onChange: Change
  gesture?: EditGesture
}) {
  const joints = tile.linked?.camera?.joints ?? []
  if (!joints.length) return null
  const at = handAim ?? tile
  const set = (j: CameraJoint, v: number) => {
    const aim = { [AIM_FIELD[j.name]]: jointAngle(j, v) }
    onChange(
      handAim && j.name !== "roll" ? { ...handAim, ...BY_LENS, ...aim } : aim
    )
  }
  const aimed = joints.some(
    (j) => tile[AIM_FIELD[j.name]] != null && (!handAim || j.name === "roll")
  )
  return (
    <div className="grid gap-3" data-part="aim">
      <div className="flex h-6 items-center justify-between">
        <span className={HEAD}>Aim</span>
        {aimed && (
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-xs"
            onClick={() =>
              onChange({ aim_pan: null, aim_tilt: null, aim_roll: null })
            }
          >
            Reset
          </Button>
        )}
      </div>
      {joints.map((j) => {
        const min = j.endless ? -180 : j.min
        const max = j.endless ? 180 : j.max
        return (
          <FovSlider
            key={j.name}
            label={JOINT_LABEL[j.name]}
            value={jointAt(j, at)}
            min={min}
            max={max}
            limit={max}
            unit="°"
            gesture={gesture}
            onChange={(v) => set(j, v)}
          />
        )
      })}
    </div>
  )
}

/** What a camera sees: its lens's field of view, or one set by hand. */
export function FovFields({
  tile,
  cellMm,
  onChange,
  gesture,
  bearing,
}: {
  tile: FloorPlanTile
  cellMm: number
  /** The way its lens looks now (plan degrees): where a view set by hand
   * starts. */
  bearing?: number
  onChange: Change
  gesture?: EditGesture
}) {
  const camera = lensesOf(tile)
  const hasLens = !!tile.linked?.camera?.lenses.length
  const fov = tileFov(tile)
  const cells = camera
    ? (tile.fov_distance ?? Math.round((LENS_REACH_M * 1000) / cellMm))
    : fov.distance
  const reach = (
    <FovSlider
      label="Reach"
      value={cells}
      min={1}
      max={50}
      limit={FOV_DISTANCE_LIMIT}
      unit=" cells"
      gesture={gesture}
      onChange={(v) => onChange({ fov_distance: v })}
    />
  )
  return (
    <div className="grid gap-2">
      <div className="flex h-6 items-center justify-between">
        <span className={HEAD}>Field of view</span>
        {hasLens && (
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-xs"
            onClick={() =>
              onChange(
                camera
                  ? {
                      fov_deg: Math.min(
                        360,
                        Math.max(10, Math.round(camera.lenses[0].h))
                      ),
                      fov_direction: bearing ?? tile.orientation,
                      fov_distance: cells,
                    }
                  : {
                      fov_deg: null,
                      fov_direction: null,
                      fov_distance: null,
                      fov_anchor: "",
                      fov_ptz: false,
                    }
              )
            }
          >
            {camera ? "Set by hand" : "Use the lens"}
          </Button>
        )}
      </div>
      {camera ? (
        <div className="grid gap-3">
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-[12px]">
            {camera.lenses.map((l) => (
              <div key={l.name} className="contents">
                <dt className="truncate text-muted-foreground">
                  {camera.lenses.length > 1 ? `Lens ${l.name}` : "Lens"}
                </dt>
                <dd className="num whitespace-nowrap">
                  {l.h}° × {l.v}°
                </dd>
              </div>
            ))}
          </dl>
          {reach}
        </div>
      ) : (
        <>
          <FormCheckbox
            label={
              <>
                PTZ <span className="text-muted-foreground">- 360° ring</span>
              </>
            }
            checked={tile.fov_ptz}
            onChange={(v) => onChange({ fov_ptz: v })}
            className="items-center text-[13px]"
          />
          {/* Sliders, not number boxes: continuous quantities tuned against
              the cone drawn on the plan. */}
          <div className="grid gap-3">
            {!tile.fov_ptz && (
              <FovSlider
                label="Direction"
                value={fov.direction}
                min={0}
                max={359}
                unit="°"
                gesture={gesture}
                onChange={(v) => onChange({ fov_direction: v })}
              />
            )}
            {!tile.fov_ptz && (
              <FovSlider
                label="Angle"
                value={fov.deg}
                min={10}
                max={360}
                step={5}
                unit="°"
                gesture={gesture}
                // With the direction it is drawn at, so that it stays.
                onChange={(v) =>
                  onChange({ fov_deg: v, fov_direction: fov.direction })
                }
              />
            )}
            {reach}
          </div>
          <Field label="Emits from" hint="Click a dot">
            <FovAnchorDice
              value={tile.fov_anchor}
              onChange={(a) => onChange({ fov_anchor: a })}
            />
          </Field>
        </>
      )}
    </div>
  )
}

/** A labelled FOV slider with a live value readout.
 *
 * The value sits beside the label rather than in a box: you're dragging against
 * the cone drawn on the plan, so the number is feedback, not an input. */
/** fov_distance is a PositiveSmallIntegerField. */
const FOV_DISTANCE_LIMIT = 32767

function FovSlider({
  label,
  value,
  min,
  max,
  step = 1,
  unit,
  onChange,
  limit,
  gesture,
}: {
  gesture?: EditGesture
  label: string
  value: number
  min: number
  max: number
  step?: number
  unit: string
  onChange: (value: number) => void
  /** When set, a number box beside the value takes anything up to this;
   *  the slider stretches to whatever was typed. */
  limit?: number
}) {
  return (
    <div>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] text-muted-foreground">{label}</span>
        {limit != null ? (
          <span className="flex items-center gap-1 text-[12px]">
            <Input
              type="number"
              inputMode="numeric"
              className="num h-6 w-16 px-1.5 text-right text-[12px]"
              value={value}
              min={min}
              max={limit}
              step={step}
              aria-label={label}
              onChange={(e) => {
                const v = Math.round(Number(e.target.value) / step) * step
                if (e.target.value !== "" && Number.isFinite(v) && v >= min)
                  onChange(Math.min(v, limit))
              }}
            />
            <span className="text-muted-foreground">{unit.trim()}</span>
          </span>
        ) : (
          <span className="num text-[12px] font-medium">
            {value}
            {unit}
          </span>
        )}
      </div>
      <Slider
        className="mt-1.5"
        value={[value]}
        min={min}
        max={Math.max(max, value)}
        step={step}
        onPointerDown={gesture?.start}
        onPointerUp={gesture?.end}
        onLostPointerCapture={gesture?.end}
        onValueChange={([v]) => onChange(v)}
        aria-label={label}
      />
    </div>
  )
}

/** Dice-5 anchor picker: five dots (corners + center) - click where the
 * FOV cone should emit from on the tile. */
function FovAnchorDice({
  value,
  onChange,
}: {
  value: FovAnchor
  onChange: (a: FovAnchor) => void
}) {
  const dots: { a: FovAnchor; cx: number; cy: number; label: string }[] = [
    { a: "tl", cx: 12, cy: 12, label: "Top left" },
    { a: "tr", cx: 44, cy: 12, label: "Top right" },
    { a: "", cx: 28, cy: 28, label: "Center" },
    { a: "bl", cx: 12, cy: 44, label: "Bottom left" },
    { a: "br", cx: 44, cy: 44, label: "Bottom right" },
  ]
  return (
    <svg
      width={56}
      height={56}
      className="rounded-md border border-border bg-muted/30"
      role="radiogroup"
      aria-label="Cone anchor"
    >
      {dots.map((d) => (
        <circle
          key={d.a || "center"}
          cx={d.cx}
          cy={d.cy}
          r={value === d.a ? 6 : 4}
          className={cn(
            "cursor-pointer transition-[r,fill]",
            value === d.a
              ? "fill-foreground"
              : "fill-muted-foreground/35 hover:fill-muted-foreground"
          )}
          role="radio"
          aria-checked={value === d.a}
          aria-label={d.label}
          onClick={() => onChange(d.a)}
        >
          <title>{d.label}</title>
        </circle>
      ))}
    </svg>
  )
}
