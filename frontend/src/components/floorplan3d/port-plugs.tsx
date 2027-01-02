import {
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
} from "react"
import { useFrame, useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"

import { RackCablesOffContext, useCablesOff } from "@/lib/cables-off"
import type { CordEnd, CordEndStore, Vec3 } from "@/lib/cord-run"
import { fibreColor, recolourChannel } from "@/lib/fibre-colours"
import type { RecolourChannel } from "@/lib/fibre-colours"
import { parseAnchor } from "@/lib/model-assembly"
import {
  plugColours,
  plugsKey,
  plugUrls,
  receptacleNames,
} from "@/lib/port-plugs"
import type { CordCable, PortPlug } from "@/lib/port-plugs"

import { ShortCordsContext, useCordEnds } from "./cord-ends"
import { CordFadeContext, fadedMaterialOf } from "./cord-fade"
import { tailCut, trimTail } from "./cord-tail"
import { useDeviceModels } from "./device-model"
import type { ModelEntry } from "./device-model"
import { cableEntry } from "./inside-ports"
import { PartFrame } from "./part-motion"
import { atRest, partOf } from "./part-rig"
import { PLUG_RENDER_ORDER, usePlugOverlay } from "./plug-overlay"

/**
 * Parts seated in a device's ports (docs/dcim/model-packs.md → Accessory
 * types, export spec §13 v1.9): per port the server names (lib/port-plugs)
 * up to two stacked parts on the assembled model -
 *
 * - the **transceiver** at the port's `port:` anchor;
 * - the **cord** at the transceiver's `port:<connector>` empty (anchor ×
 *   that empty's transform in the transceiver), or at the port's anchor
 *   when the port has no transceiver (an RJ45 jack, an LC panel port, a
 *   power inlet) or the transceiver's model has no such empty. A cord
 *   waits for its transceiver's model, so it never jumps.
 *
 * A part is authored like the anchor - origin at the mating face, +Z out
 * along the cable, +Y up - so seating it is composing transforms. Parts
 * load through the device model cache (one download per part for the
 * whole room) and draw instanced: ONE InstancedMesh per mesh of a part for
 * every port that takes it. The recoloured materials (`CABLE`, `FIBRE`,
 * `LC_BODY`, lib/fibre-colours) are cloned once per source material in
 * white and take each port's colour as their instance colour.
 *
 * In the 3D room each cord's `cable` empty is published (cord-ends) so
 * the cable run starts there. Parts never take the pointer: the port
 * markers reach over them (port-pick).
 *
 * Ghosted (the Pluggables choice, or the Ports overlay), the parts draw
 * see-through and grey (ghostMaterialOf) without writing depth, so the
 * markers read through them - except the hovered or selected port's, which
 * stays solid. In a rack's own view a plug also fades with its cord
 * (cord-fade), its colours kept. Each port's part front is published to the markers
 * (plug-overlay), which then draw their wash on it, not at the cage mouth.
 */

/** A part's mesh with its matrix in the part's own frame. */
interface PartMesh {
  geometry: THREE.BufferGeometry
  material: THREE.Material | THREE.Material[]
  local: THREE.Matrix4
  recolour: boolean
  /** Which port colour it takes, or null to keep its own. */
  channel: RecolourChannel | null
}

/** The white clones of recoloured materials, per source material. Freed
 * with the source (a WeakMap): the model cache disposes the source. */
const whiteClones = new WeakMap<THREE.Material, THREE.Material>()

function whiteOf(mat: THREE.Material): THREE.Material {
  let w = whiteClones.get(mat)
  if (!w) {
    w = mat.clone()
    if ("color" in w && w.color instanceof THREE.Color) w.color.set("#ffffff")
    whiteClones.set(mat, w)
  }
  return w
}

const channelOf = (m: THREE.Material) => recolourChannel(m.name)

/** A ghosted cable's opacity. */
export const GHOST_OPACITY = 0.25
/** A ghosted plug's, and how much of its colour it keeps: enough to see it on
 * a black panel, where a fainter one is gone. */
export const PLUG_GHOST_OPACITY = 0.45
const GHOST_SATURATION = 0.4

/** `c` greyed toward its own luminance, in place: a ghost keeps a hint of
 * its colour, never enough to fight the overlay's. */
export function ghostColour(c: THREE.Color): THREE.Color {
  const l = 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b
  c.r = l + (c.r - l) * GHOST_SATURATION
  c.g = l + (c.g - l) * GHOST_SATURATION
  c.b = l + (c.b - l) * GHOST_SATURATION
  return c
}

/** The ghosted clones, per source material (freed with it, a WeakMap). */
const ghostClones = new WeakMap<THREE.Material, THREE.Material>()

/**
 * `mat`'s ghost: see-through at PLUG_GHOST_OPACITY, greyed, writing no depth,
 * so what stands behind it (a port's wash) shows through and it never
 * hides another ghost. Transparent, it draws after the viewer's AO pass,
 * never through it (viewer-look). One clone per source material.
 */
export function ghostMaterialOf(mat: THREE.Material): THREE.Material {
  let g = ghostClones.get(mat)
  if (!g) {
    g = mat.clone()
    g.transparent = true
    g.opacity = mat.opacity * PLUG_GHOST_OPACITY
    g.depthWrite = false
    if ("color" in g && g.color instanceof THREE.Color) ghostColour(g.color)
    if ("emissive" in g && g.emissive instanceof THREE.Color)
      ghostColour(g.emissive)
    ghostClones.set(mat, g)
  }
  return g
}

function ghostOf(
  m: THREE.Material | THREE.Material[]
): THREE.Material | THREE.Material[] {
  return Array.isArray(m) ? m.map(ghostMaterialOf) : ghostMaterialOf(m)
}

/** The meshes of a loaded part, each with its matrix in the part's frame.
 * `cut`, given, takes the cord's tail in to there (cord-tail). */
export function partMeshes(
  scene: THREE.Object3D,
  cut: number | null = null
): PartMesh[] {
  scene.updateMatrixWorld(true)
  const inv = new THREE.Matrix4().copy(scene.matrixWorld).invert()
  const out: PartMesh[] = []
  scene.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return
    const mats = Array.isArray(o.material) ? o.material : [o.material]
    const channel = mats.map(channelOf).find((c) => c !== null) ?? null
    const local = new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld)
    out.push({
      geometry:
        cut != null && (channel === "cable" || channel === "fibre")
          ? trimTail(o.geometry, local, cut)
          : o.geometry,
      material: channel
        ? Array.isArray(o.material)
          ? o.material.map((m) => (channelOf(m) ? whiteOf(m) : m))
          : whiteOf(o.material)
        : o.material,
      local,
      recolour: channel !== null,
      channel,
    })
  })
  return out
}

