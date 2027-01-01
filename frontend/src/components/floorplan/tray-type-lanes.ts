import type { TrayType } from "@/lib/api"

import { lanesAt } from "./lane-edit"
import type { LaneDraft, TrayRun } from "./lane-edit"
import type { Lane } from "./tray-lanes"

/** What of a tray type the lane editor changes. */
export type TypeShape = Pick<TrayType, "lanes" | "width_mm" | "side_height_mm">

const TRAY = "type"

/** A tray type as a run of one tray without cables, for the lane editor. */
export function runOfType(t: TypeShape): TrayRun {
  return {
    tray: TRAY,
    lane_set: TRAY,
    lane_sets: [
      { id: TRAY, name: "", lanes: t.lanes, placed: [], tray_count: 1 },
    ],
    trays: [
      {
        id: TRAY,
        name: "",
        points: [
          [0, 0],
          [1, 0],
        ],
        color: "",
        width_mm: t.width_mm,
        side_height_mm: t.side_height_mm,
        reversed: false,
        from: null,
        lane_set: TRAY,
        lanes: [],
        cables: [],
      },
    ],
    hidden_tray_count: 0,
    cables: [],
    version: "",
  }
}

/** The lanes of a tray as a type keeps them: no cables, no named bundles. */
export const typeLanes = (lanes: readonly Lane[]): Lane[] =>
  lanes.map((l) => ({ ...l, optional: false, bundles: [] }))

/** What a type has after an edit of it, or of a tray to be saved as one. */
export function shapeOf(draft: LaneDraft, tray: string): TypeShape {
  const { width_mm, side_height_mm } = draft.trays[tray]
  return {
    lanes: draft.lanes.length ? typeLanes(lanesAt(draft, tray)) : [],
    width_mm,
    side_height_mm,
  }
}
