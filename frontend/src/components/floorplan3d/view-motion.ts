import type { ModelView } from "@/lib/api"

/**
 * How a view with moving parts opens and closes, as numbers
 * (docs/architecture/model-packs.md → Views): which part stands how far
 * along its axis at any moment. No three.js and no React, so it tests on
 * its own; part-rig puts a pose on the drawn model.
 */

export interface PartPose {
  /** Degrees about the part's axis. */
  turn: number
  /** Millimetres along it. */
  slide: number
  hidden: boolean
  /** The step it opened in: it closes in the reverse order. */
  step: number
}

export interface Pose {
  /** The parts that are not closed, by name. */
  parts: Readonly<Record<string, PartPose>>
  /** An animation from Blender and how far it is, 0 to 1. */
  clip: { name: string; at: number } | null
}

export const CLOSED: Pose = { parts: {}, clip: null }

/** One step's length (s). */
export const STEP_SECONDS = 0.4

/** One movement: from one pose to the next. */
export interface Phase {
  from: Pose
  to: Pose
  seconds: number
  /** An animation keeps its own timing; a move eases in and out. */
  linear: boolean
}

/** The pose a view ends in; no view: closed. */
export function openPose(view: ModelView | null | undefined): Pose {
  if (!view) return CLOSED
  if (view.play) return { parts: {}, clip: { name: view.play, at: 1 } }
  return {
    parts: Object.fromEntries(
      (view.move ?? []).map((m) => [
        m.part,
        {
          turn: m.turn ?? 0,
          slide: m.slide ?? 0,
          hidden: !!m.hide,
          step: m.step ?? 1,
        },
      ])
    ),
    clip: null,
  }
}

const samePart = (a: PartPose | undefined, b: PartPose | undefined) =>
  (a?.turn ?? 0) === (b?.turn ?? 0) &&
  (a?.slide ?? 0) === (b?.slide ?? 0) &&
  !!a?.hidden === !!b?.hidden

/**
 * The movements from `from` (anywhere, also halfway) to `view`, one after
 * another: an animation that is not the view's plays back first, then the
 * parts the view leaves alone close, last opened first, then the view's
 * own open step by step, then its animation plays.
 */
export function planMotion(
  from: Pose,
  view: ModelView | null | undefined,
  clipSeconds: (name: string) => number
): Phase[] {
  const goal = openPose(view)
  const out: Phase[] = []
  let at = from
  const go = (to: Pose, seconds = STEP_SECONDS, linear = false) => {
    if (seconds > 0) out.push({ from: at, to, seconds, linear })
    at = to
  }
  if (at.clip && at.clip.name !== goal.clip?.name) {
    const { name, at: t } = at.clip
    go({ ...at, clip: { name, at: 0 } }, clipSeconds(name) * t, true)
    at = { ...at, clip: null }
  }
  const steps = (parts: Pose["parts"], names: string[]) =>
    [...new Set(names.map((n) => parts[n].step))].sort((a, b) => a - b)

  const closing = Object.keys(at.parts).filter((n) => !(n in goal.parts))
  const start = at.parts
  for (const step of steps(start, closing).reverse())
    go({
      ...at,
      parts: Object.fromEntries(
        Object.entries(at.parts).filter(
          ([n]) => !(closing.includes(n) && start[n].step === step)
        )
      ),
    })
  const opening = Object.keys(goal.parts).filter(
    (n) => !samePart(at.parts[n], goal.parts[n])
  )
  for (const step of steps(goal.parts, opening))
    go({
      ...at,
      parts: {
        ...at.parts,
        ...Object.fromEntries(
          opening
            .filter((n) => goal.parts[n].step === step)
            .map((n) => [n, goal.parts[n]])
        ),
      },
    })
  if (goal.clip) {
    const { name } = goal.clip
    const t = at.clip?.at ?? 0
    go(goal, clipSeconds(name) * (1 - t), true)
  }
  return out
}

export function motionSeconds(phases: readonly Phase[]): number {
  return phases.reduce((n, p) => n + p.seconds, 0)
}

const ease = (t: number) => (t < 0.5 ? 2 * t * t : 1 - 2 * (1 - t) * (1 - t))

/** The pose `t` seconds into `phases`; null once they are over. A part that
 * goes hidden shows until it has arrived, and shows again before it moves. */
export function poseAt(phases: readonly Phase[], t: number): Pose | null {
  let left = t
  for (const p of phases) {
    if (left >= p.seconds) {
      left -= p.seconds
      continue
    }
    const k = Math.max(0, left / p.seconds)
    return between(p.from, p.to, p.linear ? k : ease(k))
  }
  return null
}

function between(a: Pose, b: Pose, k: number): Pose {
  const parts: Record<string, PartPose> = {}
  for (const n of new Set([...Object.keys(a.parts), ...Object.keys(b.parts)])) {
    const x = a.parts[n] as PartPose | undefined
    const y = b.parts[n] as PartPose | undefined
    const mix = (p = 0, q = 0) => p + (q - p) * k
    parts[n] = {
      turn: mix(x?.turn, y?.turn),
      slide: mix(x?.slide, y?.slide),
      hidden: !!x?.hidden && !!y?.hidden,
      step: (y ?? x)!.step,
    }
  }
  const name = (a.clip ?? b.clip)?.name
  return {
    parts,
    clip: name
      ? { name, at: (a.clip?.at ?? 0) * (1 - k) + (b.clip?.at ?? 0) * k }
      : null,
  }
}