/** Each plug's anchor matrix in `root`'s frame, or null where the model
 * has no such anchor: the chassis' `port:` nodes outside any posed part,
 * a module's inside the part posed at its bay (model-assembly tags the
 * part's root `danbyteBay`; its names have `{module}` resolved). */
/**
 * An exported empty's frame turned into a part's frame. Blender's glTF
 * exporter gives every empty (camera, light) its Y-up correction: the
 * arrow a `port:` or `cable` empty points along in Blender (its local +Z)
 * comes out as the node's local +Y, and Blender's up as its local -Z.
 * Parts are modelled +Z out of the port, +Y up (spec §13), so a part
 * seated on an empty takes the empty's matrix times this.
 */
export const EMPTY_TO_PART = new THREE.Matrix4().makeRotationX(-Math.PI / 2)

/** `m` (an empty's matrix) as the frame a part on it takes. */
function partFrame(m: THREE.Matrix4): THREE.Matrix4 {
  return m.multiply(EMPTY_TO_PART)
}

export function anchorMatrices(
  root: THREE.Object3D,
  plugs: readonly Pick<PortPlug, "port" | "bay">[]
): (THREE.Matrix4 | null)[] {
  return portAnchors(root, plugs).map((a) => a?.matrix ?? null)
}

/** The anchors with the part each sits in, when that part can move; the
 * matrices are the closed model's (part-rig). */
