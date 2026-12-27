import { describe, expect, it } from "vitest"

import { LID, MID_BAY } from "./moving-model.fixture"
import {
  CLOSED,
  STEP_SECONDS,
  motionSeconds,
  openPose,
  planMotion,
  poseAt,
} from "./view-motion"
import type { Pose } from "./view-motion"

const second = () => 1
const PLAY = { id: "play", name: "Play", play: "Open" }
const end = (from: Pose, view: Parameters<typeof planMotion>[1]) => {
  const phases = planMotion(from, view, second)
  return phases.at(-1)?.to ?? from
}

describe("planMotion", () => {
  it("opens step by step", () => {
    const phases = planMotion(CLOSED, MID_BAY, second)
    expect(phases).toHaveLength(2)
    expect(Object.keys(phases[0].to.parts)).toEqual(["Lid"])
    expect(phases[1].to).toEqual(openPose(MID_BAY))
    expect(motionSeconds(phases)).toBeCloseTo(2 * STEP_SECONDS)
  })

  it("closes in the reverse order, back to the closed pose", () => {
    const phases = planMotion(openPose(MID_BAY), null, second)
    expect(Object.keys(phases[0].to.parts)).toEqual(["Lid"])
    expect(phases.at(-1)!.to).toEqual(CLOSED)
  })

  it("leaves a part where it is when the next view has it there too", () => {
    const phases = planMotion(openPose(MID_BAY), LID, second)
    expect(phases).toHaveLength(2)
    // The cage closes, then the lid only shows again.
    expect(phases[0].to.parts.Lid.slide).toBe(250)
    expect(end(openPose(MID_BAY), LID)).toEqual(openPose(LID))
  })

  it("turns round halfway", () => {
    const half = poseAt(planMotion(CLOSED, LID, second), STEP_SECONDS / 2)!
    expect(half.parts.Lid.slide).toBeCloseTo(125)
    expect(end(half, null)).toEqual(CLOSED)
  })

  it("has nothing to do when nothing changes", () => {
    expect(planMotion(CLOSED, null, second)).toEqual([])
    expect(planMotion(openPose(LID), LID, second)).toEqual([])
  })

  it("plays an animation, and back before anything else moves", () => {
    const open = planMotion(CLOSED, PLAY, () => 1.5)
    expect(motionSeconds(open)).toBe(1.5)
    const half = poseAt(open, 0.75)!
    expect(half.clip).toEqual({ name: "Open", at: 0.5 })
    const back = planMotion(half, LID, () => 1.5)
    expect(back[0].seconds).toBeCloseTo(0.75)
    expect(back[0].to.clip).toEqual({ name: "Open", at: 0 })
    expect(back[1].from.clip).toBeNull()
    expect(end(half, null).parts).toEqual({})
  })
})

describe("poseAt", () => {
  it("hides a part once it has arrived, and shows it before it moves", () => {
    const open = planMotion(CLOSED, MID_BAY, second)
    expect(poseAt(open, STEP_SECONDS * 0.9)!.parts.Lid.hidden).toBe(false)
    expect(poseAt(open, STEP_SECONDS * 1.1)!.parts.Lid.hidden).toBe(true)
    const shut = planMotion(openPose(MID_BAY), null, second)
    expect(poseAt(shut, STEP_SECONDS * 1.1)!.parts.Lid.hidden).toBe(false)
  })

  it("is over at the end", () => {
    expect(poseAt(planMotion(CLOSED, LID, second), STEP_SECONDS)).toBeNull()
  })
})
