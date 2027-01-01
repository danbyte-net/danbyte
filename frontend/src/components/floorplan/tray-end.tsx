import { useMemo, useState } from "react"

import type { CableFace, Section } from "@/components/cable-lay/places"
import { SectionView } from "@/components/cable-lay/section-view"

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

/** The tray of a run that is in view, from its end, to look at. */
export function TrayEnd({
  run,
  label,
  caption,
}: {
  run: TrayRun
  label: string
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
  const cable = hot ? run.cables.find((c) => c.id === hot) : undefined
  return (
    <div>
      <SectionView
        label={label}
        caption={caption}
        width={width}
        height={side}
        sections={sections}
        faces={faces}
        current={current}
        picked={nobody}
        hot={hot}
        readOnly
        onCurrent={setCurrent}
        onPick={() => undefined}
        onHot={setHot}
        onDropCables={() => undefined}
      />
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