export function portAnchors(
  root: THREE.Object3D,
  plugs: readonly Pick<PortPlug, "port" | "bay">[]
): ({ matrix: THREE.Matrix4; part: string | null } | null)[] {
  return atRest(root, () => anchorsOf(root, plugs))
}

function anchorsOf(
  root: THREE.Object3D,
  plugs: readonly Pick<PortPlug, "port" | "bay">[]
): ({ matrix: THREE.Matrix4; part: string | null } | null)[] {
  const byBay = new Map<string | null, Map<string, THREE.Object3D>>()
  const walk = (o: THREE.Object3D, bay: string | null) => {
    const here =
      typeof o.userData.danbyteBay === "string" ? o.userData.danbyteBay : bay
    const n = o.userData.gltfName
    if (typeof n === "string") {
      const a = parseAnchor(n)
      if (a?.kind === "port") {
        let m = byBay.get(here)
        if (!m) byBay.set(here, (m = new Map()))
        if (!m.has(a.name)) m.set(a.name, o)
      }
    }
    o.children.forEach((c) => walk(c, here))
  }
  walk(root, null)
  root.updateMatrixWorld(true)
  const inv = new THREE.Matrix4().copy(root.matrixWorld).invert()
  return plugs.map((p) => {
    const node = byBay.get(p.bay ?? null)?.get(p.port)
    return node
      ? {
          matrix: partFrame(
            new THREE.Matrix4().multiplyMatrices(inv, node.matrixWorld)
          ),
          part: partOf(node),
        }
      : null
  })
}

/** A node of a part's own model, as a matrix in the part's frame. */
function nodeMatrix(scene: THREE.Object3D, node: THREE.Object3D) {
  scene.updateMatrixWorld(true)
  return new THREE.Matrix4()
    .copy(scene.matrixWorld)
    .invert()
    .multiply(node.matrixWorld)
}

const receptacles = new WeakMap<THREE.Object3D, Map<string, THREE.Object3D>>()

/**
 * Where a transceiver takes its cord: its `port:<connector>` empty for the
 * first of `names` it has (lib/port-plugs receptacleNames), else its one
 * `port:` empty when it has only one; as a matrix in the transceiver's
 * frame, or null (the cord then sits at the cage's anchor).
 */
export function receptacleMatrix(
  scene: THREE.Object3D,
  names: readonly string[]
): THREE.Matrix4 | null {
  let ports = receptacles.get(scene)
  if (!ports) {
    ports = new Map()
    const found = ports
    scene.traverse((o) => {
      const a = parseAnchor(
        typeof o.userData.gltfName === "string" ? o.userData.gltfName : null
      )
      if (a?.kind === "port" && !found.has(a.name.toLowerCase()))
        found.set(a.name.toLowerCase(), o)
    })
    receptacles.set(scene, found)
  }
  for (const n of names) {
    const node = ports.get(n)
    if (node) return partFrame(nodeMatrix(scene, node))
  }
  if (ports.size === 1)
    return partFrame(nodeMatrix(scene, [...ports.values()][0]))
  return null
}

/** A cord's `cable` empty (Blender may suffix a copy `cable.001`). */
export const CABLE_NODE = /^cable(\.\d+)?$/i

const cableNodes = new WeakMap<THREE.Object3D, THREE.Object3D | null>()

