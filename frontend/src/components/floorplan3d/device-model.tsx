import { useEffect, useLayoutEffect, useMemo, useState } from "react"
import type { ReactNode } from "react"
import { useThree } from "@react-three/fiber"
import * as THREE from "three"
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js"
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js"

import type { CameraAim, ModelBay, ModelEmptyMode } from "@/lib/api"
import { ledsKey, prefersReducedMotion } from "@/lib/led-state"
import type { DeviceLeds } from "@/lib/led-state"
import { coversKey } from "@/lib/port-covers"
import type { PluggablesMode } from "@/lib/pluggables-pref"
import { useDrawnStacksMode } from "@/lib/cables-off"

import { disposeSerials, isBayLabel, upInModel } from "./bay-label"
import { readEmbedded } from "./read-embedded"
import { glbBudgetError } from "./glb-budget"
import { turnJoints } from "./joints"
import { applyLeds, findLeds, useLedBlink } from "./led-binding"
import { anchorNames, assembleModel } from "./model-assembly"
import {
  buildGeneratedModel,
  isGeneratedDoc,
  markShared,
} from "./model-generated"
import type { GeneratedModelDoc } from "./model-generated"
import { applyPortCovers, findPortCovers } from "./port-covers"
import { useMotionState, usePartMotion } from "./part-motion"
import { keepClips } from "./part-rig"
import { insidePorts } from "./inside-ports"
import { usePlugOverlay } from "./plug-overlay"
import { PortPlugs } from "./port-plugs"
import { useStackScene } from "./stack-scene"
import { modelRotation, modelScale } from "./world"
import type { SceneModel } from "./world"

/**
 * Uploaded device models (binary glTF) in the room - and generated ones
 * (#544), whose URL answers their layout as JSON (model-generated).
 *
 * One download and one parse per URL, shared by every device that wears it:
 * each placed device draws a `clone(true)`, which copies the node tree but
 * shares geometry and materials. Entries are reference-counted and freed -
 * geometry, materials and textures - a short while after the last device
 * using one unmounts, so walking in and out of a hall doesn't reload them.
 *
 * The loader has meshopt's bundled decoder and nothing else: no Draco or
 * KTX2 decoder path, so nothing is fetched beyond the model itself (the
 * server refuses files that would need one).
 *
 * Each node keeps its exact glTF name in `userData.gltfName`, read from the
 * parser's associations: three rewrites `object.name` (`bay:FAN 1` becomes
 * `bayFAN_1`), and modular models are put together by those names
 * (model-assembly).
 */

/** A model this big draws as its bounding box - more triangles than the
 * whole of a well-filled hall. */
export const MODEL_TRIANGLE_LIMIT = 500_000
/** Every model in the room together on a weak GPU (software renderer, low
 * memory); past this, the rest draw as far copies or boxes. */
export const SCENE_TRIANGLE_BUDGET = 2_000_000
/** The same on a capable GPU: room for a well-filled rack and its
 * neighbours in full detail. */
export const SCENE_TRIANGLE_BUDGET_FULL = 6_000_000
/** `localStorage` override: "low" or "high" (or a triangle count). */
export const SCENE_BUDGET_KEY = "danbyte:model-budget"

const SOFTWARE_GPU =
  /swiftshader|llvmpipe|softpipe|software|basic render driver|mesa offscreen/i

/** The scene budget for this GPU, worked out once: a probe WebGL 2 context
 * names the renderer. Software renderers and devices under 4 GB keep the
 * low budget. */
export function budgetFor(
  renderer: string | null,
  deviceMemoryGb?: number,
  override?: string | null
): number {
  if (override === "low") return SCENE_TRIANGLE_BUDGET
  if (override === "high") return SCENE_TRIANGLE_BUDGET_FULL
  const n = Number(override)
  if (override && Number.isFinite(n) && n > 0) return n
  if (renderer === null || SOFTWARE_GPU.test(renderer))
    return SCENE_TRIANGLE_BUDGET
  if (deviceMemoryGb !== undefined && deviceMemoryGb < 4)
    return SCENE_TRIANGLE_BUDGET
  return SCENE_TRIANGLE_BUDGET_FULL
}

