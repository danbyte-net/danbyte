import * as THREE from "three"

import type { ModelView } from "@/lib/api"

import type { ViewShot } from "./view-camera"
import { CLOSED, openPose } from "./view-motion"
import type { Pose } from "./view-motion"

/**
 * The parts of an assembled model that move (docs/architecture/model-packs.md
 * → Views): its `part:<name>` nodes, each turning about or sliding along its
 * child empty `axis`. A rig puts a pose (view-motion) on them and says where
 * each part is now, so what is drawn beside the model - click boxes, port
 * outlines, plugs - can follow. Lights and seated modules hang on the nodes
 * and move by themselves.
 *
 * Movements are in the closed model's frame: a part in a part takes the
 * outer one's movement too. Closed, every node has the transform it was
 * loaded with, to the bit.
 *
 * A view may play an animation made in Blender instead. Then three's mixer
 * moves the nodes, and everything else is the same: where a part is now is
 * read from the node, whoever moved it.
 */

const PART = "part:"
/** Blender names a copy `axis.001`. */
const AXIS = /^axis(\.\d+)?$/

/** Keep a loaded model's animations with its scene: a copy of the scene has
 * them too (`Object3D.copy`). A track finds its node by three's name, and by
 * uuid when it has none; a uuid is not copied, so such a node gets a name. */
export function keepClips(
  scene: THREE.Object3D,
  clips: readonly THREE.AnimationClip[]
) {
  if (!clips.length) return
  scene.animations = [...clips]
  const named = new Set(
    clips.flatMap((c) => c.tracks.map((t) => trackNode(t.name)))
  )
  scene.traverse((o) => {
    if (!o.name && named.has(o.uuid)) o.name = o.uuid
  })
}

/** The node a track moves: `Lid.position` → `Lid`. */
const trackNode = (track: string) => track.slice(0, track.lastIndexOf("."))

const gltfName = (o: THREE.Object3D): string =>
  typeof o.userData.gltfName === "string" ? o.userData.gltfName : ""

/** Whether `o` is a part that moves. */
export const isPartNode = (o: THREE.Object3D) =>
  gltfName(o).length > PART.length && gltfName(o).startsWith(PART)

/** The part `o` is in (the innermost), or null. */
export function partOf(o: THREE.Object3D | null): string | null {
  for (let p = o; p; p = p.parent)
    if (isPartNode(p)) return gltfName(p).slice(PART.length)
  return null
}

/** The nodes of the chassis itself, without the modules seated in it. */
function chassisNodes(root: THREE.Object3D): THREE.Object3D[] {
  const out: THREE.Object3D[] = []
  const walk = (o: THREE.Object3D) => {
    if (typeof o.userData.danbyteBay === "string") return
    out.push(o)
    o.children.forEach(walk)
  }
  walk(root)
  return out
}

interface RigPart {
  node: THREE.Object3D
  outer: string | null
  /** The node and its parent in the root's frame, closed. */
  rest: THREE.Matrix4
  restInverse: THREE.Matrix4
  parentInverse: THREE.Matrix4
  /** The node's own matrix, closed. */
  own: THREE.Matrix4
  axis: { at: THREE.Vector3; along: THREE.Vector3 } | null
  /** Where it has moved to, in the root's frame. */
  now: THREE.Matrix4
  visible: boolean
  moved: boolean
}

/** An animation of the model: from its first key to its last (s). */
interface RigClip {
  action: THREE.AnimationAction
  start: number
  seconds: number
}

const rigs = new WeakMap<THREE.Object3D, PartRig>()

/** The rig of an assembled root, made on first use, while it is closed. */
export function rigOf(root: THREE.Object3D): PartRig {
  let rig = rigs.get(root)
  if (!rig) rigs.set(root, (rig = new PartRig(root)))
  return rig
}

/** `fn` with the model closed: where things sit is worked out in that pose,
 * whatever the viewer shows now. */
export function atRest<T>(root: THREE.Object3D, fn: () => T): T {
  const rig = rigs.get(root)
  if (!rig || rig.pose === CLOSED) return fn()
  const pose = rig.pose
  rig.apply(CLOSED)
  try {
    return fn()
  } finally {
    rig.apply(pose)
  }
}

/** `fn` changes the closed model itself (a joint is turned): its parts are
 * measured again after, and stand as open as they did. */
