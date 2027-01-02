import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import * as THREE from "three"

import {
  readCameraMode,
  readDragMoves,
  setCameraMode,
  subscribeCameraMode,
} from "@/lib/camera-mode"

import {
  isCameraSettling,
  markCameraMoving,
  prefersReducedMotion,
} from "./camera-motion"
import {
  MIN_DISTANCE_M,
  NAV_KEYS,
  PAGE_SCROLL_KEYS,
  advanceFly,
  dollyThroughStep,
  flyDuration,
  frameBox,
  normalizeKey,
  panVector,
  rayPlane,
  sameSpot,
  targetAtDepth,
  viewDirection,
  wheelNotches,
  zoomTowards,
} from "./camera-math"
import type { Fly, Vec3 } from "./camera-math"
import {
  MARKER_FADE_IN,
  aboveFloor,
  adaptiveFar,
  adaptiveNear,
  clampPitch,
  classifyWheel,
  clickPivot,
  easeShare,
  floorLimits,
  inView,
  isClick,
  markerOpacity,
  orbitView,
  orthoZoomAt,
  orthoZoomFactor,
  pastSlop,
  screenPan,
  turnPivot,
  worldPerPixel,
} from "./camera-nav"
import type { WheelGesture } from "./camera-nav"
import { fitOrthoClip, forEachVisibleBox } from "./camera-clip"
import { isEditableTarget, layerOpen } from "./escape"
import { standClear } from "./solids"
import type { Solid } from "./solids"
import type { NavApi, ViewControl, ViewSpot } from "./view-control"

export type { NavApi } from "./view-control"

export interface FlyToRequest {
  target: THREE.Vector3
  position: THREE.Vector3
}

/**
 * The rig as r3f's `controls` (what `useThree((s) => s.controls)` reads):
 * the OrbitControls-shaped part the viewers use - `target`, `update()`
 * after placing the camera, `enabled` to hold the camera still while a
 * port is dragged - and `flyTo` for an eased re-frame.
 */
export interface RigControls {
  target: THREE.Vector3
  enabled: boolean
  update: () => void
  flyTo: (position: THREE.Vector3, target: THREE.Vector3) => void
}

/**
 * Cap on the per-frame dt fed to the pan, ease and fly math: after a tab
 * switch or GC stall the frame delta can be seconds, and one uncapped step
 * would teleport the camera across the room.
 */
const MAX_NAV_DT = 0.1

/** A wheel burst at one cursor spot keeps its anchor (and a trackpad
 * swipe stays a pan) this long (ms). */
const WHEEL_BURST_MS = 300

/** Elevation a framed object is seen from (rad, ~35°). */
const FRAME_ELEVATION = 0.6

/** A dolly-through step is this many stop gaps (0.35 m at the room's 5 cm). */
const THROUGH_STEPS_PER_GAP = 7

/** How often (ms) the nearest surface in view is re-measured - what keeps
 * the near plane in front of it. */
const PROBE_MS = 200

/** Jumps "Back to the last view" remembers. */
const HISTORY = 10

/** How close a point is flown up to: a share of the way, and the most (m). */
const GO_SHARE = 0.35
const GO_MAX_M = 2.5

/** The pivot marker's radius, as a share of the view's height at its depth. */
const MARKER_SHARE = 0.005

const tuple = (v: THREE.Vector3): [number, number, number] => [v.x, v.y, v.z]

const isOrtho = (c: THREE.Camera): c is THREE.OrthographicCamera =>
  (c as THREE.OrthographicCamera).isOrthographicCamera === true

// Scratch objects reused across frames and events (all synchronous).
const _fwd = new THREE.Vector3()
const _ndc = new THREE.Vector2()
const _normal = new THREE.Vector3()
const _v = new THREE.Vector3()
const WORLD_UP = new THREE.Vector3(0, 1, 0)

interface Anchor extends ViewSpot {
  point: [number, number, number]
}

/** Where the camera is easing to: the eye, the orbit target, the zoom. */
interface Pose {
  pos: THREE.Vector3
  target: THREE.Vector3
  zoom: number
}

type Gesture =
  | {
      mode: "orbit"
      id: number
      x: number
      y: number
      pivot: Vec3
      /** The pose the turn began at, and how far it is turned since: each
       * move is worked out from there, so a drag and back ends where it
       * began, whatever it met on the way. */
      from: Pose
      yaw: number
      pitch: number
    }
  | {
      mode: "pan"
      id: number
      x0: number
      y0: number
      pos0: THREE.Vector3
      target0: THREE.Vector3
      perPx: number
      right: Vec3
      up: Vec3
    }
  | {
      mode: "pinch"
      mid: [number, number]
      spread: number
      perPx: number
      grab: THREE.Vector3
    }

/** The sight line and screen axes of a pose (no roll: up stays up). */
function axesOf(pos: THREE.Vector3, target: THREE.Vector3) {
  const fwd = new THREE.Vector3().subVectors(target, pos)
  if (fwd.lengthSq() < 1e-18) fwd.set(0, 0, -1)
  fwd.normalize()
  const right = new THREE.Vector3().crossVectors(fwd, WORLD_UP)
  if (right.lengthSq() < 1e-12) right.set(1, 0, 0)
  right.normalize()
  const up = new THREE.Vector3().crossVectors(right, fwd).normalize()
  return { fwd, right, up }
}

/**
 * The 3D views' one camera: the room, a building's levels, the rack and
 * cabinet views, the device model viewer and stack view, the ports editor
 * and the model preview. No OrbitControls: their dolly scales the distance
 * to a fixed target and their pan ignores what is under the cursor.
 *
 * - **Click** (no drag) belongs to the scene in Select mode: it never moves
 *   the centre or the view. In Look around (lib/camera-mode), or with Alt,
 *   it sets the centre the view turns about and the scene never sees it;
 *   Look around hides the pointer from the scene altogether.
 * - **Left-drag** turns the view about the centre while that is on screen,
 *   else about what is under the pointer (`turnPivot`). The horizon stays
 *   level. On a floor the camera stays above it and then looks up from where
 *   it stands; a lone model may be seen from below. One finger on touch.
 * - **Right- or middle-drag**, Shift / Ctrl + left (or any left-drag for who
 *   had chosen that, `readDragMoves`): slides the view in the screen plane,
 *   no turn; the point pressed stays under the cursor.
 * - **Right-click** opens the menu at the mouse (`view`).
 * - **Wheel / pinch** zooms toward the point under the cursor, each notch a
 *   share of the distance to it, stopping just short of the surface; a
 *   further wheel-in walks camera and target on through (`dollyThrough`),
 *   so zoom never sticks. No distance limits. A trackpad's two-finger
 *   swipe pans, its pinch zooms. An orthographic camera zooms about the
 *   cursor.
 * - **Keys** (`keyboard`): arrows / WASD glide level with the floor, Space
 *   / C rise and descend, Shift sprints; 0 / Home fits the whole plan.
 * - **Fly-to**: push a request into `requestRef` (or call `navRef`, or the
 *   controls' `flyTo`) and the camera eases there in about 0.3 s.
 *
 * Drags and zooms ease toward where the hand put them; under reduced
 * motion everything lands at once. A drag never ends in a click - the
 * object under the release is not selected. The near and far planes follow
 * the camera (see `adaptiveNear`). Everything mutates the camera in place
 * and asks the demand frameloop for frames; nothing here renders React.
 */