let sceneBudget: number | null = null
export function sceneTriangleBudget(): number {
  if (sceneBudget !== null) return sceneBudget
  let override: string | null = null
  try {
    override = localStorage.getItem(SCENE_BUDGET_KEY)
  } catch {
    // No storage: decide from the GPU.
  }
  let renderer: string | null = null
  try {
    const ctx = document.createElement("canvas").getContext("webgl2")
    if (ctx) {
      const info = ctx.getExtension("WEBGL_debug_renderer_info")
      renderer = info
        ? String(ctx.getParameter(info.UNMASKED_RENDERER_WEBGL) ?? "")
        : ""
      ctx.getExtension("WEBGL_lose_context")?.loseContext()
    }
  } catch {
    renderer = null
  }
  const mem = (navigator as { deviceMemory?: number }).deviceMemory
  sceneBudget = budgetFor(renderer, mem, override)
  return sceneBudget
}

/** How long an unused model stays parsed before it is freed (ms). */
const RELEASE_AFTER_MS = 30_000

export interface ModelEntry {
  status: "loading" | "ready" | "error"
  scene: THREE.Group | null
  /** Its triangles, once loaded. */
  triangles: number
  /** Its own bounding box, as authored - without loose brackets. */
  box: THREE.Box3 | null
  /** Its loose rack brackets' box, if it has them (`LOOSE_EARS`). */
  earsBox?: THREE.Box3 | null
  /** The bays and covers it names (`bay:` / `empty:` nodes). */
  anchors: { bays: string[]; empties: string[] }
}

/** The node of a desktop box's loose rack brackets (api.model_anchors):
 * hidden in every model, shown where a rack holds the device by them, and
 * no part of its size. */
const LOOSE_EARS = "Rack_Ears_Loose"

const looseEars = (root: THREE.Object3D) => root.getObjectByName(LOOSE_EARS)

/** Show a copy's loose brackets. */
export function showLooseEars(root: THREE.Object3D) {
  const ears = looseEars(root)
  if (ears) ears.visible = true
}

/** A loaded model's box without its loose brackets, and theirs; hides
 * them. */
export function measureModel(scene: THREE.Object3D): {
  box: THREE.Box3
  earsBox: THREE.Box3 | null
} {
  const ears = looseEars(scene)
  if (!ears?.parent)
    return { box: new THREE.Box3().setFromObject(scene), earsBox: null }
  const parent = ears.parent
  scene.updateMatrixWorld(true)
  const earsBox = new THREE.Box3().setFromObject(ears)
  parent.remove(ears)
  const box = new THREE.Box3().setFromObject(scene)
  parent.add(ears)
  ears.visible = false
  return { box, earsBox }
}

const NO_ANCHORS = { bays: [] as string[], empties: [] as string[] }

/** Tag every node with its glTF name (`userData.gltfName`). */
function keepNodeNames(gltf: {
  parser: {
    json: { nodes?: { name?: string }[] }
    associations: Map<unknown, { nodes?: number } | undefined>
  }
}) {
  const nodes = gltf.parser.json.nodes ?? []
  gltf.parser.associations.forEach((ref, obj) => {
    if (!(obj instanceof THREE.Object3D) || ref?.nodes === undefined) return
    const name = nodes[ref.nodes]?.name
    if (typeof name === "string") obj.userData.gltfName = name
  })
}

interface CacheSlot {
  entry: ModelEntry
  refs: number
  listeners: Set<() => void>
  timer: ReturnType<typeof setTimeout> | null
}

const cache = new Map<string, CacheSlot>()

/** Whether a model or a part is still on its way. */
export function modelsLoading(): boolean {
  for (const slot of cache.values())
    if (slot.entry.status === "loading") return true
  return false
}

function countTriangles(obj: THREE.Object3D): number {
  let n = 0
  obj.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return
    const m = o
    const g = m.geometry
    n += (g.index ? g.index.count : g.getAttribute("position").count) / 3
  })
  return Math.round(n)
}

function disposeScene(obj: THREE.Object3D) {
  obj.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return
    const m = o
    // A port part's geometry and materials are every generated model's.
    if (!m.geometry.userData.danbyteShared) m.geometry.dispose()
    for (const mat of Array.isArray(m.material) ? m.material : [m.material]) {
      if (mat.userData.danbyteShared) continue
      for (const v of Object.values(mat)) {
        if (v instanceof THREE.Texture) v.dispose()
      }
      mat.dispose()
    }
  })
}