/** A cord's `cable` empty as a matrix in the cord's frame, or null. */
export function cableEmptyMatrix(scene: THREE.Object3D): THREE.Matrix4 | null {
  let node = cableNodes.get(scene)
  if (node === undefined) {
    node = null
    scene.traverse((o) => {
      const n =
        typeof o.userData.gltfName === "string" ? o.userData.gltfName : o.name
      if (!node && CABLE_NODE.test(n)) node = o
    })
    cableNodes.set(scene, node)
  }
  return node ? partFrame(nodeMatrix(scene, node)) : null
}

/** Where a cord part's tail is taken in to, or null (cord-tail). */
function cordCut(
  scene: THREE.Object3D,
  cable: CordCable | null
): number | null {
  const empty = cableEmptyMatrix(scene)
  return empty ? tailCut(scene, empty, cable) : null
}

/** One part drawn at one port. */
export interface Seat {
  url: string
  /** The part's frame in the assembled root's. */
  matrix: THREE.Matrix4
  colours: Record<RecolourChannel, string>
  plug: PortPlug
  role: "transceiver" | "cord"
}

/** A loaded part's scene; undefined while it loads, null when it failed. */
export type SceneOf = (url: string) => THREE.Object3D | null | undefined

/**
 * Every part to draw, with its frame in the root's: each transceiver at
 * its anchor, each cord at its transceiver's receptacle (anchor ×
 * receptacle) - or at the anchor without a transceiver, or when the
 * transceiver's model failed or lacks the empty. A cord whose transceiver
 * is still loading waits. `anchors` lines up with `plugs` (anchorMatrices;
 * a null anchor seats nothing).
 */
export function seatParts(
  plugs: readonly PortPlug[],
  anchors: readonly (THREE.Matrix4 | null)[],
  sceneOf: SceneOf
): Seat[] {
  const out: Seat[] = []
  plugs.forEach((p, i) => {
    const anchor = anchors[i]
    if (!anchor) return
    const colours = plugColours(p)
    const t = p.transceiver_part
    if (t)
      out.push({
        url: t.url,
        matrix: anchor,
        colours,
        plug: p,
        role: "transceiver",
      })
    const c = p.cord_part
    if (!c) return
    let base = anchor
    if (t) {
      const ts = sceneOf(t.url)
      if (ts === undefined) return
      const rec = ts ? receptacleMatrix(ts, receptacleNames(p)) : null
      if (rec) base = new THREE.Matrix4().multiplyMatrices(anchor, rec)
    }
    out.push({ url: c.url, matrix: base, colours, plug: p, role: "cord" })
  })
  return out
}

/** A loaded part's own box; null while it loads or when it failed. */
export type BoxOf = (url: string) => THREE.Box3 | null

const _o = new THREE.Vector3()
const _f = new THREE.Vector3()
const _out = new THREE.Vector3()

/**
 * How far each port's parts stand out of its opening, in the root's frame
 * along the anchor's out axis, by the port's name: a transceiver's nose
 * (its box's furthest +Z), a cord's mating face (its origin), the further
 * of the two. A port whose parts stay inside the opening is left out.
 */
export function partFronts(
  plugs: readonly PortPlug[],
  anchors: readonly (THREE.Matrix4 | null)[],
  seats: readonly Seat[],
  boxOf: BoxOf
): Map<string, number> {
  const anchorOf = new Map<PortPlug, THREE.Matrix4>()
  plugs.forEach((p, i) => {
    const a = anchors[i]
    if (a) anchorOf.set(p, a)
  })
  const out = new Map<string, number>()
  for (const s of seats) {
    const a = anchorOf.get(s.plug)
    if (!a) continue
    let z = 0
    if (s.role === "transceiver") {
      const box = boxOf(s.url)
      if (!box || box.isEmpty()) continue
      z = box.max.z
    }
    _f.set(0, 0, z).applyMatrix4(s.matrix)
    _o.setFromMatrixPosition(a)
    a.extractBasis(_x, _y, _out)
    if (_out.lengthSq() < 1e-18) continue
    const d = _f.sub(_o).dot(_out.normalize())
    if (d > 1e-6) out.set(s.plug.name, Math.max(out.get(s.plug.name) ?? 0, d))
  }
  return out
}