export function CameraRig({
  target,
  maxDistance = Infinity,
  requestRef: givenRequestRef,
  navRef,
  bounds,
  whole: wholeGrid,
  minDistance = MIN_DISTANCE_M,
  keyboard = true,
  dollyThrough = true,
  floor = true,
  lowest,
  minNear = 0.05,
  view = null,
  insetRight,
  solids,
}: {
  target: [number, number, number]
  /** How far off the floor plane still counts as under the cursor (m) -
   * the plan's reach. Not a zoom limit: zoom has none. */
  maxDistance?: number
  requestRef?: React.MutableRefObject<FlyToRequest | null>
  /** Filled with the framing calls - see `NavApi`. */
  navRef?: React.MutableRefObject<NavApi | null>
  /** The whole plan, for Fit all (0 / Home) - or a reader, for bounds that
   * move without a render (the building's explode). */
  bounds?: { min: Vec3; max: Vec3 } | (() => { min: Vec3; max: Vec3 } | null)
  /** What a second Fit all shows: the whole grid, where `bounds` is the
   * building on it. The view then opens on `bounds` too, seen from where the
   * camera was placed. */
  whole?: () => { min: Vec3; max: Vec3 } | null
  /** How short of the surface under the cursor a zoom stops (m). */
  minDistance?: number
  /** Arrows / WASD / Space / C move the camera (listeners on `window`). */
  keyboard?: boolean
  /** A wheel-in at the stop walks the camera on through the object. */
  dollyThrough?: boolean
  /** A scene on a floor at y = 0 (the room, racks, cabinets): the camera
   * stays above it. False for a lone model, which may be seen from below. */
  floor?: boolean
  /** The height of the lowest floor drawn (m), read as it moves: in a
   * building the camera may go down to it. Left out: y = 0. */
  lowest?: () => number
  /** The least the near plane may be (m). */
  minNear?: number
  /** The view's state for the menu at the mouse, the keys and the toolbar. */
  view?: ViewControl | null
  /** Pixels at the right of the canvas that a panel covers: what is flown to
   * stands in the middle of the rest. */
  insetRight?: () => number
  /** What a view flown to must not be behind: the room's walls. */
  solids?: readonly Solid[]
}) {
  const invalidate = useThree((s) => s.invalidate)
  const camera = useThree((s) => s.camera) as
    THREE.PerspectiveCamera | THREE.OrthographicCamera
  const gl = useThree((s) => s.gl)
  const scene = useThree((s) => s.scene)
  const set = useThree((s) => s.set)
  const get = useThree((s) => s.get)
  const ownRequestRef = useRef<FlyToRequest | null>(null)
  const requestRef = givenRequestRef ?? ownRequestRef
  const targetRef = useRef(new THREE.Vector3(...target))
  // The opening view's direction (target → eye): what Fit all returns to.
  const homeDir = useRef<Vec3>([0.55, 0.6, 0.45])
  // The view as it was placed: a lone object turns about its middle while
  // the view takes in all of it, and Fit all without bounds goes back here.
  const homeRef = useRef<{ pos: Vec3; target: Vec3 } | null>(null)
  // The views before the last jumps, newest last.
  const jumpsRef = useRef<{ pos: Vec3; target: Vec3 }[]>([])
  const goingBack = useRef(false)
  // The view asked for is of the whole plan: a panel may cover a corner of it.
  const asWhole = useRef(false)
  const fly = useRef<Fly | null>(null)
  const api = useRef<NavApi | null>(null)
  const pressed = useRef<Set<string>>(new Set())
  // The clicked pivot (null: orbit about the target).
  const pivotRef = useRef<THREE.Vector3 | null>(null)
  // What the marker is drawn at: the centre just set, or what a drag turns
  // about.
  const markerAt = useRef<Vec3>([0, 0, 0])
  const spotRef = useRef<{
    pick: (x: number, y: number) => ViewSpot
    setCentre: (point: Vec3) => void
  } | null>(null)
  /** Someone walks in this view, or is just letting the camera go. */
  const walks = useCallback(() => !!view && (view.walking || view.held), [view])
  // Where an eased gesture is taking the camera (null: settled).
  const goalRef = useRef<Pose | null>(null)
  // The pivot marker: when it was set (s), and whether an orbit holds it.
  const markerRef = useRef<{ at: number; held: boolean } | null>(null)
  // The nearest surface in view, as last measured: depth and where from.
  const probeRef = useRef<{
    depth: number
    from: THREE.Vector3
    at: number
  } | null>(null)
  // The far plane the scene asked for, and the one the rig last set.
  const farRef = useRef<{ base: number; set: number } | null>(null)
  // Live props for the listeners, which are bound once.
  const opts = useRef({
    maxDistance,
    minDistance,
    dollyThrough,
    bounds,
    whole: wholeGrid,
    floor,
    lowest,
    minNear,
    insetRight,
    solids,
  })
  opts.current = {
    maxDistance,
    minDistance,
    dollyThrough,
    bounds,
    whole: wholeGrid,
    floor,
    lowest,
    minNear,
    insetRight,
    solids,
  }
  /** How low the camera and what it looks at may be. */
  const limits = useCallback(
    () =>
      opts.current.floor
        ? floorLimits(opts.current.lowest?.())
        : { cam: -Infinity, target: -Infinity },
    []
  )

  const marker = useMemo(() => {
    const m = new THREE.Mesh(
      new THREE.SphereGeometry(1, 16, 12),
      new THREE.MeshBasicMaterial({
        color: "#0ea5e9",
        transparent: true,
        opacity: 0,
        depthTest: false,
        depthWrite: false,
        toneMapped: false,
      })
    )
    m.visible = false
    m.renderOrder = 10_000
    m.frustumCulled = false
    // Never under the cursor: not for picking, not for the scene's events.
    m.raycast = () => {}
    m.userData.cameraPivotMarker = true
    return m
  }, [])
  useEffect(
    () => () => {
      marker.geometry.dispose()
      ;(marker.material as THREE.Material).dispose()
    },
    [marker]
  )

  const fovY = useCallback(
    () => (isOrtho(camera) ? Math.PI / 4 : (camera.fov * Math.PI) / 180),
    [camera]
  )
  const aspect = useCallback(
    () =>
      isOrtho(camera)
        ? (camera.right - camera.left) /
          Math.max(camera.top - camera.bottom, 1e-9)
        : camera.aspect,
    [camera]
  )
  const boundsNow = useCallback(() => {
    const raw = opts.current.bounds
    return (typeof raw === "function" ? raw() : raw) ?? null
  }, [])
  /** The view that takes in all of a box, from the opening direction. */
  const framed = useCallback(
    (b: { min: Vec3; max: Vec3 }) =>
      frameBox(b.min, b.max, homeDir.current, fovY(), aspect(), {
        margin: 1.05,
      }),
    [fovY, aspect]
  )

  const [tx, ty, tz] = target
  useLayoutEffect(() => {
    targetRef.current.set(tx, ty, tz)
    const d = camera.position.clone().sub(targetRef.current)
    if (d.lengthSq() > 0) homeDir.current = tuple(d.normalize())
    const open = opts.current.whole && boundsNow()
    if (open) {
      const to = framed(open)
      camera.position.set(...to.position)
      targetRef.current.set(...to.target)
    }
    homeRef.current = {
      pos: tuple(camera.position),
      target: tuple(targetRef.current),
    }
    camera.lookAt(targetRef.current)
    camera.updateMatrixWorld()
    goalRef.current = null
    pivotRef.current = null
    invalidate()
  }, [tx, ty, tz, camera, invalidate, boundsNow, framed])

  // The rig as r3f's controls, for the viewers (see `RigControls`).
  const cameraRef = useRef(camera)
  cameraRef.current = camera
  const controls = useMemo(
    (): RigControls => ({
      target: targetRef.current,
      enabled: true,
      update() {
        const cam = cameraRef.current
        cam.lookAt(targetRef.current)
        cam.updateMatrixWorld()
        homeRef.current = {
          pos: tuple(cam.position),
          target: tuple(targetRef.current),
        }
        goalRef.current = null
        pivotRef.current = null
        fly.current = null
        // A fly-to asked for and not begun would take the camera away again.
        requestRef.current = null
        farRef.current = null
        probeRef.current = null
        invalidate()
      },
      flyTo(position, to) {
        goalRef.current = null
        pivotRef.current = null
        requestRef.current = { position: position.clone(), target: to.clone() }
        invalidate()
      },
    }),
    [invalidate, requestRef]
  )
  useEffect(() => {
    set({ controls: controls as unknown as THREE.EventDispatcher })
    return () => {
      if ((get().controls as unknown) === controls) set({ controls: null })
    }
  }, [set, get, controls])

  useEffect(() => {
    const el = gl.domElement
    const raycaster = new THREE.Raycaster()
    const pointers = new Map<number, { x: number; y: number }>()
    let gesture: Gesture | null = null
    // Set when a press travelled: the click (and context menu) that ends
    // it is swallowed before the scene's own handlers see it.
    let dragged = false
    let downAt: {
      id: number
      x: number
      y: number
      button: number
      at: number
      pan: boolean
      alt: boolean
    } | null = null
    let wheelAnchor: (Anchor & { x: number; y: number; at: number }) | null =
      null
    let wheelKind: { kind: WheelGesture; at: number } | null = null

    /** The pose gestures build on: where the camera is going, else where
     * it is. */
    const base = (): Pose =>
      goalRef.current ?? {
        pos: camera.position.clone(),
        target: targetRef.current.clone(),
        zoom: camera.zoom,
      }

    const clampFloor = (p: { pos: THREE.Vector3; target: THREE.Vector3 }) => {
      if (!opts.current.floor) return
      const min = limits()
      const r = aboveFloor(tuple(p.pos), tuple(p.target), min.cam, min.target)
      p.pos.set(...r.cam)
      p.target.set(...r.target)
    }

    /** Ease toward `p` (applied in the frame loop). */
    const goTo = (p: Pose, turning = false) => {
      clampFloor(p)
      // A zoom in the middle of a turn: the turn goes on from there.
      if (!turning && gesture?.mode === "orbit") {
        gesture.from = p
        gesture.yaw = gesture.pitch = 0
      }
      goalRef.current = p
      markCameraMoving()
      invalidate()
    }

    /** Any input takes the camera back from a fly-to. */
    const interrupt = () => {
      fly.current = null
      requestRef.current = null
    }

    const toNdc = (clientX: number, clientY: number) => {
      const r = el.getBoundingClientRect()
      _ndc.set(
        ((clientX - r.left) / r.width) * 2 - 1,
        -((clientY - r.top) / r.height) * 2 + 1
      )
      return _ndc
    }

    const rayAt = (clientX: number, clientY: number) => {
      camera.updateMatrixWorld()
      raycaster.setFromCamera(toNdc(clientX, clientY), camera)
      return raycaster.ray
    }

    /** What the pointer is over. One raycast against the drawn meshes;
     * the floor plane if the ray hits nothing; else the orbit's depth. */
    const pick = (clientX: number, clientY: number): Anchor => {
      const ray = rayAt(clientX, clientY)
      const meshes: THREE.Object3D[] = []
      scene.traverseVisible((o) => {
        if (o instanceof THREE.Mesh) meshes.push(o)
      })
      for (const hit of raycaster.intersectObjects(meshes, false)) {
        const mat = (hit.object as THREE.Mesh).material
        const m = (Array.isArray(mat) ? mat[0] : mat) as
          THREE.Material | undefined
        if (m?.transparent && m.opacity < 0.05) continue
        let normal: Vec3 | null = null
        if (hit.face) {
          _normal
            .copy(hit.face.normal)
            .transformDirection(hit.object.matrixWorld)
          // The side that is seen, on a surface with two.
          if (_normal.dot(ray.direction) > 0) _normal.negate()
          normal = tuple(_normal)
        }
        const up = opts.current.floor && !!normal && normal[1] > 0.9
        return {
          point: tuple(hit.point),
          normal,
          kind: up ? "floor" : "object",
        }
      }
      const o = tuple(ray.origin)
      const dir = tuple(ray.direction)
      if (opts.current.floor) {
        const y = opts.current.lowest?.() ?? 0
        const t = rayPlane(o, dir, [0, y, 0], [0, 1, 0])
        if (t != null && t < opts.current.maxDistance * 2)
          return {
            point: [o[0] + dir[0] * t, o[1] + dir[1] * t, o[2] + dir[2] * t],
            normal: [0, 1, 0],
            kind: "floor",
          }
      }
      // Nothing there: the orbit's depth on the ray.
      const d = Math.max(
        opts.current.minDistance,
        _v.subVectors(targetRef.current, ray.origin).dot(ray.direction)
      )
      return {
        point: [o[0] + dir[0] * d, o[1] + dir[1] * d, o[2] + dir[2] * d],
        normal: null,
        kind: "free",
      }
    }

    /** World units per screen pixel at `depth` along the sight line. */
    const perPixel = (depth: number, zoom: number) => {
      const h = el.clientHeight
      if (isOrtho(camera))
        return worldPerPixel(
          {
            kind: "orthographic",
            viewHeight: camera.top - camera.bottom,
            zoom,
          },
          h
        )
      return worldPerPixel(
        { kind: "perspective", fovY: (camera.fov * Math.PI) / 180, depth },
        h
      )
    }

    /** Depth of `point` along the pose's sight line, at least the stop -
     * and no more than a few times the target's, so a grab near the
     * horizon does not fling the view. */
    const depthOf = (p: Pose, point: THREE.Vector3) => {
      const { fwd } = axesOf(p.pos, p.target)
      const reach = Math.max(p.pos.distanceTo(p.target) * 4, 10)
      return Math.min(
        reach,
        Math.max(opts.current.minDistance, _v.subVectors(point, p.pos).dot(fwd))
      )
    }

    /** Look around is on. Walking has its own hands (walk-rig). */
    const looking = () => !walks() && readCameraMode() === "look"

    const shown = (p: Vec3) => {
      camera.updateMatrixWorld()
      const v = _v.set(...p).project(camera)
      return inView([v.x, v.y, v.z])
    }

    /** Turn about `point` from now on; nothing moves. */
    const setCentre = (point: Vec3) => {
      const p = base()
      const { fwd } = axesOf(p.pos, p.target)
      const r = clickPivot(
        tuple(p.pos),
        tuple(fwd),
        point,
        opts.current.minDistance
      )
      pivotRef.current = new THREE.Vector3(...r.pivot)
      if (goalRef.current) goalRef.current.target.set(...r.target)
      else targetRef.current.set(...r.target)
      markerAt.current = point
      markerRef.current = { at: performance.now() / 1000, held: false }
      invalidate()
    }
    spotRef.current = { pick, setCentre }

    /** The scene lets go of what the pointer is over. */
    const unhover = () =>
      get().events.handlers?.onPointerLeave(new PointerEvent("pointerleave"))

    /** The pointer over the canvas says what a click does. And the scene
     * takes no part in what is the camera's: nothing lights up under a drag,
     * nor at all in Look around. */
    const cursor = () => {
      if (walks()) return
      const mine = !!gesture || looking()
      if (get().events.enabled === mine) {
        if (mine) unhover()
        get().setEvents({ enabled: !mine })
      }
      el.style.cursor = gesture ? "grabbing" : looking() ? "crosshair" : ""
    }
    cursor()
    const offMode = subscribeCameraMode(cursor)
    const offView = view?.subscribe(cursor)

    // ── Wheel ───────────────────────────────────────────────────────────
    const onWheel = (e: WheelEvent) => {
      if (walks()) return
      e.preventDefault()
      interrupt()
      const now = performance.now()
      const latched =
        wheelKind && now - wheelKind.at < WHEEL_BURST_MS ? wheelKind.kind : null
      const kind = classifyWheel(e, latched)
      wheelKind = { kind, at: now }

      if (kind === "pan") {
        // A trackpad swipe: slide the view like scrolling a page.
        const p = base()
        const px = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 800 : 1
        const { right, up } = axesOf(p.pos, p.target)
        const off = new THREE.Vector3(
          ...screenPan(
            -e.deltaX * px,
            -e.deltaY * px,
            perPixel(depthOf(p, pivotRef.current ?? p.target), p.zoom),
            tuple(right),
            tuple(up)
          )
        )
        p.pos.add(off)
        p.target.add(off)
        goTo(p)
        return
      }

      const notches = wheelNotches(e.deltaY, e.deltaMode, e.ctrlKey)
      if (notches === 0) return

      if (isOrtho(camera)) {
        const p = base()
        const { right, up } = axesOf(p.pos, p.target)
        const ndc = toNdc(e.clientX, e.clientY)
        const r = orthoZoomAt(
          [ndc.x, ndc.y],
          (camera.right - camera.left) / 2,
          (camera.top - camera.bottom) / 2,
          p.zoom,
          orthoZoomFactor(notches),
          tuple(right),
          tuple(up)
        )
        const shift = new THREE.Vector3(...r.shift)
        p.pos.add(shift)
        p.target.add(shift)
        p.zoom = r.zoom
        goTo(p)
        return
      }

      let a = wheelAnchor
      if (
        !a ||
        now - a.at > WHEEL_BURST_MS ||
        Math.abs(e.clientX - a.x) > 2 ||
        Math.abs(e.clientY - a.y) > 2
      ) {
        a = { ...pick(e.clientX, e.clientY), x: e.clientX, y: e.clientY, at: 0 }
      }
      a.at = now
      wheelAnchor = a
      const gap = opts.current.minDistance
      const p = base()
      const d = p.pos.distanceTo(_v.set(...a.point))
      if (
        notches < 0 &&
        opts.current.dollyThrough &&
        a.kind !== "floor" &&
        d <= gap * 1.2 + 1e-6
      ) {
        // Stopped at a face: walk on through it - the aisle behind a rack,
        // the inside of a chassis - and anchor afresh beyond. The floor is
        // never passed through.
        const step = dollyThroughStep(
          tuple(p.pos),
          a.point,
          notches * 100,
          d,
          Infinity,
          gap * THROUGH_STEPS_PER_GAP
        )
        if (step) {
          const s = new THREE.Vector3(...step)
          p.pos.add(s)
          p.target.add(s)
        }
        wheelAnchor = null
        pivotRef.current = null
        goTo(p)
        return
      }
      const { fwd } = axesOf(p.pos, p.target)
      const next = zoomTowards(tuple(p.pos), a.point, notches, {
        minGap: gap,
        maxDist: Infinity,
      })
      p.pos.set(...next)
      p.target.set(...targetAtDepth(next, tuple(fwd), a.point, gap))
      goTo(p)
    }

    // ── Pointer gestures ────────────────────────────────────────────────
    /** The middle of a lone object while the view takes in all of it: it
     * then turns on the spot, wherever on it the drag began. */
    const wholeObject = (p: Pose): Vec3 | null => {
      const home = homeRef.current
      if (!home || opts.current.bounds || !shown(home.target)) return null
      const seen = _v.set(...home.target).distanceTo(p.pos)
      const placed = _v
        .set(...home.target)
        .distanceTo(new THREE.Vector3(...home.pos))
      return isOrtho(camera) || seen > placed * 0.6 ? home.target : null
    }

    const startOrbit = (id: number, x: number, y: number, alt: boolean) => {
      const from = base()
      const centre =
        !alt && pivotRef.current && shown(tuple(pivotRef.current))
          ? tuple(pivotRef.current)
          : null
      const whole = centre || alt ? null : wholeObject(from)
      const a = centre || whole ? null : pick(x, y)
      const pivot = turnPivot({
        centre,
        whole,
        under:
          a && a.kind !== "free"
            ? {
                point: a.point,
                distance: _v.set(...a.point).distanceTo(from.pos),
              }
            : null,
        target: tuple(from.target),
        targetDistance: from.pos.distanceTo(from.target),
      })
      markerAt.current = pivot
      gesture = {
        mode: "orbit",
        id,
        x,
        y,
        pivot,
        from: {
          pos: from.pos.clone(),
          target: from.target.clone(),
          zoom: from.zoom,
        },
        yaw: 0,
        pitch: 0,
      }
    }

    const startPan = (id: number, x: number, y: number) => {
      const p = base()
      const a = pick(x, y)
      const { right, up } = axesOf(p.pos, p.target)
      gesture = {
        mode: "pan",
        id,
        x0: x,
        y0: y,
        pos0: p.pos.clone(),
        target0: p.target.clone(),
        perPx: perPixel(depthOf(p, _v.set(...a.point)), p.zoom),
        right: tuple(right),
        up: tuple(up),
      }
    }

    const startDrag = (
      id: number,
      x: number,
      y: number,
      pan: boolean,
      alt: boolean
    ) => {
      if (pan || readDragMoves()) startPan(id, x, y)
      else startOrbit(id, x, y, alt)
      cursor()
    }

    const pinchState = () => {
      const [p, q] = [...pointers.values()]
      return {
        mid: [(p.x + q.x) / 2, (p.y + q.y) / 2] as [number, number],
        spread: Math.max(1, Math.hypot(p.x - q.x, p.y - q.y)),
      }
    }

    const startPinch = () => {
      const { mid, spread } = pinchState()
      // Fingers own the camera directly: drop any easing first.
      if (goalRef.current) {
        camera.position.copy(goalRef.current.pos)
        targetRef.current.copy(goalRef.current.target)
        goalRef.current = null
      }
      const a = pick(mid[0], mid[1])
      const p = base()
      const grab = new THREE.Vector3(...a.point)
      gesture = {
        mode: "pinch",
        mid,
        spread,
        perPx: perPixel(depthOf(p, grab), p.zoom),
        grab,
      }
    }

    /** Whether a click sets the centre instead of going to the scene. */
    const takesClick = (alt: boolean) => alt || looking()
    let clickAlt = false

    const onPointerDown = (e: PointerEvent) => {
      if (walks() || (e.pointerType === "mouse" && e.button > 2)) return
      // Middle-drag pans here, not the browser's autoscroll.
      if (e.button === 1) e.preventDefault()
      interrupt()
      dragged = false
      try {
        el.setPointerCapture(e.pointerId)
      } catch {
        // A synthetic or already-released pointer - nothing to capture.
      }
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
      if (pointers.size === 1) {
        downAt = {
          id: e.pointerId,
          x: e.clientX,
          y: e.clientY,
          button: e.button,
          at: performance.now(),
          pan:
            e.button === 1 ||
            e.button === 2 ||
            (e.button === 0 && (e.shiftKey || e.ctrlKey || e.metaKey)),
          alt: e.altKey,
        }
        // Nothing moves yet: the drag begins once the press has left its
        // spot, so a click never nudges the view.
        gesture = null
        return
      }
      if (pointers.size === 2) {
        dragged = true
        startPinch()
        return
      }
    }

    const onPointerMove = (e: PointerEvent) => {
      if (view) {
        view.pointer = { x: e.clientX, y: e.clientY }
        view.over = true
      }
      if (!pointers.has(e.pointerId)) return
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
      if (
        downAt &&
        !dragged &&
        pastSlop(e.clientX - downAt.x, e.clientY - downAt.y)
      ) {
        dragged = true
        if (controls.enabled && pointers.size === 1) {
          // The point pressed stays under a sliding view; a turn begins
          // where the pointer is now, without a jump.
          const at = downAt.pan || readDragMoves() ? downAt : null
          startDrag(
            e.pointerId,
            at?.x ?? e.clientX,
            at?.y ?? e.clientY,
            downAt.pan,
            downAt.alt
          )
        }
      }
      const g = gesture
      if (!g) return
      // Something in the scene took the drag (a port being moved).
      if (!controls.enabled) {
        gesture = null
        if (markerRef.current?.held) markerRef.current = null
        cursor()
        return
      }
      if (g.mode === "pinch") {
        if (pointers.size < 2) return
        const { mid, spread } = pinchState()
        // Pan: the fingers' midpoint carries the view with it.
        const { right, up } = axesOf(camera.position, targetRef.current)
        const off = new THREE.Vector3(
          ...screenPan(
            mid[0] - g.mid[0],
            mid[1] - g.mid[1],
            g.perPx,
            tuple(right),
            tuple(up)
          )
        )
        camera.position.add(off)
        targetRef.current.add(off)
        g.grab.add(off)
        if (isOrtho(camera)) {
          camera.zoom = Math.max(1e-9, (camera.zoom * spread) / g.spread)
          camera.updateProjectionMatrix()
          g.perPx *= g.spread / spread
        } else {
          // Zoom: scale the distance to the grabbed point by the spread,
          // never through it.
          const offset = camera.position.clone().sub(g.grab)
          const d = offset.length()
          const next = Math.max(
            opts.current.minDistance,
            (d * g.spread) / spread
          )
          if (d > 0) {
            camera.position.copy(g.grab).addScaledVector(offset, next / d)
            g.perPx *= next / d
          }
        }
        g.mid = mid
        g.spread = spread
        clampFloor({ pos: camera.position, target: targetRef.current })
        camera.lookAt(targetRef.current)
        camera.updateMatrixWorld()
        markCameraMoving()
        invalidate()
        return
      }
      if (g.id !== e.pointerId) return
      if (g.mode === "orbit") {
        const h = Math.max(1, el.clientHeight)
        const yaw = (-2 * Math.PI * (e.clientX - g.x)) / h
        const pitch = (-2 * Math.PI * (e.clientY - g.y)) / h
        g.x = e.clientX
        g.y = e.clientY
        g.yaw += yaw
        const from = tuple(g.from.pos)
        const to = tuple(g.from.target)
        g.pitch = clampPitch(from, to, g.pitch + pitch)
        const r = orbitView(from, to, g.pivot, g.yaw, g.pitch, limits().cam)
        const p: Pose = {
          pos: new THREE.Vector3(...r.cam),
          target: new THREE.Vector3(...r.target),
          zoom: g.from.zoom,
        }
        // Show what it turns about while it turns.
        markerRef.current = { at: 0, held: true }
        goTo(p, true)
        return
      }
      const off = new THREE.Vector3(
        ...screenPan(e.clientX - g.x0, e.clientY - g.y0, g.perPx, g.right, g.up)
      )
      const p = base()
      p.pos.copy(g.pos0).add(off)
      p.target.copy(g.target0).add(off)
      goTo(p)
    }

    const onPointerUp = (e: PointerEvent) => {
      if (!pointers.delete(e.pointerId)) return
      try {
        el.releasePointerCapture(e.pointerId)
      } catch {
        // Already released.
      }
      // An orbit let go: the marker stays a moment, then fades out.
      if (markerRef.current?.held)
        markerRef.current = {
          at: performance.now() / 1000 - MARKER_FADE_IN,
          held: false,
        }
      if (pointers.size === 0) {
        // A second press of the mouse's other buttons may end this one.
        const still =
          e.type === "pointerup" &&
          !!downAt &&
          isClick(dragged, performance.now() - downAt.at)
        // Held down without moving is not a click either.
        if (!still) dragged = true
        else if (controls.enabled) {
          if (downAt!.button === 0 && takesClick(downAt!.alt)) {
            const a = pick(e.clientX, e.clientY)
            if (a.kind !== "free") setCentre(a.point)
          } else if (downAt!.button === 2 && view)
            view.askMenu({
              x: e.clientX,
              y: e.clientY,
              spot: pick(e.clientX, e.clientY),
            })
        }
        gesture = null
        cursor()
        clickAlt = !!downAt?.alt
        downAt = null
        invalidate()
        return
      }
      // A finger lifted off a pinch: the other carries on from where it
      // is, without a jump.
      if (pointers.size === 1) {
        const [[id, p]] = [...pointers.entries()]
        startDrag(id, p.x, p.y, false, false)
      }
    }

    // Capture phase on the canvas: the scene's click handlers listen on
    // the canvas's parent, so a swallowed click never reaches them.
    const onClickCapture = (e: MouseEvent) => {
      if (!walks() && (dragged || takesClick(clickAlt))) {
        e.stopPropagation()
        dragged = false
        clickAlt = false
        return
      }
      // A click is what the rig says it is: fiber only counts a click on
      // nothing within 2 px, and a hand that shook 3 left the selection.
      const at = get().internal.initialClick
      at[0] = e.offsetX
      at[1] = e.offsetY
    }
    const onDoubleClick = (e: MouseEvent) => {
      if (!takesClick(e.altKey)) return
      e.stopPropagation()
      const a = pick(e.clientX, e.clientY)
      if (a.kind !== "free") api.current?.goTo(a)
    }
    const onLeave = () => {
      if (view) view.over = false
    }
    const onContextMenu = (e: MouseEvent) => {
      // The canvas has no browser menu - right-drag is pan.
      e.preventDefault()
      if (dragged || looking()) e.stopPropagation()
    }

    el.style.touchAction = "none"
    el.addEventListener("wheel", onWheel, { passive: false })
    el.addEventListener("pointerdown", onPointerDown)
    el.addEventListener("pointermove", onPointerMove)
    el.addEventListener("pointerup", onPointerUp)
    el.addEventListener("pointercancel", onPointerUp)
    el.addEventListener("pointerleave", onLeave)
    el.addEventListener("click", onClickCapture, true)
    el.addEventListener("dblclick", onDoubleClick, true)
    el.addEventListener("contextmenu", onContextMenu, true)
    return () => {
      el.removeEventListener("wheel", onWheel)
      el.removeEventListener("pointerdown", onPointerDown)
      el.removeEventListener("pointermove", onPointerMove)
      el.removeEventListener("pointerup", onPointerUp)
      el.removeEventListener("pointercancel", onPointerUp)
      el.removeEventListener("pointerleave", onLeave)
      el.removeEventListener("click", onClickCapture, true)
      el.removeEventListener("dblclick", onDoubleClick, true)
      offMode()
      offView?.()
      get().setEvents({ enabled: true })
      el.style.cursor = ""
      el.removeEventListener("contextmenu", onContextMenu, true)
    }
  }, [
    gl,
    camera,
    scene,
    invalidate,
    requestRef,
    controls,
    view,
    get,
    walks,
    limits,
  ])

  // The framing calls, for keys and HUD buttons outside the canvas.
  useEffect(() => {
    const request = (to: { target: Vec3; position: Vec3 }) => {
      requestRef.current = {
        target: new THREE.Vector3(...to.target),
        position: new THREE.Vector3(...to.position),
      }
      invalidate()
    }
    const calls: NavApi = {
      frame(min, max, elevation = FRAME_ELEVATION) {
        const dir = viewDirection(
          tuple(camera.getWorldDirection(_fwd)),
          elevation
        )
        request(
          frameBox(min, max, dir, fovY(), aspect(), {
            minDist: opts.current.minDistance * 4,
          })
        )
      },
      fitAll() {
        asWhole.current = true
        const b = boundsNow()
        if (!b) {
          const home = homeRef.current
          if (home) request({ position: home.pos, target: home.target })
          return
        }
        const all = opts.current.whole?.()
        // Where the camera is, or is on its way to.
        const going = requestRef.current
        const now = going
          ? { position: tuple(going.position), target: tuple(going.target) }
          : fly.current
            ? { position: fly.current.toPos, target: fly.current.toTarget }
            : {
                position: tuple(camera.position),
                target: tuple(targetRef.current),
              }
        const to = framed(b)
        request(all && sameSpot(now, to) ? framed(all) : to)
      },
      fitFrom(side) {
        const b = boundsNow()
        if (!b) return
        asWhole.current = true
        const dir: Vec3 =
          side === "top" ? [0, 1, 0.001] : [0, Math.sin(0.35), Math.cos(0.35)]
        request(frameBox(b.min, b.max, dir, fovY(), aspect(), { margin: 1.05 }))
      },
      setCentre: (point) => spotRef.current?.setCentre(point),
      clearCentre() {
        pivotRef.current = null
      },
      goTo(spot) {
        const [px, py, pz] = spot.point
        const from = camera.position
        const d = from.distanceTo(_v.set(px, py, pz))
        const near = Math.max(
          opts.current.minDistance * 4,
          Math.min(d * GO_SHARE, opts.current.floor ? GO_MAX_M : Infinity)
        )
        const k = d > 0 ? near / d : 0
        request({
          target: spot.point,
          position: [
            px + (from.x - px) * k,
            Math.max(py + (from.y - py) * k, limits().cam),
            pz + (from.z - pz) * k,
          ],
        })
      },
      lookAt(spot) {
        if (!spot.normal) return
        const n = new THREE.Vector3(...spot.normal)
        // An upright face is looked at level, even when it leans a little.
        if (Math.abs(n.y) < 0.35) n.setY(0)
        // Straight above or below keeps the way that is up on screen.
        else if (Math.hypot(n.x, n.z) < 0.02) {
          camera.getWorldDirection(_fwd).setY(0)
          if (_fwd.lengthSq() > 1e-8) n.addScaledVector(_fwd.normalize(), -0.02)
        }
        n.normalize()
        const at = new THREE.Vector3(...spot.point)
        const d = Math.max(
          opts.current.minDistance * 4,
          Math.min(
            camera.position.distanceTo(at),
            opts.current.floor ? GO_MAX_M : Infinity
          )
        )
        const position = at.clone().addScaledVector(n, d)
        position.y = Math.max(position.y, limits().cam)
        request({ target: spot.point, position: tuple(position) })
      },
      back() {
        const to = jumpsRef.current.pop()
        if (!to) return false
        goingBack.current = true
        request({ target: to.target, position: to.pos })
        if (view) {
          view.jumps = jumpsRef.current.length
          view.changed()
        }
        return true
      },
      remember() {
        jumpsRef.current = [
          ...jumpsRef.current,
          { pos: tuple(camera.position), target: tuple(targetRef.current) },
        ].slice(-HISTORY)
        if (view) {
          view.jumps = jumpsRef.current.length
          view.changed()
        }
      },
      ahead() {
        const r = gl.domElement.getBoundingClientRect()
        const seen = spotRef.current?.pick(
          r.left + r.width / 2,
          r.top + r.height / 2
        )
        return seen && seen.kind !== "free"
          ? seen.point
          : tuple(targetRef.current)
      },
      spotAt: (x, y) =>
        spotRef.current?.pick(x, y) ?? {
          point: tuple(targetRef.current),
          normal: null,
          kind: "free",
        },
    }
    api.current = calls
    if (navRef) navRef.current = calls
    if (view) view.nav = calls
    return () => {
      api.current = null
      if (navRef) navRef.current = null
      if (view) view.nav = null
    }
  }, [
    navRef,
    camera,
    gl,
    invalidate,
    requestRef,
    view,
    limits,
    boundsNow,
    framed,
    fovY,
    aspect,
  ])

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (isEditableTarget(e.target) || layerOpen()) return
      // The room has the keys; a view on a page only while the pointer is
      // over it.
      if (!keyboard && !view?.over) return
      // Back to the last view - with none left, the browser's own Back.
      if (e.altKey && e.key === "ArrowLeft" && !e.ctrlKey && !e.metaKey) {
        if (api.current?.back()) e.preventDefault()
        return
      }
      // Leave browser/app shortcuts (Ctrl+A…) alone.
      if (e.metaKey || e.ctrlKey || e.altKey) return
      if (e.key === "1" || e.key === "2") {
        view?.stopWalk()
        setCameraMode(e.key === "1" ? "select" : "look")
        return
      }
      if (e.key === "3" && view?.canWalk) {
        if (view.walking) view.stopWalk()
        else view.startWalk()
        return
      }
      if (
        (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) &&
        view?.openMenu &&
        view.pointer &&
        !walks()
      ) {
        e.preventDefault()
        const { x, y } = view.pointer
        view.askMenu({ x, y, spot: api.current!.spotAt(x, y) })
        return
      }
      // Held: a drag on a handle, or a view through a camera.
      if (!controls.enabled) return
      // A slider or a menu in the panel took the key.
      if (e.defaultPrevented) return
      if (e.key === "0" || (keyboard && e.key === "Home")) {
        e.preventDefault()
        api.current?.fitAll()
        return
      }
      if (!keyboard) return
      const key = normalizeKey(e.key)
      if (walks() || !NAV_KEYS.has(key)) return
      // Only keys whose default scrolls the page; w/a/s/d/c/Shift stay
      // untouched (and Escape is never ours - the scene's flows own it).
      if (PAGE_SCROLL_KEYS.has(key)) e.preventDefault()
      // First nav key of a session: land any eased move, then put the target
      // at the depth of what is looked at, so the speed fits it - quick
      // across a hall, slow in front of a rack.
      if (pressed.current.size === 0) {
        const g = goalRef.current
        if (g) {
          camera.position.copy(g.pos)
          targetRef.current.copy(g.target)
          goalRef.current = null
        }
        const r = gl.domElement.getBoundingClientRect()
        const seen = spotRef.current?.pick(
          r.left + r.width / 2,
          r.top + r.height / 2
        )
        if (seen && seen.kind !== "free") {
          const { fwd } = axesOf(camera.position, targetRef.current)
          targetRef.current.set(
            ...targetAtDepth(
              tuple(camera.position),
              tuple(fwd),
              seen.point,
              opts.current.minDistance
            )
          )
        }
      }
      pressed.current.add(key)
      // Driving the camera overrides an in-flight (or just-requested) fly-to.
      fly.current = null
      requestRef.current = null
      // frameloop="demand": kick the loop; useFrame keeps it alive from here.
      invalidate()
    }
    const onKeyUp = (e: KeyboardEvent) => {
      // No guards on release: a key that went down must always come back up,
      // even if focus moved into a field or a modifier joined mid-hold.
      pressed.current.delete(normalizeKey(e.key))
    }
    const onBlur = () => {
      // Alt-tab with a key held must not pan forever.
      pressed.current.clear()
    }
    window.addEventListener("keydown", onKeyDown)
    window.addEventListener("keyup", onKeyUp)
    window.addEventListener("blur", onBlur)
    return () => {
      window.removeEventListener("keydown", onKeyDown)
      window.removeEventListener("keyup", onKeyUp)
      window.removeEventListener("blur", onBlur)
    }
  }, [keyboard, invalidate, requestRef, camera, gl, view, walks, controls])

  // The nearest thing to the camera, for the near plane: the distance to
  // every visible mesh's box - floors, zones and walls too, which turn off
  // raycasting so they don't take clicks (a ray probe walked through them,
  // and the camera saw through a floor it hovered over). A box's distance is
  // never more than its surface's, so the plane stays in front of it.
  const probeSurface = (
    cam: THREE.PerspectiveCamera,
    reach: number
  ): number => {
    let best = Infinity
    forEachVisibleBox(scene, marker, (box) => {
      const d = box.distanceToPoint(cam.position)
      if (d < best) best = d
    })
    return best <= reach * 2 ? best : Infinity
  }

  /** The view asked for, moved over so that its middle is the middle of what
   * a panel at the right leaves free. */
  const besidePanel = (
    cam: THREE.PerspectiveCamera | THREE.OrthographicCamera,
    to: FlyToRequest
  ): FlyToRequest => {
    const w = gl.domElement.clientWidth
    const px = Math.min(opts.current.insetRight?.() ?? 0, w * 0.6)
    if (px <= 0 || isOrtho(cam)) return to
    const { right } = axesOf(to.position, to.target)
    const perPx = worldPerPixel(
      {
        kind: "perspective",
        fovY: (cam.fov * Math.PI) / 180,
        depth: to.position.distanceTo(to.target),
      },
      gl.domElement.clientHeight
    )
    const off = right.multiplyScalar((px / 2) * perPx)
    return {
      target: to.target.clone().add(off),
      position: to.position.clone().add(off),
    }
  }

  useFrame((state, delta) => {
    const cam = state.camera as
      THREE.PerspectiveCamera | THREE.OrthographicCamera
    const tgt = targetRef.current
    const dt = Math.min(delta, MAX_NAV_DT)
    const reduced = prefersReducedMotion()
    // Settle loop: racks defer their LOD/panel swaps while the camera moves
    // (see camera-motion.ts), and with frameloop="demand" nothing else
    // promises a frame AFTER the motion window closes. Keep frames coming
    // through the window plus its tail, so the swap-applying frame always
    // arrives, whatever moved the camera.
    if (isCameraSettling()) invalidate()

    // Someone walks: the camera is theirs. A flight asked for ends that, and
    // waits until it is let go.
    if (walks()) {
      goalRef.current = null
      fly.current = null
      pressed.current.clear()
      if (requestRef.current) view?.stopWalk()
    }

    // Pick up a new request.
    if (requestRef.current && !walks()) {
      const asked = requestRef.current
      requestRef.current = null
      goalRef.current = null
      pivotRef.current = null
      const to =
        goingBack.current || asWhole.current
          ? asked
          : besidePanel(cam, {
              target: asked.target,
              position: new THREE.Vector3(
                ...standClear(
                  tuple(asked.target),
                  tuple(asked.position),
                  opts.current.solids ?? []
                )
              ),
            })
      asWhole.current = false
      // What Back returns to: where the view was, unless this is a Back.
      if (!goingBack.current && cam.position.distanceTo(to.position) > 1e-3)
        api.current?.remember()
      goingBack.current = false
      const travel = Math.max(
        cam.position.distanceTo(to.position),
        tgt.distanceTo(to.target)
      )
      fly.current = {
        fromPos: tuple(cam.position),
        fromTarget: tuple(tgt),
        toPos: tuple(to.position),
        toTarget: tuple(to.target),
        duration: reduced ? 0 : flyDuration(travel),
        t: 0,
      }
    }
    const f = fly.current
    if (f) {
      const step = advanceFly(f, dt)
      f.t = step.t
      cam.position.set(...step.pos)
      tgt.set(...step.target)
      cam.lookAt(tgt)
      markCameraMoving()
      if (step.done) fly.current = null
      invalidate()
    } else if (goalRef.current) {
      // Ease toward where the hand put the camera.
      const g = goalRef.current
      const k = easeShare(dt, reduced)
      cam.position.lerp(g.pos, k)
      tgt.lerp(g.target, k)
      if (isOrtho(cam) && cam.zoom !== g.zoom) {
        cam.zoom += (g.zoom - cam.zoom) * k
        if (Math.abs(cam.zoom - g.zoom) <= g.zoom * 1e-4) cam.zoom = g.zoom
        cam.updateProjectionMatrix()
      }
      const eps = Math.max(1e-6, g.pos.distanceTo(g.target)) * 1e-4
      if (
        cam.position.distanceTo(g.pos) <= eps &&
        tgt.distanceTo(g.target) <= eps &&
        (!isOrtho(cam) || cam.zoom === g.zoom)
      ) {
        cam.position.copy(g.pos)
        tgt.copy(g.target)
        goalRef.current = null
      }
      cam.lookAt(tgt)
      markCameraMoving()
      invalidate()
    } else if (pressed.current.size > 0) {
      const keysDown = pressed.current
      // Forward = camera→target projected onto the ground plane.
      _fwd.copy(tgt).sub(cam.position)
      _fwd.y = 0
      if (_fwd.lengthSq() < 1e-8) {
        // Looking straight down: fall back to screen-up so arrows keep
        // meaning.
        _fwd.set(0, 1, 0).applyQuaternion(cam.quaternion)
        _fwd.y = 0
      }
      if (_fwd.lengthSq() > 1e-8) _fwd.normalize()
      const [dx, dy, dz] = panVector(
        keysDown,
        [_fwd.x, _fwd.z],
        cam.position.distanceTo(tgt),
        dt
      )
      if (dx !== 0 || dy !== 0 || dz !== 0) {
        cam.position.x += dx
        cam.position.y += dy
        cam.position.z += dz
        tgt.x += dx
        tgt.y += dy
        tgt.z += dz
        if (opts.current.floor) {
          const min = limits()
          const r = aboveFloor(
            tuple(cam.position),
            tuple(tgt),
            min.cam,
            min.target
          )
          cam.position.set(...r.cam)
          tgt.set(...r.target)
        }
        cam.lookAt(tgt)
        markCameraMoving()
      }
      // Demand frameloop: keep frames coming while any nav key is held -
      // opposing keys can sum to zero, but a release must resume motion
      // without needing a fresh keydown.
      invalidate()
    } else if (opts.current.lowest && !walks()) {
      // The floor the camera was down at is gone: up to the lowest left,
      // rather than at the next touch.
      const min = limits()
      if (cam.position.y < min.cam - 1e-3) {
        const r = aboveFloor(
          tuple(cam.position),
          tuple(tgt),
          min.cam,
          min.target
        )
        goalRef.current = {
          pos: new THREE.Vector3(...r.cam),
          target: new THREE.Vector3(...r.target),
          zoom: cam.zoom,
        }
        markCameraMoving()
        invalidate()
      }
    }

    // Clip planes (perspective): the near plane stays in front of the
    // nearest surface in view, the far plane follows a zoom-out that has
    // no limit (see adaptiveNear). Rebuilt only past a 20% drift.
    if (!isOrtho(cam)) {
      cam.updateMatrixWorld()
      const toTarget = cam.position.distanceTo(tgt)
      let toSurface = Infinity
      if (toTarget * 0.02 > opts.current.minNear) {
        const now = performance.now()
        const pr = probeRef.current
        if (!pr || now - pr.at > PROBE_MS) {
          const depth = probeSurface(cam, toTarget * 0.02 * 4)
          probeRef.current = { depth, from: cam.position.clone(), at: now }
          toSurface = depth
        } else {
          // Between probes, assume the camera went straight at it.
          toSurface = Math.max(0, pr.depth - cam.position.distanceTo(pr.from))
        }
      }
      // A far the scene set (a viewer re-framing) becomes the base.
      if (!farRef.current || farRef.current.set !== cam.far)
        farRef.current = { base: cam.far, set: cam.far }
      const fr = farRef.current
      const far = adaptiveFar(toTarget, fr.base)
      const near = adaptiveNear({
        toTarget,
        toSurface,
        height: opts.current.floor
          ? cam.position.y - (opts.current.lowest?.() ?? 0)
          : Infinity,
        min: opts.current.minNear,
        far,
      })
      if (near !== cam.near || far !== cam.far) {
        cam.near = near
        cam.far = far
        fr.set = far
        cam.updateProjectionMatrix()
      }
    } else {
      // Orthographic: the planes hold everything drawn, wherever an orbit
      // took the camera (see fitOrthoClip).
      fitOrthoClip(cam, scene, marker)
    }

    // The pivot marker: fades in on a click, full while an orbit turns.
    const m = markerRef.current
    const pivot = _v.set(...markerAt.current)
    if (m) {
      const t = m.held ? 0 : performance.now() / 1000 - m.at
      const o = markerOpacity(t, reduced, m.held)
      marker.material.opacity = o * 0.75
      marker.visible = o > 0
      marker.position.copy(pivot)
      const viewH = isOrtho(cam)
        ? (cam.top - cam.bottom) / cam.zoom
        : 2 *
          Math.max(cam.position.distanceTo(pivot), 1e-6) *
          Math.tan((cam.fov * Math.PI) / 360)
      marker.scale.setScalar(Math.max(viewH * MARKER_SHARE, 1e-9))
      // A held marker draws with the drag's own frames.
      if (m.held) return
      if (o > 0) invalidate()
      else {
        markerRef.current = null
        marker.visible = false
        invalidate()
      }
    } else if (marker.visible) {
      marker.visible = false
      invalidate()
    }
  })

  return <primitive object={marker} />
}