/**
 * A binary glTF parsed as the room uses it: meshopt and quantized
 * attributes decoded, every node tagged with its glTF name. A pack's baked
 * ambient occlusion (`occlusionTexture` on TEXCOORD_1, export spec v1.8)
 * comes out as the material's `aoMap` on UV channel 1 and the geometry's
 * `uv1`; the assembly, LED, cover and instancing paths share both.
 */
export async function parseModel(buf: ArrayBuffer): Promise<THREE.Group> {
  // Refuse before three allocates what the JSON declares (#556).
  const why = glbBudgetError(buf)
  if (why) throw new Error(why)
  const loader = readEmbedded(new GLTFLoader())
  loader.setMeshoptDecoder(MeshoptDecoder)
  const gltf = await loader.parseAsync(buf, "")
  keepNodeNames(gltf)
  const scene = gltf.scene
  keepClips(scene, gltf.animations)
  smoothCutouts(scene)
  scene.updateMatrixWorld(true)
  return scene
}

/**
 * Alpha-masked (cut-out) materials - a perforated door, a brush strip -
 * drawn with alpha to coverage. With a plain alpha test, the texture's
 * smaller mip levels average holes and metal together; once that average
 * falls under the cut-off the whole far side of a door vanished, along a
 * line that moved with the camera. Coverage smooths the edges, and three
 * sharpens it around the cut-off, so the cut-off itself comes down to
 * `CUTOUT_ALPHA_TEST`: a perforated sheet averages about 0.36 (6.4 mm holes
 * on an 8 mm pitch), which stays over it - a far door reads as the solid
 * screen it looks like, and up close its holes are as crisp as before.
 */
export const CUTOUT_ALPHA_TEST = 0.25

/**
 * three sharpens coverage to all or nothing around the cut-off. Right up
 * close; but where a pixel is larger than the mask's own, the mask's value
 * there is already how much of the pixel is metal, and sharpening it turns
 * a far perforated door to grain - twice, with the rear door behind it. So
 * from there on the coverage is the value itself: a far mesh is an even,
 * part see-through screen. Changed in three's own chunk, as a clone of a
 * material (rack-kit's colours) drops a shader change of its own.
 */
const SHARPENED =
  "diffuseColor.a = smoothstep( alphaTest, alphaTest + fwidth( diffuseColor.a ), diffuseColor.a );"
THREE.ShaderChunk.alphatest_fragment =
  THREE.ShaderChunk.alphatest_fragment.replace(
    SHARPENED,
    `float meshShare = diffuseColor.a;
	${SHARPENED}
	#ifdef USE_MAP
		vec2 maskTexels = vec2( textureSize( map, 0 ) );
		vec2 maskDx = dFdx( vMapUv ) * maskTexels;
		vec2 maskDy = dFdy( vMapUv ) * maskTexels;
		float maskLod = 0.5 * log2( max( max( dot( maskDx, maskDx ), dot( maskDy, maskDy ) ), 1e-8 ) );
		diffuseColor.a = mix( diffuseColor.a, meshShare, clamp( maskLod, 0.0, 1.0 ) );
	#endif`
  )

export function smoothCutouts(obj: THREE.Object3D) {
  obj.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return
    for (const m of Array.isArray(o.material) ? o.material : [o.material])
      if (m.alphaTest > 0 && !m.transparent) {
        m.alphaToCoverage = true
        m.alphaTest = Math.min(m.alphaTest, CUTOUT_ALPHA_TEST)
      }
  })
}

/** Whether any material in `obj` carries a baked ambient occlusion map. */
export function hasBakedAo(obj: THREE.Object3D | null | undefined): boolean {
  let found = false
  obj?.traverse((o) => {
    if (found || !(o instanceof THREE.Mesh)) return
    const mats = Array.isArray(o.material) ? o.material : [o.material]
    if (mats.some((m) => (m as THREE.MeshStandardMaterial).aoMap)) found = true
  })
  return found
}

/** Port parts by sha256: one download and parse per part for the page,
 * shared by every generated model that places it (never freed - a pack
 * holds a few dozen small parts). */
const portParts = new Map<string, Promise<THREE.Object3D | null>>()

/** The port parts a generated layout places (api.port_parts), loaded
 * once each; a part that fails to load is null (its openings close). */
