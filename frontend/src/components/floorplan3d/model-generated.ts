import * as THREE from "three"
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js"

/**
 * Generated 3D models (#544, docs/dcim/model-packs.md → Generated models):
 * a device or module type without an uploaded model is drawn from what it
 * records. The server lays it out (api.model_generated) - every part an
 * axis-aligned box, the printed port numbers, and its anchors - so the
 * server's port maths and this drawing agree; this builds the three.js
 * scene from that layout.
 *
 * The scene speaks the same contract as a loaded glTF (device-model): each
 * anchor node carries its exact name in `userData.gltfName` - `port:<name>`
 * empties with their opening's size as `danbyte_w` / `danbyte_h` extras,
 * local +Y out of the port; `bay:<name>` empties where an installed
 * module's origin goes; `empty:<name>` blank plates; `led:<id>` lights with
 * the `LED` material. Assembly, port markers, plugs, LEDs and the studio
 * read it as any model.
 *
 * Cheap to draw: the static parts merge into one mesh per material, so a
 * 48-port switch is a handful of draw calls besides its lights.
 */

export type V3 = [number, number, number]
/** `[material, x0, y0, z0, x1, y1, z1]` (m). */
export type GeneratedBox = [
  string,
  number,
  number,
  number,
  number,
  number,
  number,
]

export interface GeneratedModelDoc {
  v: number
  generated: true
  finish: "panel" | "switch" | "module"
  size: V3
  boxes: GeneratedBox[]
  covers: Record<string, GeneratedBox[]>
  /** `[face, text, x, y, height]`: a printed port number's centre. */
  labels: [string, string, number, number, number][]
  /** `[face, x0, y0, x1, y1, z]`: the sheet a face's numbers print on. */
  planes: [string, number, number, number, number, number][]
  ports: Record<
    string,
    { kind: string; box: string; p: V3; n: V3; s: [number, number]; u: V3 }
  >
  bays: Record<string, { m: number[]; slot: V3 }>
  leds?: Record<string, number[]>
  box: [V3, V3]
}

export function isGeneratedDoc(doc: unknown): doc is GeneratedModelDoc {
  if (!doc || typeof doc !== "object") return false
  const d = doc as Partial<GeneratedModelDoc>
  return d.generated === true && Array.isArray(d.boxes) && Array.isArray(d.box)
}

/** Linear factors, as the pack models' glTF materials give them. */
interface Finish {
  color: V3
  roughness: number
  metalness?: number
  name?: string
}

const PALETTE: Record<string, Finish> = {
  rim_dark: { color: [0.01, 0.01, 0.011], roughness: 0.6 },
  rim_metal: { color: [0.6, 0.61, 0.63], roughness: 0.35, metalness: 1 },
  rim_fiber: { color: [0.04, 0.04, 0.045], roughness: 0.5 },
  mouth: { color: [0.008, 0.008, 0.009], roughness: 0.9 },
  slot: { color: [0.02, 0.02, 0.022], roughness: 0.7 },
  frame: { color: [0.1, 0.1, 0.11], roughness: 0.5 },
  screw: { color: [0.6, 0.61, 0.63], roughness: 0.3, metalness: 1 },
  led: { color: [0.03, 0.035, 0.035], roughness: 0.25, name: "LED" },
}

/** The body by what the type is: a panel in dark powder coat, other gear
 * mid grey, a module's face darker. */
const BODY: Partial<Record<string, Finish>> = {
  panel: { color: [0.025, 0.025, 0.028], roughness: 0.6 },
  module: { color: [0.05, 0.05, 0.055], roughness: 0.6 },
}
const SWITCH_BODY: Finish = { color: [0.22, 0.225, 0.235], roughness: 0.55 }

function finishOf(doc: GeneratedModelDoc, mat: string): Finish {
  if (mat === "body" || mat === "ear" || mat === "face")
    return BODY[doc.finish] ?? SWITCH_BODY
  if (mat === "plate") {
    const b = BODY[doc.finish] ?? SWITCH_BODY
    return { ...b, color: b.color.map((c) => c * 0.75) as V3 }
  }
  return PALETTE[mat] ?? PALETTE.rim_dark
}

function material(f: Finish): THREE.MeshStandardMaterial {
  const m = new THREE.MeshStandardMaterial({
    color: new THREE.Color().setRGB(...f.color, THREE.LinearSRGBColorSpace),
    roughness: f.roughness,
    metalness: f.metalness ?? 0,
  })
  m.name = f.name ?? ""
  return m
}

function boxGeometry(b: GeneratedBox): THREE.BufferGeometry {
  const [, x0, y0, z0, x1, y1, z1] = b
  const g = new THREE.BoxGeometry(
    Math.max(x1 - x0, 1e-6),
    Math.max(y1 - y0, 1e-6),
    Math.max(z1 - z0, 1e-6)
  )
  g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
  // One layout for every box, so they merge.
  g.deleteAttribute("uv")
  return g
}

/** The boxes merged into one mesh per material. */
function meshes(
  doc: GeneratedModelDoc,
  boxes: readonly GeneratedBox[],
  mats: Map<string, THREE.MeshStandardMaterial>
): THREE.Mesh[] {
  const by = new Map<string, THREE.BufferGeometry[]>()
  for (const b of boxes) {
    const list = by.get(b[0]) ?? []
    list.push(boxGeometry(b))
    by.set(b[0], list)
  }
  const out: THREE.Mesh[] = []
  for (const [mat, geos] of [...by.entries()].sort(([a], [b]) =>
    a.localeCompare(b)
  )) {
    const merged = geos.length === 1 ? geos[0] : mergeGeometries(geos, false)
    if (geos.length > 1) geos.forEach((g) => g.dispose())
    let m = mats.get(mat)
    if (!m) {
      m = material(finishOf(doc, mat))
      mats.set(mat, m)
    }
    out.push(new THREE.Mesh(merged, m))
  }
  return out
}

