import { useQuery } from "@tanstack/react-query"
import { useEffect, useMemo, useRef, useState } from "react"

import type { CableFace, Section } from "@/components/cable-lay/places"
import { SectionView } from "@/components/cable-lay/section-view"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { api } from "@/lib/api"

import { draftOf, heldOf, lanesAt, layoutOf, sizeOf } from "./lane-edit"
import type { RunCable, TrayRun } from "./lane-edit"
import type { LaidLane, Lane } from "./tray-lanes"

/** The lanes as the section view draws them. */
export const sectionsOf = (
  laid: readonly LaidLane[],
  lanes: readonly Lane[]
): Section[] =>
  laid.map((l, i) => ({
    ...l,
    id: l.lane,
    name: lanes[i].name,
    bundled: lanes[i].lay === "round",
    divider: !!lanes[i].divider,
  }))

export const facesOf = (cables: readonly RunCable[]): Map<string, CableFace> =>
  new Map(
    cables.map((c) => [
      c.id,
      {
        id: c.id,
        label: c.label,
        color: c.color || "var(--muted-foreground)",
        hidden: c.hidden,
      },
    ])
  )

const nobody: ReadonlySet<string> = new Set()

/** Wide enough to press one cable (px per mm), and the room beside it. */
const PRESS_PX = 2
const BESIDE_PX = 48

/** The tray of a run that is in view, from its end, to look at. */
export function TrayEnd({
  run,
  label,
  caption,
  chosen = null,
  onPress,
  onPoint,
}: {
  run: TrayRun
  label: string
  /** The cable that is chosen elsewhere: marked, and scrolled to. */
  chosen?: string | null
  /** A cable is pressed. A wide tray then scrolls, so that one cable is
   * large enough to press. */
  onPress?: (cable: string) => void
  /** The cable under the pointer. */
  onPoint?: (cable: string | null) => void
  caption?: (section: Section) => string
}) {
  const [hot, setHot] = useState<string | null>(null)
  const [current, setCurrent] = useState<string | null>(null)
  const { sections, faces, width, side } = useMemo(() => {
    const draft = draftOf(run)
    const cables = new Map(run.cables.map((c) => [c.id, c]))
    const laid = layoutOf(draft, heldOf(run, draft), cables, run.tray)
    const [w, h] = sizeOf(draft.trays[run.tray])
    return {
      sections: sectionsOf(laid, lanesAt(draft, run.tray)),
      faces: facesOf(run.cables),
      width: w,
      side: h,
    }
  }, [run])
  const shown = hot ?? chosen
  const cable = shown ? run.cables.find((c) => c.id === shown) : undefined
  const scroll = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = scroll.current
    const on = chosen && el?.querySelector(`[data-cable="${chosen}"]`)
    if (!el || !on) return
    const box = el.getBoundingClientRect()
    const r = on.getBoundingClientRect()
    if (r.left < box.left + BESIDE_PX || r.right > box.right - BESIDE_PX)
      el.scrollLeft += (r.left + r.right - box.left - box.right) / 2
  }, [chosen, sections])
  const picked = useMemo(() => (chosen ? new Set([chosen]) : nobody), [chosen])
  return (
    <div>
      <div ref={scroll} className="overflow-x-auto">
        <div
          style={
            onPress ? { minWidth: width * PRESS_PX + BESIDE_PX } : undefined
          }
        >
          <SectionView
            label={label}
            caption={caption}
            width={width}
            height={side}
            sections={sections}
            faces={faces}
            current={current}
            picked={picked}
            hot={hot}
            readOnly
            onPress={onPress}
            onCurrent={setCurrent}
            onPick={() => undefined}
            onHot={(id) => {
              setHot(id)
              onPoint?.(faces.get(id ?? "")?.hidden ? null : id)
            }}
            onDropCables={() => undefined}
          />
        </div>
      </div>
      <p className="mt-1.5 truncate text-center text-xs text-muted-foreground">
        {cable
          ? cable.hidden
            ? "Cable you may not view"
            : [cable.label, [cable.from, cable.to].filter(Boolean).join(" to ")]
                .filter(Boolean)
                .join(", ")
          : `${width} mm wide, ${side} mm high`}
      </p>
    </div>
  )
}

/** A tray cut through, by its id. */
export function TrayCut({
  tray,
  name,
  ...rest
}: {
  tray: string
  name: string
  chosen?: string | null
  onPress: (cable: string) => void
  onPoint?: (cable: string | null) => void
}) {
  const run = useQuery({
    queryKey: ["tray-run-view", tray],
    queryFn: () => api<TrayRun>(`/api/floor-plan-trays/${tray}/run/`),
  })
  if (run.data)
    return <TrayEnd run={run.data} label={`${name} from its end`} {...rest} />
  return run.isError ? (
    <QueryError error={run.error} />
  ) : (
    <Loading className="min-h-40" />
  )
}