export async function loadPortParts(
  doc: GeneratedModelDoc
): Promise<Map<string, THREE.Object3D | null>> {
  const entries = Object.entries(doc.parts ?? {})
  const scenes = await Promise.all(
    entries.map(([, p]) => {
      if (!p.url) return Promise.resolve(null)
      let got = portParts.get(p.sha256)
      if (!got) {
        got = fetch(p.url, { credentials: "same-origin" })
          .then(async (r) => {
            if (!r.ok) throw new Error(String(r.status))
            const scene = await parseModel(await r.arrayBuffer())
            markShared(scene)
            return scene
          })
          .catch(() => {
            // Try again on the next model that asks.
            portParts.delete(p.sha256)
            return null
          })
        portParts.set(p.sha256, got)
      }
      return got
    })
  )
  return new Map(entries.map(([name], i) => [name, scenes[i]]))
}

function load(url: string, slot: CacheSlot) {
  const done = (patch: Partial<ModelEntry>) => {
    slot.entry = { ...slot.entry, ...patch }
    slot.listeners.forEach((fn) => fn())
  }
  fetch(url, { credentials: "same-origin" })
    .then(async (r) => {
      if (!r.ok) throw new Error(String(r.status))
      // A generated model (#544) comes as its layout, built here with the
      // port parts it places.
      if ((r.headers.get("content-type") ?? "").includes("json")) {
        const doc: unknown = await r.json()
        if (!isGeneratedDoc(doc)) throw new Error("Not a model.")
        return buildGeneratedModel(doc, await loadPortParts(doc))
      }
      return parseModel(await r.arrayBuffer())
    })
    .then((scene) => {
      // Measured as saved, as the server does; drawn with its joints at
      // rest.
      const { box, earsBox } = measureModel(scene)
      turnJoints(scene, null)
      done({
        status: "ready",
        scene,
        triangles: countTriangles(scene),
        box,
        earsBox,
        anchors: anchorNames(scene),
      })
    })
    .catch(() => done({ status: "error" }))
}

function acquire(url: string): CacheSlot {
  let slot = cache.get(url)
  if (!slot) {
    slot = {
      entry: {
        status: "loading",
        scene: null,
        triangles: 0,
        box: null,
        anchors: NO_ANCHORS,
      },
      refs: 0,
      listeners: new Set(),
      timer: null,
    }
    cache.set(url, slot)
    load(url, slot)
  }
  if (slot.timer) {
    clearTimeout(slot.timer)
    slot.timer = null
  }
  slot.refs += 1
  return slot
}

function release(url: string) {
  const slot = cache.get(url)
  if (!slot) return
  slot.refs -= 1
  if (slot.refs > 0) return
  slot.timer = setTimeout(() => {
    if (slot.refs > 0) return
    cache.delete(url)
    if (slot.entry.scene) disposeScene(slot.entry.scene)
  }, RELEASE_AFTER_MS)
}

/** The model at `url` once it has loaded or failed, outside React (the
 * studio renderer). Holds it in the shared cache until `releaseModel`. */
export function acquireModel(url: string): Promise<ModelEntry> {
  const slot = acquire(url)
  return new Promise((resolve) => {
    const check = () => {
      if (slot.entry.status === "loading") return
      slot.listeners.delete(check)
      resolve(slot.entry)
    }
    slot.listeners.add(check)
    check()
  })
}

export function releaseModel(url: string) {
  release(url)
}

/** The model at `url` (null: no model), loading it on first use. Kicks a
 * frame when it lands - the room draws on demand. */
export function useDeviceModel(url: string | null): ModelEntry | null {
  const invalidate = useThree((s) => s.invalidate)
  const [, bump] = useState(0)
  useEffect(() => {
    if (!url) return
    const slot = acquire(url)
    const fn = () => {
      bump((n) => n + 1)
      invalidate()
    }
    slot.listeners.add(fn)
    return () => {
      slot.listeners.delete(fn)
      release(url)
    }
  }, [url, invalidate])
  return url ? (cache.get(url)?.entry ?? null) : null
}

