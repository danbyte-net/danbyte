import { useEffect, useRef } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import * as THREE from "three"

import { cn } from "@/lib/utils"

import { markCameraMoving, prefersReducedMotion } from "./camera-motion"
import { isEditableTarget, layerOpen } from "./escape"
import type { Solid } from "./solids"
import type { ViewControl } from "./view-control"
import {
  CROUCH_SPEED,
  EYE_CROUCHED,
  EYE_STANDING,
  RUN_SPEED,
  WALK_SPEED,
  canRise,
  eyeStep,
  freeSpot,
  insideSpot,
  walkDirection,
  walkStep,
  zoomBy,
  zoomedFov,
} from "./walk-math"
import type { Spot } from "./walk-math"
import { showWalk, toggleWalkLegend, useWalk } from "./walk-store"

/** A pixel of the mouse turns the head this much (rad). */
const TURN_PER_PX = 0.0022
/** One event moving further is the browser's slip, not a hand (px). */
const SLIP_PX = 400
/** Almost straight up and down, never over the top (rad). */
const MAX_PITCH = 1.5
/** How long the glide to the starting spot takes (s). */
const GLIDE_S = 0.5
/** Standing still this long, what is under the cross lights up (ms). */
const REST_MS = 140
/** A step is worked out for no longer than this, after a stall (s). */
const MAX_DT = 0.1
/** A press that moves the pointer more looks around instead of picking. */
const LOOK_SLOP_PX = 4

const WALK_KEYS = new Set([
  "KeyW",
  "KeyA",
  "KeyS",
  "KeyD",
  "ArrowUp",
  "ArrowDown",
  "ArrowLeft",
  "ArrowRight",
  "ShiftLeft",
  "ShiftRight",
  "KeyC",
])

/** The share of the way to go in `dt` when easing at `rate` per second. */
const ease = (rate: number, dt: number, reduced: boolean) =>
  reduced ? 1 : 1 - Math.exp(-rate * dt)

/**
 * Walk: the camera as someone standing in the room, mounted while
 * `view.walking`. The camera rig stands still meanwhile and takes over where
 * this leaves off.
 *
 * - The pointer is locked and the mouse turns the head. Where the browser
 *   refuses the lock, a drag does and the pointer stays free.
 * - W A S D or the arrows walk (Shift runs, C crouches), stopped by walls,
 *   racks and cabinets (walk-math). Page Up / Down is a ladder. The wheel
 *   zooms as binoculars do, a middle click ends that.
 * - A click or E picks what is under the cross. When that opened a card or panel,
 *   the mouse is let go for its panel; a click in the room walks on. A
 *   right-click lets it go, and takes it back, at any time.
 *
 * It holds everything in refs and draws only while something moves. The
 * scene's own picking runs on a click and once when the view comes to rest,
 * not on every move of the mouse: that would test every mesh in the hall.
 */