const _p = new THREE.Vector3()
const _x = new THREE.Vector3()
const _y = new THREE.Vector3()
const _z = new THREE.Vector3()

/** A cord's `cable` empty in `world`'s frame (the room), for its run. */
export function cordEndOf(
  world: THREE.Matrix4,
  seat: THREE.Matrix4,
  cableLocal: THREE.Matrix4,
  cable: CordCable | null
): CordEnd {
  const m = new THREE.Matrix4()
    .multiplyMatrices(world, seat)
    .multiply(cableLocal)
  m.extractBasis(_x, _y, _z)
  _p.setFromMatrixPosition(m)
  const scale = _x.length()
  const v = (a: THREE.Vector3): Vec3 => {
    const n = a.clone().normalize()
    return [n.x, n.y, n.z]
  }
  return { at: [_p.x, _p.y, _p.z], x: v(_x), y: v(_y), z: v(_z), scale, cable }
}

const _m = new THREE.Matrix4()
const _c = new THREE.Color()
const IDENTITY = new THREE.Matrix4()

/** How a port's parts are drawn: `ghost` see-through and grey, `faded` as
 * see-through as their cord. */
type PlugLook = "solid" | "ghost" | "faded"

const NO_PORTS: ReadonlySet<string> = new Set()
const noSubscribe = () => () => {}
const noPorts = () => ""

/** One part at many ports, instanced. */
function PartInstances({
  entry,
  seats,
  look,
  short = false,
  onPort,
}: {
  entry: ModelEntry
  seats: readonly Seat[]
  look: PlugLook
  /** End a cord just past its boot (cord-tail). */
  short?: boolean
  onPort?: PortPick
}) {
  const invalidate = useThree((s) => s.invalidate)
  const ghost = look === "ghost"
  const fade = useContext(CordFadeContext)
  const cable = seats[0]?.plug.cord_part?.cable ?? null
  const cord = seats[0]?.role === "cord"
  const meshes = useMemo(
    () =>
      partMeshes(
        entry.scene!,
        short && cord ? cordCut(entry.scene!, cable) : null
      ),
    [entry.scene, short, cord, cable]
  )
  const count = seats.length
  const instanced = useMemo(
    () =>
      meshes.map((pm) => {
        const im = new THREE.InstancedMesh(
          pm.geometry,
          ghost
            ? ghostOf(pm.material)
            : look === "faded"
              ? Array.isArray(pm.material)
                ? pm.material.map(fadedMaterialOf)
                : fadedMaterialOf(pm.material)
              : pm.material,
          count
        )
        // Pickable only where a port's head picks something (stack cables):
        // the many plugs of a patched switch stay out of the raycast.
        if (!onPort) im.raycast = () => {}
        im.castShadow = false
        im.receiveShadow = look === "solid"
        im.renderOrder = PLUG_RENDER_ORDER
        return im
      }),
    [meshes, count, look, !!onPort]
  )
  useFrame(() => {
    if (look !== "faded" || !fade) return
    for (const im of instanced)
      for (const m of [im.material].flat()) m.opacity = fade.level
  })
  useLayoutEffect(
    () => () => instanced.forEach((im) => im.dispose()),
    [instanced]
  )
  useLayoutEffect(() => {
    instanced.forEach((im, k) => {
      const channel = meshes[k].channel
      seats.forEach((s, i) => {
        im.setMatrixAt(i, _m.multiplyMatrices(s.matrix, meshes[k].local))
        if (channel) {
          _c.set(s.colours[channel])
          im.setColorAt(i, ghost ? ghostColour(_c) : _c)
        }
      })
      im.instanceMatrix.needsUpdate = true
      if (im.instanceColor) im.instanceColor.needsUpdate = true
      im.computeBoundingSphere()
    })
    invalidate()
  }, [instanced, meshes, seats, ghost, invalidate])
  return (
    <>
      {instanced.map((im) => (
        <primitive
          key={im.uuid}
          object={im}
          {...(onPort && {
            onPointerOver: (e: ThreeEvent<PointerEvent>) => {
              const s = e.instanceId != null ? seats[e.instanceId] : null
              if (!s) return
              e.stopPropagation()
              document.body.style.cursor = "pointer"
              onPort.hover(s.plug.name)
            },
            onPointerOut: () => {
              document.body.style.cursor = ""
              onPort.hover(null)
            },
            onClick: (e: ThreeEvent<MouseEvent>) => {
              const s = e.instanceId != null ? seats[e.instanceId] : null
              if (!s || !onPort.pick(s.plug.name)) return
              e.stopPropagation()
            },
          })}
        />
      ))}
    </>
  )
}