/** Pixels per metre of a printed sheet, capped for a long face. */
const PRINT_PX_PER_M = 4000
const PRINT_MAX_PX = 2048

/** A face's printed numbers as a transparent sheet just off it, or null
 * without a 2D canvas (tests, workers). */
function printedSheet(
  doc: GeneratedModelDoc,
  plane: GeneratedModelDoc["planes"][number]
): THREE.Mesh | null {
  const [face, x0, y0, x1, y1, z] = plane
  const w = x1 - x0
  const h = y1 - y0
  if (w <= 0 || h <= 0 || typeof document === "undefined") return null
  const scale = Math.min(PRINT_PX_PER_M, PRINT_MAX_PX / Math.max(w, h))
  const canvas = document.createElement("canvas")
  canvas.width = Math.max(1, Math.round(w * scale))
  canvas.height = Math.max(1, Math.round(h * scale))
  let ctx: CanvasRenderingContext2D | null = null
  try {
    ctx = canvas.getContext("2d")
  } catch {
    ctx = null
  }
  if (!ctx) return null
  // Print on a mid-grey body is dark, on a dark one white.
  ctx.fillStyle = doc.finish === "switch" ? "#1c1c1f" : "#e4e4e7"
  ctx.textAlign = "center"
  ctx.textBaseline = "middle"
  const rear = face === "rear"
  for (const [f, text, x, y, size] of doc.labels) {
    if (f !== face) continue
    ctx.font = `600 ${Math.max(6, Math.round(size * scale))}px system-ui, sans-serif`
    // Front: the sheet is seen from -Z, so its left edge is world +X.
    const u = rear ? (x - x0) / w : (x1 - x) / w
    const v = (y1 - y) / h
    ctx.fillText(text, u * canvas.width, v * canvas.height)
  }
  const tex = new THREE.CanvasTexture(canvas)
  tex.colorSpace = THREE.SRGBColorSpace
  tex.anisotropy = 4
  const mat = new THREE.MeshStandardMaterial({
    map: tex,
    transparent: true,
    roughness: 0.6,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -1,
    polygonOffsetUnits: -1,
  })
  const geo = new THREE.PlaneGeometry(w, h)
  const mesh = new THREE.Mesh(geo, mat)
  mesh.position.set((x0 + x1) / 2, (y0 + y1) / 2, z)
  // A plane faces +Z; the front sheet faces -Z.
  if (!rear) mesh.rotation.y = Math.PI
  mesh.renderOrder = 1
  return mesh
}

function named(name: string): THREE.Group {
  const o = new THREE.Group()
  o.name = name.replace(/[:/]/g, "").replace(/ /g, "_")
  o.userData.gltfName = name
  return o
}

const _x = new THREE.Vector3()
const _y = new THREE.Vector3()
const _z = new THREE.Vector3()
const _m = new THREE.Matrix4()

/**
 * The scene for a generated model's layout: its merged parts, one
 * `empty:` plate per slot, a `bay:` empty per slot, a `port:` empty per
 * opening and a mesh per light. Deterministic: the same doc builds the
 * same scene.
 */
export function buildGeneratedModel(doc: GeneratedModelDoc): THREE.Group {
  const root = new THREE.Group()
  root.name = "generated"
  root.userData.generated = true
  const mats = new Map<string, THREE.MeshStandardMaterial>()
  for (const m of meshes(doc, doc.boxes, mats)) root.add(m)
  for (const plane of doc.planes) {
    const sheet = printedSheet(doc, plane)
    if (sheet) root.add(sheet)
  }
  for (const [bay, boxes] of Object.entries(doc.covers)) {
    const cover = named(`empty:${bay}`)
    for (const m of meshes(doc, boxes, mats)) cover.add(m)
    root.add(cover)
  }
  for (const [bay, b] of Object.entries(doc.bays)) {
    const node = named(`bay:${bay}`)
    // Row-major, as the anchors doc stores it.
    _m.set(...(b.m as Parameters<THREE.Matrix4["set"]>))
    _m.decompose(node.position, node.quaternion, node.scale)
    node.userData.danbyteSlot = b.slot
    root.add(node)
  }
  for (const [name, p] of Object.entries(doc.ports)) {
    const node = named(`port:${name}`)
    // Local X along the opening's width, +Y out of it, Z = X × Y.
    _x.set(...p.u).normalize()
    _y.set(...p.n).normalize()
    _z.crossVectors(_x, _y).normalize()
    _m.makeBasis(_x, _y, _z)
    node.quaternion.setFromRotationMatrix(_m)
    node.position.set(...p.p)
    node.userData.danbyte_w = p.s[0]
    node.userData.danbyte_h = p.s[1]
    node.userData.portKind = p.kind
    root.add(node)
  }
  // Each light its own mesh (LED states swap its material), all sharing
  // the one dark material.
  const ledMats = new Map<string, THREE.MeshStandardMaterial>()
  for (const [id, box] of Object.entries(doc.leds ?? {})) {
    const node = named(`led:${id}`)
    const [mesh] = meshes(
      doc,
      [["led", ...(box as [number, number, number, number, number, number])]],
      ledMats
    )
    node.add(mesh)
    root.add(node)
  }
  root.updateMatrixWorld(true)
  return root
}
