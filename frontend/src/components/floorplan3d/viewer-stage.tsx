import { useEffect, useMemo, useRef } from "react"
import type { ReactNode } from "react"
import { useThree } from "@react-three/fiber"
import {
  ContactShadows,
  OrthographicCamera,
  PerspectiveCamera,
} from "@react-three/drei"
import * as THREE from "three"

import { faceCamera, faceZoom } from "@/lib/face-camera"
import type { V3 } from "@/lib/model-ports"

import { reducedMotion } from "./door-state"
import { StudioLights } from "./model-preview"
import { STUDIO_LIGHTS } from "./studio"
import { shotCamera } from "./view-camera"
import type { ViewShot } from "./view-camera"
import { AO_INTENSITY, ViewerAo, aoRadiusFor, viewerLook } from "./viewer-look"

/**
 * The model viewer's stage (model-viewer): the studio's key and fill with
 * a shadow camera fitted to what it shows, the screen-space AO on a
 * capable GPU, the three-quarter view's contact shadow and the camera for
 * the preset - for one model, or a stack of them (stack-viewer), standing
 * on the origin in a box of upright size `size`, front on −Z.
 */

export type ViewPreset = "front" | "rear" | "top" | "iso"

/** The camera the stage shows; `n` replays the same one. `shot`: a view with
 * moving parts, seen by the perspective camera. */
export interface StageView {
  preset: ViewPreset
  n: number
  shot?: ViewShot | null
  /** It hangs: no floor under it for a shadow. */
  hangs?: boolean
  /** Looked at from below. */
  below?: boolean
  /** What a face view keeps in sight, when it is more than the model at
   * rest: a camera that is turned. */
  fill?: THREE.Box3 | null
}

/** The size, about the middle of a model of `size`, that has all of `box`. */
export function sizeAround(size: V3, box: THREE.Box3): V3 {
  const mid = [0, size[1] / 2, 0]
  const lo = box.min.toArray()
  const hi = box.max.toArray()
  return size.map((s, i) =>
    Math.max(s, 2 * (hi[i] - mid[i]), 2 * (mid[i] - lo[i]))
  ) as V3
}

const FOV = 35

/** The orthographic presets: a face, straight on. */
export const isFaceView = (p: ViewPreset): p is "front" | "rear" | "top" =>
  p !== "iso"

/** Where the perspective camera stands for the three-quarter view, around a
 * model of upright size `size` standing on the origin, front on −Z. */
export function presetCamera(
  size: V3,
  below = false
): { position: V3; target: V3 } {
  const cy = size[1] / 2
  const radius = Math.max(Math.hypot(size[0], size[1], size[2]) / 2, 1e-3)
  const d = radius * 2.6
  return {
    position: [d * 0.45, cy + d * (below ? -0.45 : 0.35), -d * 0.85],
    target: [0, cy, 0],
  }
}

/** The three-quarter view's contact shadow for a model of upright size
 * `size` standing on the origin: a square reaching past the footprint,
 * catching what stands within `far` of the floor, a hair below it. `blur`
 * is drei's, in 1/256ths of the square: the soft edge stays about 4% of
 * the footprint at any model size. */
export function contactShadowFor(size: V3): {
  scale: number
  far: number
  y: number
  blur: number
} {
  const foot = Math.max(size[0], size[2], 1e-3)
  const scale = foot * 1.6
  return {
    scale,
    far: Math.max(size[1], 0.05) * 0.8,
    y: -foot * 1e-3,
    blur: ((foot * 0.04) / scale) * 256,
  }
}

type OrbitLike = {
  target: THREE.Vector3
  update: () => void
  flyTo?: (position: THREE.Vector3, target: THREE.Vector3) => void
}

/** `size` held by value: a new array with the same numbers (a payload refresh
 * rebuilding the stack's box every few seconds) keeps the previous one, so
 * the camera only re-frames when the model really changes size - never
 * snapping back while someone is turning it. */
export function useStableSize(size: V3): V3 {
  const key = size.map((v) => v.toFixed(6)).join(",")
  // `key` stands for `size`'s values.
  return useMemo(() => size, [key])
}

/** The camera for the preset - orthographic for a face, perspective for
 * 3D - framed on the model. Re-frames on a new preset, a replay, or a
 * resize (fullscreen). */
