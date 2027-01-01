import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react"
import type { ReactNode } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import * as THREE from "three"

import type { ModelView } from "@/lib/api"

import { reducedMotion } from "./door-state"
import { rigOf } from "./part-rig"
import type { PartRig } from "./part-rig"
import {
  CLOSED,
  motionSeconds,
  openPose,
  planMotion,
  poseAt,
} from "./view-motion"
import type { Phase, Pose } from "./view-motion"

/**
 * The moving parts of the one model a viewer shows: which view is open,
 * the movement to it, and who follows it. Kept outside React - a movement
 * re-renders nothing until it has settled. Only a viewer of a model with
 * views mounts it (MotionScope); rooms, racks and stacks have none, so
 * their models stay closed and what is in a part takes no clicks there.
 */
export class PartMotion {
  private rig: PartRig | null = null
  private pose: Pose = CLOSED
  private phases: Phase[] = []
  private at = 0
  private started = false
  private view: ModelView | null = null
  private version = 0
  private readonly followers = new Set<() => void>()
  private readonly listeners = new Set<() => void>()
  /** Asks for a frame (the canvas draws on demand). */
  wake: () => void = () => {}

  /** The assembled model to move, just drawn: it takes the pose of now. */
  attach(root: THREE.Object3D): () => void {
    const rig = rigOf(root)
    this.rig = rig
    rig.apply(this.pose)
    this.changed()
    return () => {
      rig.apply(CLOSED)
      if (this.rig !== rig) return
      this.rig = null
      this.changed()
    }
  }

  /** The model itself was turned: what follows its parts looks again. */
  refresh() {
    this.followers.forEach((fn) => fn())
  }

  /** Go to `view` (null: closed) from wherever the parts are. `jump`: at
   * once, for the first draw and for less motion. */
  open(view: ModelView | null, jump: boolean) {
    if (view === this.view) return
    this.view = view
    this.phases = jump ? [] : planMotion(this.pose, view, this.seconds)
    this.at = 0
    this.started = false
    if (motionSeconds(this.phases) === 0) this.settle()
    else {
      this.changed()
      this.wake()
    }
  }

  private readonly seconds = (clip: string) => this.rig?.clipSeconds(clip) ?? 0

  get moving(): boolean {
    return this.phases.length > 0
  }

  /** The view that stands open and still; null while closed or moving. */
  get openView(): ModelView | null {
    return this.moving ? null : this.view
  }

  /** One frame of the movement, `dt` seconds after the last. The first one
   * starts the clock: the canvas may have stood still for minutes. */
  step(dt: number) {
    if (!this.moving) return
    if (this.started) this.at += Math.min(dt, 0.1)
    this.started = true
    const pose = poseAt(this.phases, this.at)
    if (pose) this.show(pose)
    else this.settle()
    this.wake()
  }

  private settle() {
    this.phases = []
    this.show(openPose(this.view))
    this.changed()
    this.wake()
  }

  private show(pose: Pose) {
    this.pose = pose
    this.rig?.apply(pose)
    this.followers.forEach((fn) => fn())
  }

  private changed() {
    this.version += 1
    this.listeners.forEach((fn) => fn())
  }

  /** Whether what sits in `part` can be reached: it stands open and still. */
  isReachable(part: string): boolean {
    const { rig } = this
    return !this.moving && !!rig && rig.isOpen(part) && rig.isShown(part)
  }

  /** Where `part` is now, in the model's own frame (PartRig.now). */
  now(part: string): THREE.Matrix4 | null {
    return this.rig?.now(part) ?? null
  }

  isShown(part: string): boolean {
    return this.rig?.isShown(part) ?? true
  }

  /** `fn` after every movement of the parts. */
  follow = (fn: () => void) => {
    this.followers.add(fn)
    return () => {
      this.followers.delete(fn)
    }
  }

  /** For React: a movement began or ended, or the model changed. */
  subscribe = (fn: () => void) => {
    this.listeners.add(fn)
    return () => {
      this.listeners.delete(fn)
    }
  }
  getVersion = () => this.version
}

