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
 *
 * Port parts (api.port_parts): a port the layout gives a `part` gets a
 * copy of that part's model - an RJ45 jack, an SFP cage, an LC adapter -
 * at its origin `c`, X along `u`, up `v`, out along `n`; the server has
 * cut the face for it. Each part's GLB is loaded once and shared by every
 * model (device-model `loadPortParts`); its copies in one model are baked
 * into one mesh per part material, so a 48-port panel is one draw call per
 * material of its jack, not 48, and the room's instancing then repeats the
 * whole model per device. Dust caps stay one `cover:port:<name>` node per
 * port, so a cabled port's cap hides on its own.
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
  ports: Record<string, GeneratedPort>
  bays: Record<string, { m: number[]; slot: V3 }>
  leds?: Record<string, number[]>
  box: [V3, V3]
  /** The port parts its ports take (api.port_parts), by name: the part's
   * model URL (named by its sha256) and its `cover:` nodes. */
  parts?: Record<string, GeneratedPart>
}

export interface GeneratedPort {
  kind: string
  box: string
  /** The anchor: where a plug seats. */
  p: V3
  n: V3
  s: [number, number]
  /** Local X (along the opening's width) and up. */
  u: V3
  v?: V3
  /** The port part placed here, its origin on the face plane and its
   * scale (absent: 1). */
  part?: string
  c?: V3
  k?: number
}

export interface GeneratedPart {
  id: string
  sha256: string
  url?: string
  covers: string[]
}

/** Port parts loaded for a layout, by name (null: it failed to load). */
export type PortPartScenes = ReadonlyMap<string, THREE.Object3D | null>

/** Shared across every model that places it (one parse per part): never
 * disposed with a model's scene (device-model disposeScene). */
export function markShared(scene: THREE.Object3D) {
  scene.traverse((o) => {
    if (!(o instanceof THREE.Mesh)) return
    o.geometry.userData.danbyteShared = true
    for (const m of Array.isArray(o.material) ? o.material : [o.material])
      m.userData.danbyteShared = true
  })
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
  // The pack models' off lens: sRGB #3a3d40, a dim lens rather than a hole.
  led: { color: [0.0423, 0.0467, 0.0513], roughness: 0.3, name: "LED" },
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

/** Where a port places its part: origin at `c`, X along `u`, Y along `v`,
 * Z out along `n`, scaled `k`. */
export function partMatrix(
  p: GeneratedPort,
  out = new THREE.Matrix4()
): THREE.Matrix4 {
  const n = new THREE.Vector3(...p.n).normalize()
  const u = new THREE.Vector3(...p.u).normalize()
  const v = p.v
    ? new THREE.Vector3(...p.v).normalize()
    : new THREE.Vector3().crossVectors(n, u)
  const k = p.k ?? 1
  out.makeBasis(u.multiplyScalar(k), v.multiplyScalar(k), n.multiplyScalar(k))
  out.setPosition(...(p.c ?? p.p))
  return out
}

/** A part's meshes with their matrix in the part's frame, and whether
 * each is under a `cover:` node (a dust cap). */
function partMeshes(scene: THREE.Object3D) {
  scene.updateMatrixWorld(true)
  const inv = new THREE.Matrix4().copy(scene.matrixWorld).invert()
  const out: { mesh: THREE.Mesh; local: THREE.Matrix4; cover: boolean }[] = []
  const walk = (o: THREE.Object3D, cover: boolean) => {
    const name = o.userData.gltfName
    const here =
      cover || (typeof name === "string" && name.startsWith("cover:"))
    if (o instanceof THREE.Mesh)
      out.push({
        mesh: o,
        local: new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld),
        cover: here,
      })
    o.children.forEach((c) => walk(c, here))
  }
  walk(scene, false)
  return out
}

const _p = new THREE.Vector3()
const _nm = new THREE.Matrix3()

/**
 * One geometry holding a copy of `src` at each matrix: positions and
 * normals transformed, other attributes copied (quantized ones read
 * back as floats), indices offset per copy. A part's copies in one
 * model become one draw call per material.
 */