/** Several models at once (a device's installed parts), by URL. */
export function useDeviceModels(
  urls: readonly string[]
): Map<string, ModelEntry> {
  const invalidate = useThree((s) => s.invalidate)
  const [, bump] = useState(0)
  const key = [...new Set(urls)].sort().join("\n")
  useEffect(() => {
    if (!key) return
    const list = key.split("\n")
    const fn = () => {
      bump((n) => n + 1)
      invalidate()
    }
    const slots = list.map((u) => acquire(u))
    slots.forEach((s) => s.listeners.add(fn))
    return () => {
      slots.forEach((s) => s.listeners.delete(fn))
      list.forEach((u) => release(u))
    }
  }, [key, invalidate])
  const out = new Map<string, ModelEntry>()
  for (const u of key ? key.split("\n") : []) {
    const e = cache.get(u)?.entry
    if (e) out.set(u, e)
  }
  return out
}

/** Installed parts ready to pose: each bay's loaded module model. */
export interface ReadyPart {
  bay: string
  position: string
  /** What its `label:bay` field prints (bay-label). */
  label?: string
  entry: ModelEntry
}

/** The serial numbers a drawn device's stickers may show: its own, and its
 * installed modules' by bay name. */
export interface ModelSerials {
  device?: string | null
  bays: Readonly<Record<string, string>>
}

/** The parts of `planned` whose models have loaded. */
export function readyParts(
  planned: readonly {
    bay: string
    position: string
    label?: string
    url: string
  }[],
  entries: ReadonlyMap<string, ModelEntry>
): ReadyPart[] {
  const out: ReadyPart[] = []
  for (const p of planned) {
    const e = entries.get(p.url)
    if (e?.status === "ready" && e.scene)
      out.push({ bay: p.bay, position: p.position, label: p.label, entry: e })
  }
  return out
}

/** The model's fitted placement: its upright size (m) and the transform
 * that stands it on the origin, centred, front on −Z. */
export function fittedModel(
  box: THREE.Box3,
  model: Pick<SceneModel, "fit" | "up" | "front">,
  target: { w?: number; h?: number; d?: number } | null
): {
  rotation: THREE.Euler
  scale: number
  position: [number, number, number]
  size: [number, number, number]
} {
  const [rx, ry, rz] = modelRotation(model.up, model.front)
  // Tip first (X), then turn (Y).
  const rotation = new THREE.Euler(rx, ry, rz, "YXZ")
  const upright = box
    .clone()
    .applyMatrix4(new THREE.Matrix4().makeRotationFromEuler(rotation))
  const s3 = upright.getSize(new THREE.Vector3())
  const scale = modelScale([s3.x, s3.y, s3.z], target, model.fit)
  const c = upright.getCenter(new THREE.Vector3())
  return {
    rotation,
    scale,
    position: [-c.x * scale, -upright.min.y * scale, -c.z * scale],
    size: [s3.x * scale, s3.y * scale, s3.z * scale],
  }
}

/** The fit as one matrix: from the model's own frame to the viewer's. */
export function fitMatrix(fit: ReturnType<typeof fittedModel>): THREE.Matrix4 {
  return new THREE.Matrix4()
    .makeTranslation(...fit.position)
    .scale(new THREE.Vector3().setScalar(fit.scale))
    .multiply(new THREE.Matrix4().makeRotationFromEuler(fit.rotation))
}

/** The way to a model's rear, in its own frame: the side it hangs by. */
export function backInModel(rotation: THREE.Euler): THREE.Vector3 {
  return new THREE.Vector3(0, 0, 1).applyQuaternion(
    new THREE.Quaternion().setFromEuler(rotation).invert()
  )
}

/** One placed copy of a loaded model, fitted as configured. Its meshes
 * never take the pointer - the caller's hit box does, one cheap box
 * instead of a raycast through every triangle. */