/**
 * The parts of one placed model, in its assembled root's frame (mounted
 * beside the root, as PlacedModel's overlay is). Draws nothing until a
 * part has loaded; a port whose anchor the model lacks is left out. With
 * `deviceId`, in the 3D room, it publishes where its cords' cables start.
 * `ghost` draws them see-through but the hovered or selected port's; their
 * fronts go to the device's markers (plug-overlay) scaled by `scale`, the
 * root's size in the markers' frame.
 */
/** What hovering and clicking a head does: preview and pick the cable at
 * its port (`pick` true when the port has one). */
export interface PortPick {
  hover: (port: string | null) => void
  pick: (port: string) => boolean
}

/** A cord end before it is placed in the room (`cordEndOf`). */
interface PublishedCord {
  name: string
  seat: THREE.Matrix4
  local: THREE.Matrix4
  cable: CordCable | null
  color?: string
  bare: boolean
}

export function PortPlugs({
  root,
  plugs,
  deviceId,
  ghost = false,
  scale = 1,
  ends,
  anchorEnds = false,
  fronts: publishFronts = true,
  frame,
  onPort,
  hidden = false,
  inside = NO_PORTS,
  back,
}: {
  root: THREE.Object3D
  plugs: readonly PortPlug[]
  deviceId?: string
  ghost?: boolean
  scale?: number
  /** Where the cord ends go instead of the room's (cord-ends): a stack
   * cable's (stack-scene). Null publishes none. */
  ends?: CordEndStore | null
  /** Also publish the port's own anchor as the end of a plug whose cord
   * is not drawn, so a run reaches the port (stack cables). */
  anchorEnds?: boolean
  /** Publish the part fronts to the device's markers (plug-overlay). */
  fronts?: boolean
  /** What places `root` in the room, when `root` itself is not drawn - an
   * instanced model's shared copy (rack-model-draw): an empty standing
   * where the root would. Defaults to `root`. */
  frame?: THREE.Object3D | null
  /** Heads that pick their port's cable (stack cables). */
  onPort?: PortPick
  /** The pluggables are hidden: draw nothing, and publish each port's
   * own anchor (`bare`) so a cable way still starts at its port. */
  hidden?: boolean
  /** The ports inside the model's body (inside-ports), by their anchor:
   * nothing is drawn in them, and their cables leave where the body lets
   * them out, `back` first. */
  inside?: ReadonlySet<string>
  back?: THREE.Vector3
}) {
  const plugOverlay = usePlugOverlay()
  // Stack cables (`ends` given) keep their tails: their run starts there.
  const short = useContext(ShortCordsContext) && ends === undefined
  const overlay = publishFronts && !hidden ? plugOverlay : null
  const key = plugsKey({ plugs: [...plugs] })
  // Keyed on the values: a poll with the same plugs keeps the draws.
  // `key` stands for `plugs`.
  const list = useMemo(() => [...plugs], [key])
  const placed = useMemo(() => portAnchors(root, list), [root, list])
  const anchors = useMemo(() => placed.map((a) => a?.matrix ?? null), [placed])
  // What sits in a part that moves goes along with it (part-motion).
  const partFor = useMemo(
    () => new Map(list.map((p, i) => [p, placed[i]?.part ?? null])),
    [list, placed]
  )
  // What is drawn: a port inside the body has its plug in there with it.
  const shown = useMemo(
    () => list.filter((p) => p.bay || !inside.has(p.port)),
    [list, inside]
  )
  const shownAt = useMemo(
    () => shown.map((p) => anchors[list.indexOf(p)]),
    [shown, list, anchors]
  )
  const backKey = back?.toArray().join() ?? ""
  const entriesIn = useMemo(
    () =>
      list.flatMap((p) => {
        if (shown.includes(p) || !back) return []
        const seat = cableEntry(root, p.port, back)
        return seat ? [{ plug: p, seat }] : []
      }),
    // `backKey` stands for `back`.
    [list, shown, root, backKey]
  )
  // Hidden, no part loads: only the anchors are published.
  const urls = useMemo(() => (hidden ? [] : plugUrls(shown)), [shown, hidden])
  const entries = useDeviceModels(urls)
  const readyKey = urls
    .map((u) => {
      const e = entries.get(u)
      return `${u}:${e?.status ?? ""}:${e?.scene?.uuid ?? ""}`
    })
    .join("\u0000")
  const sceneOf = (url: string) => {
    const e = entries.get(url)
    if (!e || e.status === "loading") return undefined
    return e.status === "ready" ? e.scene : null
  }
  const seats = useMemo(
    () => seatParts(shown, shownAt, sceneOf),
    // `readyKey` stands for `entries`.
    [shown, shownAt, readyKey]
  )
  // With the cables off only what stays in a port without one is drawn; the
  // cords still say where they start, for a traced cable.
  const allOff = useCablesOff()
  const rackOff = useContext(RackCablesOffContext)
  const cablesOff = allOff || (rackOff && ends === undefined)
  const drawnSeats = useMemo(
    () => (cablesOff ? seats.filter((s) => s.role !== "cord") : seats),
    [seats, cablesOff]
  )
  // In a rack's own view: the ports whose cord is faded.
  const fade = useContext(CordFadeContext)
  const fadedKey = useSyncExternalStore(
    fade?.subscribe ?? noSubscribe,
    fade && deviceId && ends === undefined
      ? () => fade.ports(deviceId)
      : noPorts,
    noPorts
  )
  // Ghosted, the hovered and selected ports' parts stay solid: one
  // instanced draw per part and look.
  const solid = ghost ? overlay?.solid : undefined
  const solidKey = solid ? [...solid].join("\u0000") : ""
  const groups = useMemo(() => {
    const out = new Map<
      string,
      { url: string; look: PlugLook; part: string | null; at: Seat[] }
    >()
    const faded = new Set(fadedKey ? fadedKey.split("\u0000") : [])
    for (const s of drawnSeats) {
      const look: PlugLook = ghost
        ? solid?.has(s.plug.name)
          ? "solid"
          : "ghost"
        : faded.has(s.plug.name)
          ? "faded"
          : "solid"
      const part = partFor.get(s.plug) ?? null
      const k = `${look}\u0001${s.url}${part ? `\u0001${part}` : ""}`
      const e = out.get(k)
      if (e) e.at.push(s)
      else out.set(k, { url: s.url, look, part, at: [s] })
    }
    return [...out.entries()]
    // `solidKey` stands for `solid`.
  }, [drawnSeats, partFor, ghost, solidKey, fadedKey])

  // Each port's part front, for the markers' washes.
  const fronts = useMemo(() => {
    const raw = partFronts(list, anchors, drawnSeats, (url) => {
      const e = entries.get(url)
      return e?.status === "ready" ? e.box : null
    })
    for (const [k, v] of raw) raw.set(k, v * scale)
    return raw
    // `readyKey` stands for `entries`.
  }, [list, anchors, drawnSeats, readyKey, scale])
  useEffect(() => {
    overlay?.setFronts(fronts, ghost)
  }, [overlay, fronts, ghost])
  useEffect(() => {
    if (!overlay) return
    return () => overlay.setFronts(new Map(), false)
  }, [overlay])

  // Where each cord's cable starts, in the room's frame: re-published when
  // the cords or the model's place change.
  const roomEnds = useCordEnds()
  const store = ends !== undefined ? ends : roomEnds
  const cords = useMemo((): PublishedCord[] => {
    // A port inside: its cable from where it comes out of the body.
    const within = entriesIn.map(({ plug, seat }): PublishedCord => ({
      name: plug.name,
      seat,
      local: IDENTITY,
      cable: null,
      color: fibreColor(plug.color, plug.cable_type),
      bare: true,
    }))
    if (hidden)
      return within.concat(
        shown.flatMap((p, i) => {
          const seat = shownAt[i]
          return seat
            ? [{ name: p.name, seat, local: IDENTITY, cable: null, bare: true }]
            : []
        })
      )
    const out = within.concat(
      seats.flatMap((s): PublishedCord[] => {
        if (s.role !== "cord") return []
        const sc = sceneOf(s.url)
        const local = sc ? cableEmptyMatrix(sc) : null
        const cut =
          short && sc ? cordCut(sc, s.plug.cord_part?.cable ?? null) : null
        if (local && cut != null) local.elements[14] = cut
        return local
          ? [
              {
                name: s.plug.name,
                seat: s.matrix,
                local,
                cable: s.plug.cord_part?.cable ?? null,
                // The cord's jacket as drawn: a fibre grade's colour, else
                // the cable's (lib/fibre-colours, as runColor).
                color: fibreColor(s.plug.color, s.plug.cable_type),
                bare: false,
              },
            ]
          : []
      })
    )
    if (anchorEnds) {
      const have = new Set(out.map((c) => c.name))
      shown.forEach((p, i) => {
        const a = shownAt[i]
        if (!a || have.has(p.name)) return
        // A head still loading: its end comes when it lands.
        if (p.cord_part && sceneOf(p.cord_part.url) === undefined) return
        out.push({
          name: p.name,
          seat: a,
          local: IDENTITY,
          cable: null,
          bare: true,
        })
      })
    }
    return out
    // `readyKey` stands for `entries`.
  }, [seats, readyKey, anchorEnds, shown, shownAt, entriesIn, hidden, short])
  const last = useRef<{ cords: typeof cords; world: number[] } | null>(null)
  useFrame(() => {
    if (!store || !deviceId) return
    const at = frame ?? root
    at.updateWorldMatrix(true, false)
    const world = at.matrixWorld.elements
    const prev = last.current
    if (
      prev &&
      prev.cords === cords &&
      prev.world.every((v, i) => Math.abs(v - world[i]) < 1e-7)
    )
      return
    last.current = { cords, world: [...world] }
    const published = new Map<string, CordEnd>()
    for (const c of cords)
      published.set(c.name, {
        ...cordEndOf(at.matrixWorld, c.seat, c.local, c.cable),
        color: c.color,
        bare: c.bare,
      })
    store.setDevice(deviceId, published)
  })
  useEffect(() => {
    if (!store || !deviceId) return
    return () => {
      last.current = null
      store.setDevice(deviceId, null)
    }
  }, [store, deviceId])

  return (
    <>
      {groups.map(([gk, g]) => {
        const e = entries.get(g.url)
        if (e?.status !== "ready" || !e.scene) return null
        return (
          <PartFrame key={gk} part={g.part}>
            <PartInstances
              entry={e}
              seats={g.at}
              look={g.look}
              short={short}
              onPort={onPort}
            />
          </PartFrame>
        )
      })}
    </>
  )
}