export function whileClosed(root: THREE.Object3D, fn: () => void) {
  const rig = rigs.get(root)
  if (!rig) return fn()
  const pose = rig.pose
  rig.apply(CLOSED)
  fn()
  rig.measure()
  rig.apply(pose)
}

const _m = new THREE.Matrix4()
const _t = new THREE.Matrix4()

export class PartRig {
  readonly parts = new Map<string, RigPart>()
  private readonly mixer: THREE.AnimationMixer
  private readonly clips = new Map<string, RigClip | null>()
  private playing: RigClip | null = null
  pose: Pose = CLOSED

  constructor(readonly root: THREE.Object3D) {
    this.mixer = new THREE.AnimationMixer(root)
    this.measure()
  }

  /** Reads where the parts and their axes are, with the model closed. */
  measure() {
    const { root } = this
    this.parts.clear()
    root.updateMatrixWorld(true)
    const inv = new THREE.Matrix4().copy(root.matrixWorld).invert()
    for (const node of chassisNodes(root)) {
      if (!isPartNode(node) || !node.parent) continue
      const name = gltfName(node).slice(PART.length)
      if (this.parts.has(name)) continue
      const rest = new THREE.Matrix4().multiplyMatrices(inv, node.matrixWorld)
      const axis = node.children.find((c) => AXIS.test(gltfName(c)))
      const frame =
        axis && new THREE.Matrix4().multiplyMatrices(inv, axis.matrixWorld)
      this.parts.set(name, {
        node,
        outer: partOf(node.parent),
        rest,
        restInverse: rest.clone().invert(),
        parentInverse: new THREE.Matrix4()
          .multiplyMatrices(inv, node.parent.matrixWorld)
          .invert(),
        own: node.matrix.clone(),
        // An empty's arrow in Blender is the exported node's +Y, as `port:`.
        axis: frame
          ? {
              at: new THREE.Vector3().setFromMatrixPosition(frame),
              along: new THREE.Vector3(0, 1, 0).transformDirection(frame),
            }
          : null,
        now: new THREE.Matrix4(),
        visible: node.visible,
        moved: false,
      })
    }
  }

  /** The animation `name`, its tracks bound to this copy's own nodes: a
   * seated module may have a node of the same name. */
  private clip(name: string): RigClip | null {
    let found = this.clips.get(name)
    if (found !== undefined) return found
    const clip = this.root.animations.find((c) => c.name.trim() === name)
    if (clip) {
      const own = clip.clone()
      const nodes = new Map<string, string>()
      for (const o of chassisNodes(this.root))
        if (o.name && !nodes.has(o.name)) nodes.set(o.name, o.uuid)
      own.tracks = own.tracks.filter((t) => {
        const uuid = nodes.get(trackNode(t.name))
        if (uuid) t.name = uuid + t.name.slice(t.name.lastIndexOf("."))
        return !!uuid
      })
      const times = own.tracks.flatMap((t) => [t.times[0], t.times.at(-1)!])
      if (times.length) {
        const start = Math.min(...times)
        const action = this.mixer.clipAction(own)
        action.setLoop(THREE.LoopOnce, 1)
        found = { action, start, seconds: Math.max(...times) - start }
      }
    }
    this.clips.set(name, found ?? null)
    return found ?? null
  }

  /** How long the animation `name` plays (s); 0 without it. */
  clipSeconds(name: string): number {
    return this.clip(name)?.seconds ?? 0
  }

  /** Put the model at a moment of an animation; null ends it, and every
   * node it moved is back where it was. */
  private play(at: Pose["clip"]) {
    const clip = at ? this.clip(at.name) : null
    if (this.playing && this.playing !== clip) this.playing.action.stop()
    this.playing = clip
    if (!at || !clip) return
    const { action } = clip
    action.play()
    // The motion says the moment; the mixer's own clock stands still.
    action.paused = true
    action.time = clip.start + clip.seconds * at.at
    this.mixer.update(0)
  }