const MotionContext = createContext<PartMotion | null>(null)
const noSubscribe = () => () => {}
const noVersion = () => 0

/** The parts' movement for a viewer's one model, and the view it shows. */
export function MotionScope({
  view,
  children,
}: {
  view: ModelView | null
  children: ReactNode
}) {
  const [motion] = useState(() => new PartMotion())
  const invalidate = useThree((s) => s.invalidate)
  const first = useRef(true)
  useLayoutEffect(() => {
    motion.wake = () => invalidate()
    motion.open(view, first.current || reducedMotion())
    first.current = false
  }, [motion, view, invalidate])
  useFrame((_, dt) => motion.step(dt))
  return (
    <MotionContext.Provider value={motion}>{children}</MotionContext.Provider>
  )
}

/** The motion, for who only needs the object. */
export const usePartMotion = () => useContext(MotionContext)

/** The motion and a number that changes when it starts, ends or gets
 * another model; null and 0 outside a scope. */
export function useMotionState(): [PartMotion | null, number] {
  const motion = useContext(MotionContext)
  const version = useSyncExternalStore(
    motion?.subscribe ?? noSubscribe,
    motion?.getVersion ?? noVersion,
    noVersion
  )
  return [motion, version]
}

/** Children in the closed model's own frame, carried along by `part`. With
 * no part, or where nothing moves, they stand as they are. */
export function PartFrame({
  part,
  children,
}: {
  part: string | null
  children: ReactNode
}) {
  const motion = usePartMotion()
  const ref = useRef<THREE.Group>(null)
  useEffect(() => {
    if (!motion || !part) return
    const put = () => {
      const g = ref.current
      if (!g) return
      const m = motion.now(part)
      if (m) g.matrix.copy(m)
      else g.matrix.identity()
      g.matrixWorldNeedsUpdate = true
      g.visible = motion.isShown(part)
    }
    put()
    const off = motion.follow(put)
    const offModel = motion.subscribe(put)
    motion.wake()
    return () => {
      off()
      offModel()
    }
  }, [motion, part])
  if (!motion || !part) return <>{children}</>
  return (
    <group ref={ref} matrixAutoUpdate={false}>
      {children}
    </group>
  )
}

/** A thing on the model's surface, in the frame a caller works in. */
interface OnModel {
  at: [number, number, number]
  normal: [number, number, number]
  part?: string
}

const _v = new THREE.Vector3()

type Dir = (v: [number, number, number]) => [number, number, number]

/**
 * `things` (ports) where the open view has them: one in a part that stands
 * open moves with it, one in a part that is closed, moving or hidden is left
 * out. `frame` stands the model in the caller's frame (the fit). `turn` does
 * the caller's own directions.
 */
export function onParts<T extends OnModel>(
  things: readonly T[],
  frame: THREE.Matrix4 | null,
  motion: Pick<PartMotion, "isReachable" | "now"> | null,
  turn: (thing: T, dir: Dir) => T
): T[] {
  const back = frame?.clone().invert()
  return things.flatMap((t) => {
    if (!t.part) return [t]
    const now = motion?.isReachable(t.part) ? motion.now(t.part) : null
    if (!now || !frame || !back) return []
    const m = frame.clone().multiply(now).multiply(back)
    const dir: Dir = (v) =>
      _v
        .set(...v)
        .transformDirection(m)
        .toArray()
    return [
      {
        ...turn(t, dir),
        at: _v
          .set(...t.at)
          .applyMatrix4(m)
          .toArray(),
        normal: dir(t.normal),
      },
    ]
  })
}

/** `onParts` for the viewer's motion; `turn` is a module's function. A list
 * with nothing in a part comes back as it is. */
export function useOnParts<T extends OnModel>(
  things: T[],
  frame: THREE.Matrix4 | null,
  turn: (thing: T, dir: Dir) => T
): T[] {
  const [motion, version] = useMotionState()
  return useMemo(
    () =>
      things.some((t) => t.part)
        ? onParts(things, frame, motion, turn)
        : things,
    // `version` stands for where the parts are.
    [things, frame, motion, version, turn]
  )
}
