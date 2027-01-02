import type { Vec3 } from "./camera-math"

/**
 * One 3D view's own state for moving around in it, shared by the camera rig
 * inside the canvas and what stands outside it: the menu at the mouse, the
 * toolbar and the Escape key. No React in it: the rig writes, the others
 * subscribe to what they show.
 */

/** What lies under a point of the screen. */
export interface ViewSpot {
  point: Vec3
  /** The way the surface there faces; null for none (or nothing there). */
  normal: Vec3 | null
  kind: "object" | "floor" | "free"
}

/** Where a menu at the mouse was asked for. */
export interface MenuSpot {
  x: number
  y: number
  spot: ViewSpot
}

/** What the camera can be asked for from outside the canvas. */
export interface NavApi {
  /** Fly to frame the box from the camera's current heading, raised
   * `elevation` radians (a pleasant three-quarter view by default). */
  frame: (min: Vec3, max: Vec3, elevation?: number) => void
  /** Fly back to the whole plan (`bounds`), or to the view it opened with. */
  fitAll: () => void
  /** The whole plan from straight above, or as it lies in 2D, seen from its
   * near edge. */
  fitFrom: (side: "top" | "front") => void
  /** Turn about this point from now on. Nothing moves. */
  setCentre: (point: Vec3) => void
  /** Forget the centre: a drag turns about what is under the pointer. */
  clearCentre: () => void
  /** Fly up close to a point, from where it is looked at now. */
  goTo: (spot: ViewSpot) => void
  /** Fly to stand square to the surface there. */
  lookAt: (spot: ViewSpot) => void
  /** Fly back to the view before the last jump. False when there is none. */
  back: () => boolean
  /** Where the middle of the view meets the room, else the middle itself. */
  ahead: () => Vec3
  /** Keep this view for `back`. */
  remember: () => void
  /** What is under a point of the screen (client coordinates). */
  spotAt: (x: number, y: number) => ViewSpot
}

export class ViewControl {
  nav: NavApi | null = null
  /** How many jumps "Back to the last view" can undo. */
  jumps = 0
  /** Where the pointer is over this view, or was last (client). */
  pointer: { x: number; y: number } | null = null
  over = false
  /** Opens the menu at the mouse; set by the menu. */
  openMenu: ((at: MenuSpot) => void) | null = null
  /** Lets go of everything marked; null while nothing is. */
  deselect: (() => void) | null = null
  /** Ends what holds the view right now - a drag on a handle, looking
   * through a camera - and nothing else: Escape's first step. */
  letGo: (() => void) | null = null
  /** What is marked has a card or panel, which needs the mouse. */
  card = false
  /** Where the last menu was asked for. */
  asked: MenuSpot | null = null
  private claimed = false
  /** One can walk in this view: a room. */
  canWalk = false
  /** Walking is asked for (WalkRig is mounted), and where from. */
  walking = false
  walkAt: Vec3 | null = null
  /** Somebody pointed at it, rather than the middle of the view. */
  walkPicked = false
  /** WalkRig has the camera; the rig stands still. */
  held = false

  /** Walk from a point, or from what the middle of the view shows. */
  startWalk(at: Vec3 | null = null) {
    if (!this.canWalk || this.walking) return
    this.walkPicked = at !== null
    this.walkAt = at ?? this.nav?.ahead() ?? null
    this.nav?.remember()
    this.walking = true
    this.changed()
  }
  /** The view stays where it is; the mode from before is back. */
  stopWalk() {
    if (!this.walking) return
    this.walking = false
    this.changed()
  }

  /**
   * A right-click (or the menu key) at a spot. What is there may have a menu
   * of its own, which the scene opens for the same press: it says so through
   * `claim`, so the view's menu waits until the press has been dealt with.
   */
  askMenu(at: MenuSpot) {
    this.asked = at
    this.claimed = false
    window.setTimeout(() => {
      if (!this.claimed) this.openMenu?.(at)
    })
  }
  /** The object under the press opens its own menu - or finds it has nothing
   * to offer (false), and the view's opens after all. */
  claim(opened: boolean | Promise<boolean>) {
    this.claimed = true
    void Promise.resolve(opened).then((yes) => {
      if (!yes && this.asked) this.openMenu?.(this.asked)
    })
  }

  private listeners = new Set<() => void>()
  private version = 0

  subscribe = (l: () => void) => {
    this.listeners.add(l)
    return () => {
      this.listeners.delete(l)
    }
  }
  getVersion = () => this.version
  changed() {
    this.version++
    for (const l of this.listeners) l()
  }
}