function Rig({ size, view }: { size: V3; view: StageView }) {
  const camera = useThree((s) => s.camera)
  const controls = useThree((s) => s.controls) as unknown as OrbitLike | null
  const invalidate = useThree((s) => s.invalidate)
  const width = useThree((s) => s.size.width)
  const height = useThree((s) => s.size.height)
  // The perspective camera last framed: a re-frame of it (Fit, a resize)
  // flies there; a new camera or a face view is placed at once.
  const framed = useRef<THREE.Camera | null>(null)
  // The face camera last placed: a view flies off from what it showed.
  const face = useRef<THREE.OrthographicCamera | null>(null)
  const { shot } = view
  useEffect(() => {
    let position: V3
    let target: V3
    const radius = Math.max(Math.hypot(...size) / 2, 1e-3)
    let from: { position: V3; target: V3 } | null = null
    if (
      !shot &&
      isFaceView(view.preset) &&
      camera instanceof THREE.OrthographicCamera
    ) {
      const all = view.fill ? sizeAround(size, view.fill) : size
      const fc = faceCamera(all, view.preset, width / Math.max(height, 1))
      // About the middle of the model, not of the box round it.
      const down = (size[1] - all[1]) / 2
      position = [fc.position[0], fc.position[1] + down, fc.position[2]]
      target = [fc.target[0], fc.target[1] + down, fc.target[2]]
      if (view.preset === "top") {
        // A hair toward the front: the orbit keeps +Y up, and this way the
        // model's back is up on screen.
        position = [position[0], position[1], position[2] - radius * 1e-3]
      }
      camera.zoom = faceZoom(fc, width, height)
      camera.near = fc.near
      camera.far = fc.far
      face.current = camera
    } else if (shot) {
      ;({ position, target } = shotCamera(
        shot,
        FOV,
        width / Math.max(height, 1)
      ))
      camera.near = radius / 100
      camera.far = radius * 100
      if (framed.current !== camera && face.current && !reducedMotion())
        from = sameSight(face.current, size, height)
    } else {
      ;({ position, target } = presetCamera(size, view.below))
      camera.near = radius / 100
      camera.far = radius * 100
    }
    const again = framed.current === camera
    framed.current = !shot && isFaceView(view.preset) ? null : camera
    camera.updateProjectionMatrix()
    if (from && controls) {
      camera.position.set(...from.position)
      controls.target.set(...from.target)
      controls.update()
    }
    if ((again || from) && controls?.flyTo) {
      controls.flyTo(
        new THREE.Vector3(...position),
        new THREE.Vector3(...target)
      )
      invalidate()
      return
    }
    camera.position.set(...position)
    if (controls) {
      controls.target.set(...target)
      controls.update()
    } else {
      camera.lookAt(...target)
    }
    invalidate()
  }, [
    camera,
    controls,
    invalidate,
    size,
    view.preset,
    view.n,
    view.below,
    view.fill,
    shot,
    width,
    height,
  ])
  return null
}

/** Where the perspective camera sees about what the face camera `cam` shows:
 * on the same sight line, as far off as its zoom says. */
function sameSight(
  cam: THREE.OrthographicCamera,
  size: V3,
  height: number
): { position: V3; target: V3 } {
  const ahead = cam.getWorldDirection(new THREE.Vector3())
  const mid = new THREE.Vector3(0, size[1] / 2, 0).sub(cam.position)
  const target = cam.position
    .clone()
    .addScaledVector(ahead, Math.max(mid.dot(ahead), 1e-3))
  const half = height / (2 * cam.zoom)
  const position = target
    .clone()
    .addScaledVector(ahead, -half / Math.tan((FOV * Math.PI) / 360))
  return { position: position.toArray(), target: target.toArray() }
}

/** The lights, AO, contact shadow and camera around `children`, fitted to
 * `size`. `baked`: a model brings its own occlusion, so the screen's is
 * lighter. `shadowKey` re-draws the contact shadow (one frame's depth
 * pass per key, not one per frame). */
export function ViewerStage({
  size: givenSize,
  baked,
  view,
  shadowKey,
  reach,
  children,
}: {
  size: V3
  baked: boolean
  view: StageView
  /** The box an open view fills, past the closed model's. */
  reach?: THREE.Box3 | null
  shadowKey: string
  children: ReactNode
}) {
  const size = useStableSize(givenSize)
  const shadow = useMemo(() => contactShadowFor(size), [size])
  // The key's shadow and the AO, fitted to the upright box.
  const keyShadow = useMemo(
    () => ({
      center: [0, size[1] / 2, 0] as V3,
      radius: Math.max(Math.hypot(...size) / 2, 1e-3),
    }),
    [size]
  )
  const clip = useMemo(
    () =>
      new THREE.Box3(
        new THREE.Vector3(-size[0] / 2, 0, -size[2] / 2),
        new THREE.Vector3(size[0] / 2, size[1], size[2] / 2)
      ).union(reach ?? new THREE.Box3()),
    [size, reach]
  )
  // A face view is flat; a view with moving parts never is.
  const flat = !view.shot && isFaceView(view.preset)
  const gl = useThree((s) => s.gl)
  const look = useMemo(() => viewerLook(gl), [gl])
  return (
    <>
      <StudioLights shadow={keyShadow} />
      {look === "full" && (
        <ViewerAo
          radius={aoRadiusFor(size)}
          intensity={baked ? AO_INTENSITY.withBaked : AO_INTENSITY.screen}
          clip={clip}
        />
      )}
      {children}
      {!flat && !view.hangs && (
        <ContactShadows
          key={shadowKey}
          position={[0, shadow.y, 0]}
          scale={shadow.scale}
          far={shadow.far}
          opacity={STUDIO_LIGHTS.shadow.opacity}
          blur={shadow.blur}
          resolution={512}
          frames={1}
        />
      )}
      {flat ? (
        <OrthographicCamera makeDefault />
      ) : (
        <PerspectiveCamera makeDefault fov={FOV} />
      )}
      <Rig size={size} view={view} />
    </>
  )
}