  apply(pose: Pose) {
    this.pose = pose
    this.play(pose.clip)
    for (const [name, p] of this.parts) {
      const at = pose.parts[name] as Pose["parts"][string] | undefined
      p.node.visible = p.visible && !at?.hidden
      if (at && p.axis && (at.turn || at.slide)) {
        // The part's own movement, put under whatever moved its parent.
        movement(p.axis, at.turn, at.slide, _m)
        p.node.matrix.copy(p.parentInverse).multiply(_m).multiply(p.rest)
        p.node.matrixAutoUpdate = false
        p.moved = true
      } else if (p.moved) {
        p.node.matrix.copy(p.own)
        p.node.matrixAutoUpdate = true
        p.moved = false
      }
      p.node.matrixWorldNeedsUpdate = true
    }
    // Where the root stands now: it may have been hung since the last frame.
    this.root.updateWorldMatrix(true, false)
    const inv = _t.copy(this.root.matrixWorld).invert()
    for (const p of this.parts.values()) {
      p.node.updateWorldMatrix(true, false)
      p.now.multiplyMatrices(inv, p.node.matrixWorld).multiply(p.restInverse)
    }
  }

  /** Where `part` has moved to, as a matrix in the root's frame: a point of
   * the closed model times it is that point now. */
  now(part: string): THREE.Matrix4 | null {
    return this.parts.get(part)?.now ?? null
  }

  /** Whether `part` stands anywhere but at its closed place. */
  isOpen(part: string): boolean {
    const m = this.now(part)?.elements
    return !!m && m.some((v, i) => Math.abs(v - (i % 5 === 0 ? 1 : 0)) > 1e-6)
  }

  /** Whether it is drawn: neither it nor a part it is in is hidden. */
  isShown(part: string): boolean {
    for (let p = this.parts.get(part); p; p = this.parts.get(p.outer ?? ""))
      if (!p.node.visible) return false
    return true
  }
}

/** A turn (degrees, right-handed) about and a slide (mm) along an axis. */
export function movement(
  axis: { at: THREE.Vector3; along: THREE.Vector3 },
  turn: number,
  slide: number,
  out = new THREE.Matrix4()
): THREE.Matrix4 {
  const { at, along } = axis
  out.makeRotationAxis(along, THREE.MathUtils.degToRad(turn))
  const back = at.clone().negate().applyMatrix4(out)
  return out.setPosition(back.add(at).addScaledVector(along, slide / 1000))
}

/** The box of what is drawn of `o` in `frame`, its hidden nodes left out. */
function drawnBox(o: THREE.Object3D, frame: THREE.Matrix4): THREE.Box3 {
  const box = new THREE.Box3()
  const walk = (n: THREE.Object3D) => {
    if (!n.visible) return
    if (n instanceof THREE.Mesh) {
      const g = n.geometry as THREE.BufferGeometry
      if (!g.boundingBox) g.computeBoundingBox()
      _m.multiplyMatrices(frame, n.matrixWorld)
      if (g.boundingBox) box.union(g.boundingBox.clone().applyMatrix4(_m))
    }
    n.children.forEach(walk)
  }
  walk(o)
  return box
}

/** What a view shows once it is open, for the camera and the shading: on a
 * copy of its own, so the drawn model is left alone. `frame` stands the
 * model in the viewer (its fit). */
export function viewShot(
  scene: THREE.Object3D,
  frame: THREE.Matrix4,
  view: ModelView,
  /** Done to the copy first: a camera's joints (joints.ts). */
  turn?: (root: THREE.Object3D) => void
): { shot: ViewShot; bounds: THREE.Box3 } {
  const root = scene.clone(true)
  turn?.(root)
  const rig = new PartRig(root)
  rig.apply(openPose(view))
  root.updateMatrixWorld(true)
  const bounds = drawnBox(root, frame)
  const part = view.look_at ? rig.parts.get(view.look_at) : undefined
  const own = part ? drawnBox(part.node, frame) : bounds
  const box = own.isEmpty() ? bounds : own
  let camera: ViewShot["camera"] = view.camera ?? "front-high"
  if (!view.camera) {
    const eye = chassisNodes(root).find(
      (o) => gltfName(o) === `view:${view.id}`
    )
    if (eye) {
      _m.multiplyMatrices(frame, eye.matrixWorld)
      camera = {
        at: new THREE.Vector3().setFromMatrixPosition(_m).toArray(),
        along: new THREE.Vector3(0, 1, 0).transformDirection(_m).toArray(),
      }
    }
  }
  return {
    shot: { min: box.min.toArray(), max: box.max.toArray(), camera },
    bounds,
  }
}