export function bakeCopies(
  src: THREE.BufferGeometry,
  matrices: readonly THREE.Matrix4[]
): THREE.BufferGeometry {
  const pos = src.getAttribute("position")
  const count = pos.count
  const out = new THREE.BufferGeometry()
  for (const [name, attr] of Object.entries(src.attributes)) {
    if (name === "tangent") continue
    const a = attr as THREE.BufferAttribute
    const size = a.itemSize
    const arr = new Float32Array(count * size * matrices.length)
    matrices.forEach((m, c) => {
      const base = c * count * size
      if (name === "position" || name === "normal") {
        if (name === "normal") _nm.getNormalMatrix(m)
        for (let i = 0; i < count; i++) {
          _p.set(a.getX(i), a.getY(i), a.getZ(i))
          if (name === "position") _p.applyMatrix4(m)
          else _p.applyMatrix3(_nm).normalize()
          arr[base + i * 3] = _p.x
          arr[base + i * 3 + 1] = _p.y
          arr[base + i * 3 + 2] = _p.z
        }
        return
      }
      for (let i = 0; i < count; i++)
        for (let j = 0; j < size; j++)
          arr[base + i * size + j] = a.getComponent(i, j)
    })
    out.setAttribute(name, new THREE.BufferAttribute(arr, size))
  }
  const index = src.getIndex()
  if (index) {
    const n = index.count
    const big = count * matrices.length > 65535
    const idx = big
      ? new Uint32Array(n * matrices.length)
      : new Uint16Array(n * matrices.length)
    matrices.forEach((_matrix, c) => {
      for (let i = 0; i < n; i++) idx[c * n + i] = index.getX(i) + c * count
    })
    out.setIndex(new THREE.BufferAttribute(idx, 1))
  }
  out.computeBoundingBox()
  out.computeBoundingSphere()
  return out
}

/**
 * The port parts placed at their ports: per part, each of its meshes
 * baked into one geometry of a copy per port (`part:<name>` meshes,
 * `userData.portPart` / `ports`), its dust caps one `cover:port:<port>`
 * node per port (port-covers hides one once its port is in use), sharing
 * the part's geometry. A part that didn't load closes its openings with a
 * dark box instead, so a face is never see-through.
 */
function placeParts(
  root: THREE.Group,
  doc: GeneratedModelDoc,
  parts: PortPartScenes | undefined,
  mats: Map<string, THREE.MeshStandardMaterial>
) {
  const byPart = new Map<string, [string, GeneratedPort][]>()
  for (const [name, p] of Object.entries(doc.ports)) {
    if (!p.part) continue
    const list = byPart.get(p.part) ?? []
    list.push([name, p])
    byPart.set(p.part, list)
  }
  const missing: GeneratedBox[] = []
  for (const [part, ports] of [...byPart.entries()].sort(([a], [b]) =>
    a.localeCompare(b)
  )) {
    const scene = parts?.get(part) ?? null
    if (!scene) {
      for (const [, p] of ports) missing.push(closedOpening(p))
      continue
    }
    const placed = ports.map(([, p]) => partMatrix(p))
    for (const pm of partMeshes(scene)) {
      if (pm.cover) continue
      const mesh = new THREE.Mesh(
        bakeCopies(
          pm.mesh.geometry,
          placed.map((m) => new THREE.Matrix4().multiplyMatrices(m, pm.local))
        ),
        pm.mesh.material
      )
      mesh.name = `part_${part}`
      mesh.userData.portPart = part
      mesh.userData.ports = ports.map(([n]) => n)
      root.add(mesh)
    }
    const caps = partMeshes(scene).filter((pm) => pm.cover)
    if (caps.length === 0) continue
    ports.forEach(([name], i) => {
      const node = named(`cover:port:${name}`)
      placed[i].decompose(node.position, node.quaternion, node.scale)
      for (const pm of caps) {
        const m = new THREE.Mesh(pm.mesh.geometry, pm.mesh.material)
        pm.local.decompose(m.position, m.quaternion, m.scale)
        node.add(m)
      }
      root.add(node)
    })
  }
  if (missing.length) for (const m of meshes(doc, missing, mats)) root.add(m)
}

/** A dark box closing a port part's opening 2 mm deep (a part that
 * didn't load). */
function closedOpening(p: GeneratedPort): GeneratedBox {
  const c = p.c ?? p.p
  const half = (axis: number) =>
    (Math.abs(p.u[axis]) * p.s[0] +
      Math.abs((p.v ?? [0, 1, 0])[axis]) * p.s[1]) /
    2
  const lo: V3 = [0, 0, 0]
  const hi: V3 = [0, 0, 0]
  for (let i = 0; i < 3; i++) {
    const back = c[i] - p.n[i] * 0.002
    lo[i] = Math.min(c[i], back) - half(i)
    hi[i] = Math.max(c[i], back) + half(i)
  }
  return ["mouth", ...lo, ...hi]
}

/**
 * The scene for a generated model's layout: its merged parts, the port
 * parts placed at their ports (`parts`: loaded once per part, shared by
 * every model), one `empty:` plate per slot, a `bay:` empty per slot, a
 * `port:` empty per opening and a mesh per light. Deterministic: the same
 * doc and parts build the same scene.
 */
export function buildGeneratedModel(
  doc: GeneratedModelDoc,
  parts?: PortPartScenes
): THREE.Group {
  const root = new THREE.Group()
  root.name = "generated"
  root.userData.generated = true
  const mats = new Map<string, THREE.MeshStandardMaterial>()
  for (const m of meshes(doc, doc.boxes, mats)) root.add(m)
  placeParts(root, doc, parts, mats)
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