export function PlacedModel({
  entry,
  fit,
  ghosted = false,
  parts = [],
  bays = null,
  emptyMode = "filler",
  leds,
  showPlugs = false,
  pluggables = "show",
  deviceId,
  serials,
  aim = null,
  overlay,
}: {
  /** Where the device's joints are turned to; null is their rest. */
  aim?: CameraAim | null
  entry: ModelEntry
  fit: ReturnType<typeof fittedModel>
  ghosted?: boolean
  /** Installed modules to pose at their `bay:` nodes (model-assembly). */
  parts?: readonly ReadyPart[]
  /** The device's bays: which covers show. Null draws the model as
   * authored. */
  bays?: readonly ModelBay[] | null
  emptyMode?: ModelEmptyMode
  /** The device's status LEDs (led-binding) and the port covers its ports
   * in use hide (port-covers). Undefined leaves the lights as authored
   * (dark); null, or a light it doesn't name, is off. A cover hides only
   * when the payload names it. */
  leds?: DeviceLeds | null
  /** Seat the plugs `leds` names in its cabled ports (port-plugs) - the
   * full model up close, never a far copy. Skipped while ghosted. */
  showPlugs?: boolean
  /** How the plugs draw: as they are, ghosted (see-through, so the port
   * markers read through them) or not at all - port covers stay hidden
   * on the ports in use either way. */
  pluggables?: PluggablesMode
  /** The device drawn: in the 3D room its cords' cable ends are published
   * under it (cord-ends), so its cable runs start at them. */
  deviceId?: string
  /** The serial numbers to print on the stickers (bay-label): one device
   * seen up close, never a whole room. */
  serials?: ModelSerials | null
  /** Drawn in the assembled model's own frame, beside it: a viewer's bay
   * hit boxes. Gets the assembled root and the bays a part was posed in. */
  overlay?: (root: THREE.Object3D, drawn: ReadonlySet<string>) => ReactNode
}) {
  const invalidate = useThree((s) => s.invalidate)
  const partsKey = parts
    .map(
      (p) =>
        `${p.bay}\u0001${p.position}\u0001${p.label ?? ""}\u0001${p.entry.scene?.uuid}\u0001${serials?.bays[p.bay] ?? ""}`
    )
    .join("\u0000")
  const serial = serials?.device || null
  // Which way the bay labels stand: the world's up in the model's frame.
  const [rx, ry, rz] = [fit.rotation.x, fit.rotation.y, fit.rotation.z]
  const upKey = `${rx}:${ry}:${rz}`
  const baysKey = bays
    ? bays.map((b) => `${b.name}\u0001${b.installed ? 1 : 0}`).join("\u0000")
    : null
  const { root: obj, drawn } = useMemo(() => {
    const assembled = assembleModel(
      entry.scene!,
      parts.map((p) => ({
        bay: p.bay,
        position: p.position,
        label: p.label,
        serial: serials?.bays[p.bay],
        scene: p.entry.scene!,
      })),
      bays,
      emptyMode,
      upInModel(fit.rotation),
      serial
    )
    assembled.root.traverse((o) => {
      if (!(o instanceof THREE.Mesh)) return
      const m = o
      m.raycast = () => {}
      m.castShadow = !isBayLabel(m)
      m.receiveShadow = true
    })
    return assembled
    // The keys stand for parts, bays and the fit's turn: a re-render with
    // equal ones keeps the assembled copy.
  }, [entry.scene, partsKey, baysKey, emptyMode, upKey, serial])
  useEffect(() => () => disposeSerials(obj), [obj])
  // Its joints, before a viewer opens a part of it.
  const motion = usePartMotion()
  const aimKey = `${aim?.aim_pan}:${aim?.aim_tilt}:${aim?.aim_roll}`
  useLayoutEffect(() => {
    if (turnJoints(obj, aim)) {
      motion?.refresh()
      invalidate()
    }
    // `aimKey` stands for `aim`.
  }, [obj, aimKey, motion, invalidate])
  // A viewer with views moves this copy's parts.
  useLayoutEffect(() => motion?.attach(obj), [motion, obj])
  // Status LEDs: each led: node's meshes take the shared material for its
  // state - on a state change only (the key), never per frame. Skipped
  // while ghosted; the ghost effect below puts these materials back after.
  const bound = useMemo(() => findLeds(obj), [obj])
  const reduced = useMemo(() => prefersReducedMotion(), [])
  const key = leds === undefined ? null : ledsKey(leds)
  const [blinks, setBlinks] = useState(false)
  useEffect(() => {
    if (key === null || ghosted || bound.length === 0) {
      setBlinks(false)
      return
    }
    setBlinks(applyLeds(bound, leds, reduced))
    invalidate()
    // `key` stands for `leds`: a poll that changed nothing applies nothing.
  }, [bound, key, ghosted, reduced, invalidate])
  useLedBlink(blinks)
  // Port covers: hidden for the ports the payload names, shown otherwise.
  const covers = useMemo(() => findPortCovers(obj), [obj])
  const coverKey = coversKey(leds)
  useEffect(() => {
    if (covers.length && applyPortCovers(covers, leds)) invalidate()
    // `coverKey` stands for `leds`' covers.
  }, [covers, coverKey, invalidate])
  // Focus ghosting: a see-through copy with its own materials, made only
  // while it is ghosted and dropped after.
  useEffect(() => {
    if (!ghosted) return
    const swapped: [THREE.Mesh, THREE.Material | THREE.Material[]][] = []
    const made: THREE.Material[] = []
    obj.traverse((o) => {
      if (!(o instanceof THREE.Mesh)) return
      const m = o
      swapped.push([m, m.material])
      const ghost = new THREE.MeshStandardMaterial({
        color: "#71717a",
        transparent: true,
        opacity: 0.12,
        depthWrite: false,
      })
      made.push(ghost)
      m.material = ghost
    })
    return () => {
      for (const [m, mat] of swapped) m.material = mat
      made.forEach((m) => m.dispose())
    }
  }, [obj, ghosted])
  return (
    <group position={fit.position} scale={fit.scale}>
      <group rotation={fit.rotation}>
        <primitive object={obj} />
        <ModelOverlays
          root={obj}
          drawn={drawn}
          leds={leds}
          showPlugs={showPlugs && !ghosted}
          pluggables={pluggables}
          deviceId={deviceId}
          scale={fit.scale}
          back={backInModel(fit.rotation)}
          overlay={overlay}
        />
      </group>
    </group>
  )
}