export function WalkRig({
  view,
  solids,
  walls,
  home,
}: {
  view: ViewControl
  solids: readonly Solid[]
  /** Those of them that are walls. */
  walls: readonly Solid[]
  /** The middle of what stands in the room (m). */
  home: Spot
}) {
  const { gl, camera, invalidate, get, controls } = useThree()
  const solidsRef = useRef(solids)
  solidsRef.current = solids
  const startRef = useRef({ walls, home })
  const me = useRef({
    at: [0, 0] as Spot,
    yaw: 0,
    pitch: 0,
    /** How high the eyes are, stand when not crouched, and move to. */
    eye: EYE_STANDING,
    stand: EYE_STANDING,
    vx: 0,
    vz: 0,
    zoom: 1,
    zoomTo: 1,
    keys: new Set<string>(),
    glide: null as {
      t: number
      pos: THREE.Vector3
      turn: THREE.Quaternion
    } | null,
    /** The last frame moved: only then does its length say anything. */
    moving: false,
  })

  useEffect(() => {
    const cam = camera as THREE.PerspectiveCamera
    const el = gl.domElement
    const doc = el.ownerDocument
    const m = me.current
    const baseFov = cam.fov
    view.held = true

    // ── Start: upright, on the nearest free spot, looking the same way
    const look = new THREE.Euler().setFromQuaternion(cam.quaternion, "YXZ")
    const asked = view.walkAt
    const from: Spot = [cam.position.x, cam.position.z]
    const to: Spot = asked ? [asked[0], asked[2]] : from
    const inside = view.walkPicked
      ? null
      : insideSpot(
          to,
          startRef.current.home,
          solidsRef.current,
          startRef.current.walls
        )
    m.at = inside?.at ?? freeSpot(to, from, solidsRef.current)
    m.eye = m.stand = EYE_STANDING
    m.yaw = look.y
    // Beside the thing pointed at: facing it.
    const off = Math.hypot(to[0] - m.at[0], to[1] - m.at[1])
    const facing = inside?.facing ?? to
    if (off > 0.1) m.yaw = Math.atan2(m.at[0] - facing[0], m.at[1] - facing[1])
    m.pitch = 0
    m.glide = {
      t: prefersReducedMotion() ? 1 : 0,
      pos: cam.position.clone(),
      turn: cam.quaternion.clone(),
    }
    showWalk({ on: true, zoom: null })
    invalidate()

    // ── The pointer
    let lock: "asked" | "on" | "let-go" | "refused" = "asked"
    const locked = () => doc.pointerLockElement === el
    const ask = () => {
      lock = "asked"
      const refused = () => {
        // Unmounted meanwhile, or the lock came through after all.
        if (view.held && !locked()) lock = "refused"
        cursor()
      }
      try {
        const p = el.requestPointerLock() as Promise<void> | undefined
        p?.catch(refused)
      } catch {
        refused()
      }
    }
    const cursor = () => {
      el.style.cursor = lock === "refused" ? "grab" : ""
    }
    const onLockChange = () => {
      if (locked()) {
        lock = "on"
        cursor()
        return
      }
      if (lock !== "on") return
      // Not let go by us: Escape - or the window was left, which waits.
      if (doc.hasFocus()) view.stopWalk()
      else lock = "let-go"
      m.keys.clear()
    }
    const onLockError = () => {
      lock = "refused"
      cursor()
    }
    ask()

    // The scene reads the middle of the view while the pointer is locked.
    const before = get().events.compute
    get().setEvents({
      enabled: true,
      compute(e, state, previous) {
        if (!locked() && !aiming) return before?.(e, state, previous)
        state.pointer.set(0, 0)
        state.raycaster.setFromCamera(state.pointer, state.camera)
      },
    })
    let aiming = false
    const send = (types: string[]) => {
      const r = el.getBoundingClientRect()
      const init = {
        clientX: r.left + r.width / 2,
        clientY: r.top + r.height / 2,
        bubbles: true,
        cancelable: true,
        pointerId: 1,
        pointerType: "mouse",
      }
      aiming = true
      for (const t of types)
        el.dispatchEvent(
          t === "click" ? new MouseEvent(t, init) : new PointerEvent(t, init)
        )
      aiming = false
    }
    /** Give the mouse back without ending the walk. */
    const letGo = () => {
      lock = "let-go"
      m.keys.clear()
      doc.exitPointerLock()
    }
    /** Pick what is under the cross. */
    const pick = () => {
      send(["pointerdown", "pointerup", "click"])
      // Its panel or card needs the mouse.
      window.setTimeout(() => {
        if (!view.held || !view.card || !locked()) return
        letGo()
      }, 60)
    }

    let rest = 0
    const stirred = () => {
      window.clearTimeout(rest)
      rest = window.setTimeout(() => {
        if (locked()) send(["pointermove"])
      }, REST_MS)
    }
    onStir.current = stirred

    let press: { x: number; y: number; moved: boolean } | null = null
    const turn = (dx: number, dy: number) => {
      if (Math.abs(dx) > SLIP_PX || Math.abs(dy) > SLIP_PX) return
      if (m.glide) return
      const k = TURN_PER_PX / m.zoom
      m.yaw -= dx * k
      m.pitch = Math.max(-MAX_PITCH, Math.min(MAX_PITCH, m.pitch - dy * k))
      stirred()
      invalidate()
    }
    const onMove = (e: PointerEvent) => {
      if (aiming) return
      if (locked()) {
        e.stopPropagation()
        turn(e.movementX, e.movementY)
        return
      }
      if (!press) return
      e.stopPropagation()
      if (!press.moved) {
        const far = Math.hypot(e.clientX - press.x, e.clientY - press.y)
        if (far <= LOOK_SLOP_PX) return
        press.moved = true
        el.style.cursor = "grabbing"
      }
      // The room is dragged along, as in the other modes.
      turn(-e.movementX, -e.movementY)
    }
    const onDown = (e: PointerEvent) => {
      if (aiming) return
      if (e.button === 1) {
        e.preventDefault()
        m.zoomTo = 1
        invalidate()
      }
      // A right-click has no menu here: it lets the mouse go, to reach a
      // panel or a button, and takes it back.
      if (e.button === 2) {
        if (locked()) letGo()
        else if (lock === "let-go") ask()
      }
      if (e.button !== 0) {
        e.stopPropagation()
        return
      }
      if (locked()) {
        e.stopPropagation()
        return
      }
      press = { x: e.clientX, y: e.clientY, moved: false }
      if (lock === "refused") el.setPointerCapture(e.pointerId)
    }
    const onUp = (e: PointerEvent) => {
      if (aiming) return
      if (locked() || e.button !== 0) e.stopPropagation()
    }
    const onClick = (e: MouseEvent) => {
      if (aiming) return
      const dragged = press?.moved
      press = null
      cursor()
      if (locked()) {
        e.stopPropagation()
        pick()
      } else if (dragged) e.stopPropagation()
      else if (lock === "let-go") {
        // Back into the room.
        e.stopPropagation()
        ask()
      }
    }
    const onDouble = (e: MouseEvent) => e.stopPropagation()
    const onContextMenu = (e: MouseEvent) => e.preventDefault()
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      e.stopPropagation()
      const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1
      m.zoomTo = zoomBy(m.zoomTo, e.deltaY * unit)
      stirred()
      invalidate()
    }

    // ── The keys
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (isEditableTarget(e.target) || layerOpen()) return
      const ladder = e.code === "PageUp" || e.code === "PageDown"
      const once = e.code === "KeyE" || e.code === "KeyH"
      if (!WALK_KEYS.has(e.code) && !ladder && !once) return
      // Not the page's shortcuts (nor its scrolling) while one walks.
      e.preventDefault()
      e.stopPropagation()
      if (e.code === "KeyE") {
        if (!e.repeat) pick()
      } else if (e.code === "KeyH") {
        if (!e.repeat) toggleWalkLegend()
      } else if (ladder) {
        const next = eyeStep(m.stand, e.code === "PageUp")
        if (canRise(m.at, m.eye, next, solidsRef.current)) m.stand = next
      } else m.keys.add(e.code)
      invalidate()
    }
    const onKeyUp = (e: KeyboardEvent) => {
      m.keys.delete(e.code)
      invalidate()
    }
    const onBlur = () => m.keys.clear()

    doc.addEventListener("pointerlockchange", onLockChange)
    doc.addEventListener("pointerlockerror", onLockError)
    el.addEventListener("pointermove", onMove, true)
    el.addEventListener("pointerdown", onDown, true)
    el.addEventListener("pointerup", onUp, true)
    el.addEventListener("click", onClick, true)
    el.addEventListener("dblclick", onDouble, true)
    el.addEventListener("contextmenu", onContextMenu, true)
    el.addEventListener("wheel", onWheel, { capture: true, passive: false })
    window.addEventListener("keydown", onKeyDown, true)
    window.addEventListener("keyup", onKeyUp, true)
    window.addEventListener("blur", onBlur)
    return () => {
      window.clearTimeout(rest)
      doc.removeEventListener("pointerlockchange", onLockChange)
      doc.removeEventListener("pointerlockerror", onLockError)
      el.removeEventListener("pointermove", onMove, true)
      el.removeEventListener("pointerdown", onDown, true)
      el.removeEventListener("pointerup", onUp, true)
      el.removeEventListener("click", onClick, true)
      el.removeEventListener("dblclick", onDouble, true)
      el.removeEventListener("contextmenu", onContextMenu, true)
      el.removeEventListener("wheel", onWheel, true)
      window.removeEventListener("keydown", onKeyDown, true)
      window.removeEventListener("keyup", onKeyUp, true)
      window.removeEventListener("blur", onBlur)
      m.keys.clear()
      if (locked()) doc.exitPointerLock()
      get().setEvents({ compute: before })
      cam.fov = baseFov
      cam.updateProjectionMatrix()
      delete cam.userData.magnify
      // The rig goes on from this very view, turning about a point ahead.
      const rig = get().controls as { target?: THREE.Vector3 } | null
      rig?.target
        ?.set(0, 0, -2)
        .applyQuaternion(cam.quaternion)
        .add(cam.position)
      el.style.cursor = ""
      view.held = false
      showWalk({ on: false, zoom: null })
      view.changed()
      markCameraMoving()
      invalidate()
    }
    // One walk, start to end.
  }, [gl, camera, view, get, invalidate])

  const onStir = useRef<() => void>(() => {})

  useFrame((state, delta) => {
    const cam = state.camera as THREE.PerspectiveCamera
    const m = me.current
    if (!view.held) return
    const reduced = prefersReducedMotion()
    // The first frame after a rest carries the whole rest as its length.
    const dt = m.moving ? Math.min(delta, MAX_DT) : 1 / 60
    const boxes = solidsRef.current

    const down = m.keys.has("KeyC")
    let eyeTo = down ? Math.min(EYE_CROUCHED, m.stand) : m.stand
    // Something overhead: down until there is room.
    if (eyeTo > m.eye + 1e-3 && !canRise(m.at, m.eye, eyeTo, boxes))
      eyeTo = m.eye
    m.eye += (eyeTo - m.eye) * ease(12, dt, reduced)
    if (Math.abs(eyeTo - m.eye) < 1e-3) m.eye = eyeTo

    let [dx, dz] = m.glide ? [0, 0] : walkDirection(m.keys, m.yaw)
    const run = m.keys.has("ShiftLeft") || m.keys.has("ShiftRight")
    const low = m.eye < EYE_STANDING - 0.3 && m.eye <= EYE_CROUCHED + 0.3
    const speed = down || low ? CROUCH_SPEED : run ? RUN_SPEED : WALK_SPEED
    dx *= speed
    dz *= speed
    const pull = ease(14, dt, reduced)
    m.vx += (dx - m.vx) * pull
    m.vz += (dz - m.vz) * pull
    if (Math.hypot(dx - m.vx, dz - m.vz) < 0.01) {
      m.vx = dx
      m.vz = dz
    }
    if (m.vx !== 0 || m.vz !== 0)
      m.at = walkStep(m.at, m.vx * dt, m.vz * dt, m.eye, boxes)

    m.zoom += (m.zoomTo - m.zoom) * ease(14, dt, reduced)
    if (Math.abs(m.zoomTo - m.zoom) < 0.004) m.zoom = m.zoomTo
    const base = baseFovOf(cam)
    const fov = zoomedFov(base, m.zoom)
    if (Math.abs(fov - cam.fov) > 1e-4) {
      cam.fov = fov
      cam.userData.magnify = m.zoom
      cam.updateProjectionMatrix()
      // Detail follows once the zoom has settled, as after a move.
      markCameraMoving()
    }
    showWalk({ on: true, zoom: m.zoom > 1.04 ? `${m.zoom.toFixed(1)}x` : null })

    _pos.set(m.at[0], m.eye, m.at[1])
    _turn.setFromEuler(_euler.set(m.pitch, m.yaw, 0, "YXZ"))
    const g = m.glide
    if (g) {
      g.t = Math.min(1, g.t + dt / GLIDE_S)
      const k = g.t * g.t * (3 - 2 * g.t)
      _pos.lerpVectors(g.pos, _pos, k)
      _turn.slerpQuaternions(g.turn, _turn.clone(), k)
      if (g.t >= 1) m.glide = null
    }
    const moved =
      cam.position.distanceToSquared(_pos) > 1e-10 ||
      Math.abs(cam.quaternion.dot(_turn)) < 1 - 1e-12
    cam.position.copy(_pos)
    cam.quaternion.copy(_turn)
    cam.updateMatrixWorld()
    // What the rig measures its near and far by.
    const rig = controls as { target?: THREE.Vector3 } | null
    rig?.target?.set(0, 0, -1).applyQuaternion(_turn).add(_pos)

    if (moved) {
      markCameraMoving()
      onStir.current()
    }
    m.moving =
      moved ||
      !!m.glide ||
      m.vx !== 0 ||
      m.vz !== 0 ||
      m.eye !== eyeTo ||
      m.zoom !== m.zoomTo
    // Against a wall the keys ask for a move that never comes: nothing to
    // draw until something changes.
    if (moved || m.glide || m.eye !== eyeTo || m.zoom !== m.zoomTo) invalidate()
    else if (m.vx !== dx || m.vz !== dz) invalidate()
  }, -1)

  return null
}

const _pos = new THREE.Vector3()
const _turn = new THREE.Quaternion()
const _euler = new THREE.Euler()

/** The lens without the zoom. */
const baseFovOf = (cam: THREE.PerspectiveCamera): number =>
  zoomedFov(cam.fov, 1 / ((cam.userData.magnify as number | undefined) ?? 1))

/** The cross in the middle of the view, and how far it is zoomed in. */
export function WalkOverlay({ className }: { className?: string }) {
  const { on, zoom } = useWalk()
  if (!on) return null
  return (
    <div
      aria-hidden
      data-walk-cross
      className={cn(
        "pointer-events-none absolute inset-0 grid place-items-center",
        className
      )}
    >
      <div className="relative size-3.5 opacity-80 mix-blend-difference">
        <span className="absolute top-1/2 left-0 h-px w-full -translate-y-1/2 bg-white" />
        <span className="absolute top-0 left-1/2 h-full w-px -translate-x-1/2 bg-white" />
      </div>
      {zoom && (
        <span className="absolute top-1/2 left-1/2 mt-4 -translate-x-1/2 rounded-md bg-popover/80 px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">
          {zoom}
        </span>
      )}
    </div>
  )
}