/**
 * What rides on a placed model, in its assembled root's frame: the plugs
 * seated in its cabled ports, a stack member's cable heads, and the
 * caller's overlay (a viewer's bay hit boxes). Mounted beside the root -
 * PlacedModel's own copy, or an instanced model's shared copy with
 * `frame` standing where the root would (rack-model-draw).
 */
export function ModelOverlays({
  root,
  frame,
  drawn,
  leds,
  showPlugs,
  pluggables = "show",
  deviceId,
  scale,
  back,
  overlay,
}: {
  root: THREE.Object3D
  /** Places `root` in the room when it is not drawn itself (port-plugs). */
  frame?: THREE.Object3D | null
  drawn: ReadonlySet<string>
  leds?: DeviceLeds | null
  showPlugs: boolean
  pluggables?: PluggablesMode
  deviceId?: string
  /** The root's size in the markers' frame (the fit's scale). */
  scale: number
  /** The way to its mounting, in the model's own frame (backInModel). */
  back: THREE.Vector3
  overlay?: (root: THREE.Object3D, drawn: ReadonlySet<string>) => ReactNode
}) {
  // The ports inside its body, until a view that stands open uncovers them.
  const [motion] = useMotionState()
  const inside = insidePorts(root, motion?.openView)
  const markers = usePlugOverlay()
  useLayoutEffect(() => markers?.setInside(inside), [markers, inside])
  // A stack member's cable heads (stack-scene): their ends go to the
  // view's stack cables. Shown or ghosted by the Stacks choice - the
  // payload has none left when it is Hide (lib/stacks withStackMode).
  const stackScene = useStackScene()
  const linkStore = stackScene?.links ?? null
  const onStackPort = useMemo(
    () =>
      linkStore && deviceId
        ? {
            hover: (port: string | null) =>
              linkStore.previewPort(deviceId, port),
            pick: (port: string) => linkStore.togglePort(deviceId, port),
          }
        : undefined,
    [linkStore, deviceId]
  )
  const stacksMode = useDrawnStacksMode()
  return (
    <>
      {showPlugs && leds?.plugs?.length ? (
        // Hidden, it still publishes each port's anchor, so a cable way
        // starts at its port.
        <PortPlugs
          root={root}
          frame={frame}
          plugs={leds.plugs}
          deviceId={deviceId}
          ghost={pluggables === "ghost"}
          hidden={pluggables === "hide"}
          scale={scale}
          inside={inside}
          back={back}
        />
      ) : null}
      {showPlugs && leds?.stack_plugs?.length ? (
        <PortPlugs
          root={root}
          frame={frame}
          plugs={leds.stack_plugs}
          deviceId={deviceId}
          ends={stackScene?.ends ?? null}
          onPort={onStackPort}
          anchorEnds
          fronts={false}
          ghost={stacksMode === "ghost"}
          scale={scale}
        />
      ) : null}
      {overlay?.(root, drawn)}
    </>
  )
}
