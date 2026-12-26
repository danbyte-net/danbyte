import * as THREE from "three"

/**
 * Bay labels on installed modules (docs/dcim/model-packs.md → Bay labels):
 * a module model's `label:bay` empty marks a printable field on its face -
 * +Z out of the face, +X the text's baseline, +Y text-up, its size in the
 * `danbyte_w` / `danbyte_h` extras (metres, along +X and +Y). When the
 * module is posed in a bay, Danbyte prints the bay's label there
 * (lib/model-assembly bayLabelText) as a small plane in the field's frame,
 * turned upright where the field would read bottom-to-top or upside down.
 *
 * One texture and material per distinct text and ink, shared by every
 * module that prints it and never freed (a page holds a few hundred bay
 * labels at most); one plane geometry for all of them.
 *
 * A `label:serial` empty is the same for the serial number on a sticker,
 * on a chassis or a module (printSerial). It reads as the sticker around it
 * does: from the field's left edge and never turned. Every device has its
 * own numbers, so those materials belong to the copy and go with it
 * (disposeSerials).
 */

export const LABEL_BAY = "label:bay"
export const LABEL_SERIAL = "label:serial"
/** The largest field (m) the extras may name - the checker's typo guard. */
export const MAX_LABEL_M = 0.5
/** How far the print stands off the face (m): over a field modelled flush. */
export const LABEL_LIFT_M = 0.0001
export const INK_DARK = "#18181b"
export const INK_LIGHT = "#f4f4f5"

export interface LabelField {
  node: THREE.Object3D
  /** The printable field (m) along the node's +X and +Y. */
  w: number
  h: number
}

const fieldSize = (v: unknown): number | null =>
  typeof v === "number" && Number.isFinite(v) && v > 0 && v <= MAX_LABEL_M
    ? v
    : null

/** A part's field called `name` - the first one, if its extras give a
 * usable size (the loader keeps a node's glTF extras in `userData`). The
 * modules posed in a chassis have fields of their own and are left out. */
export function findLabelField(
  part: THREE.Object3D,
  name: string = LABEL_BAY
): LabelField | null {
  const found: THREE.Object3D[] = []
  const look = (o: THREE.Object3D) => {
    if (o.userData.gltfName === name) found.push(o)
    for (const c of o.children) if (!c.userData.danbyteBay) look(c)
  }
  look(part)
  if (found.length === 0) return null
  const node = found[0]
  const w = fieldSize(node.userData.danbyte_w)
  const h = fieldSize(node.userData.danbyte_h)
  return w !== null && h !== null ? { node, w, h } : null
}

/** Counter-clockwise quarter turns of the text in its field. */
export type QuarterTurn = 0 | 1 | 2 | 3

/**
 * The turn that stands the text upright: of the four, the one whose
 * text-up is nearest `up` (all three in one frame). A quarter turn ccw
 * points text-up along −X, a half turn along −Y, three quarters along +X.
 * The authored way wins within 45° of upright, and on a face looking up
 * or down, where no way is upright.
 */
export function uprightTurn(
  baseline: THREE.Vector3,
  textUp: THREE.Vector3,
  up: THREE.Vector3
): QuarterTurn {
  const x = baseline.dot(up)
  const y = textUp.dot(up)
  if (Math.hypot(x, y) < 0.3) return 0
  const scores = [y, -x, -y, x]
  let best = 0
  for (let k = 1; k < 4; k++) if (scores[k] > scores[best] + 1e-6) best = k
  return best as QuarterTurn
}

/** The printed text's size (m, along its own baseline and up) in a `w` ×
 * `h` field: as large as fits, keeping the texture's `aspect`; turned a
 * quarter, the field's height is the room along the text. */
export function fitLabel(
  w: number,
  h: number,
  aspect: number,
  turn: QuarterTurn
): { w: number; h: number } {
  const along = turn % 2 ? h : w
  const tall = turn % 2 ? w : h
  const th = Math.min(tall, along / Math.max(aspect, 1e-6))
  return { w: th * aspect, h: th }
}

/** The ink that reads on a surface of `color` (sRGB luminance). */
export function inkOn(color: THREE.Color): string {
  const c = color.getRGB(new THREE.Color(), THREE.SRGBColorSpace)
  const l = 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b
  return l < 0.5 ? INK_LIGHT : INK_DARK
}

// ── the print ───────────────────────────────────────────────────────────────

const FONT_PX = 64
const FONT = `700 ${FONT_PX}px ui-monospace, monospace`

interface LabelLook {
  material: THREE.MeshStandardMaterial
  /** The texture's width over its height. */
  aspect: number
}

const looks = new Map<string, LabelLook | null>()

/** How many distinct prints the page holds (tests, budgets). */
export function labelLookCount(): number {
  return looks.size
}

function newCanvas(): HTMLCanvasElement | null {
  return typeof document === "undefined"
    ? null
    : document.createElement("canvas")
}

/** The shared material printing `text` in `ink`: the text centred on a
 * clear canvas with a little room round it, cut out (alpha test, as the
 * U-number strips) so no transparency sort. Null without a 2D canvas. */
export function labelLook(text: string, ink: string): LabelLook | null {
  const key = `${ink}\u0001${text}`
  const had = looks.get(key)
  if (had !== undefined) return had
  const look = makeLook(text, ink)
  if (look) look.material.userData.danbyteShared = true
  looks.set(key, look)
  return look
}

function makeLook(text: string, ink: string): LabelLook | null {
  const canvas = newCanvas()
  const ctx = canvas?.getContext("2d") ?? null
  if (!canvas || !ctx) return null
  ctx.font = FONT
  const tw = Math.max(ctx.measureText(text).width, FONT_PX * 0.3)
  const W = Math.ceil(tw + FONT_PX * 0.25)
  const H = Math.round(FONT_PX * 1.2)
  canvas.width = W
  canvas.height = H
  // A resized canvas forgets its state.
  ctx.font = FONT
  ctx.fillStyle = ink
  ctx.textAlign = "center"
  ctx.textBaseline = "middle"
  ctx.fillText(text, W / 2, H / 2)
  const map = new THREE.CanvasTexture(canvas)
  map.colorSpace = THREE.SRGBColorSpace
  map.anisotropy = 8
  const material = new THREE.MeshStandardMaterial({
    map,
    alphaTest: 0.5,
    roughness: 0.85,
    polygonOffset: true,
    polygonOffsetFactor: -1,
    polygonOffsetUnits: -1,
  })
  return { material, aspect: W / H }
}

const PLANE = new THREE.PlaneGeometry(1, 1)
PLANE.userData.danbyteShared = true

// ── the surface under the field ─────────────────────────────────────────────

/** A texture's colour at `uv`, when its image can be drawn (else null). */
function texel(tex: THREE.Texture, uv: THREE.Vector2): THREE.Color | null {
  const img = tex.image as
    (CanvasImageSource & { width?: number; height?: number }) | null
  const canvas = newCanvas()
  const ctx = canvas?.getContext("2d", { willReadFrequently: true }) ?? null
  if (!img || !ctx || !img.width || !img.height) return null
  try {
    const p = uv.clone()
    tex.transformUv(p)
    const x = Math.min(img.width - 1, Math.max(0, Math.floor(p.x * img.width)))
    const y = Math.min(
      img.height - 1,
      Math.max(0, Math.floor(p.y * img.height))
    )
    canvas!.width = 1
    canvas!.height = 1
    ctx.drawImage(img, x, y, 1, 1, 0, 0, 1, 1)
    const d = ctx.getImageData(0, 0, 1, 1).data
    return new THREE.Color().setRGB(
      d[0] / 255,
      d[1] / 255,
      d[2] / 255,
      THREE.SRGBColorSpace
    )
  } catch {
    return null
  }
}

const _ray = new THREE.Raycaster()

/** The colour of the module's face under its field: a ray from just off
 * the face back into it, the first surface's material colour (times its
 * base colour texture where that can be read). Null when nothing is hit. */
export function surfaceUnder(
  part: THREE.Object3D,
  field: THREE.Object3D,
  label?: THREE.Object3D | null
): THREE.Color | null {
  const e = field.matrixWorld.elements
  const out = new THREE.Vector3(e[8], e[9], e[10])
  const unit = out.length() || 1
  out.divideScalar(unit)
  const origin = new THREE.Vector3()
    .setFromMatrixPosition(field.matrixWorld)
    .addScaledVector(out, 0.003 * unit)
  _ray.set(origin, out.clone().negate())
  _ray.near = 0
  _ray.far = 0.02 * unit
  const hits = _ray.intersectObject(part, true)
  for (const hit of hits) {
    const o = hit.object as THREE.Mesh
    if (!(o instanceof THREE.Mesh) || o === label || !o.visible) continue
    const mats = Array.isArray(o.material) ? o.material : [o.material]
    const mat = mats[hit.face?.materialIndex ?? 0] ?? mats[0]
    const std = mat as THREE.MeshStandardMaterial | undefined
    if (!std || !(std.color instanceof THREE.Color)) continue
    const c = std.color.clone()
    if (std.map && hit.uv) {
      const t = texel(std.map, hit.uv)
      if (t) c.multiply(t)
    }
    return c
  }
  return null
}

/** Each module model's ink, worked out once per loaded scene. */
const inks = new WeakMap<THREE.Object3D, string>()

/**
 * Print `text` in `part`'s `label:bay` field. `up` is the world's up in
 * the frame `part`'s world matrices are in (the assembled chassis' own),
 * whose matrices must be current. `source`, the loaded scene `part` was
 * copied from, keeps its ink for every copy. Returns the print, or null
 * when the part has no usable field or there is no 2D canvas.
 */
export function printBayLabel(
  part: THREE.Object3D,
  text: string,
  up: THREE.Vector3,
  source?: THREE.Object3D
): THREE.Mesh | null {
  const field = findLabelField(part)
  const parent = field?.node.parent
  if (!field || !parent || !text) return null
  let ink = source ? inks.get(source) : undefined
  if (!ink) {
    const under = surfaceUnder(part, field.node)
    ink = under ? inkOn(under) : INK_DARK
    if (source) inks.set(source, ink)
  }
  const look = labelLook(text, ink)
  if (!look) return null
  const e = field.node.matrixWorld.elements
  const baseline = new THREE.Vector3(e[0], e[1], e[2]).normalize()
  const textUp = new THREE.Vector3(e[4], e[5], e[6]).normalize()
  const turn = uprightTurn(baseline, textUp, up.clone().normalize())
  const size = fitLabel(field.w, field.h, look.aspect, turn)
  const mesh = new THREE.Mesh(PLANE, look.material)
  // The field's place and turn in its parent, not its own scale (an
  // empty's display size): the extras are in the parent's units.
  mesh.position.copy(field.node.position)
  mesh.quaternion.copy(field.node.quaternion)
  mesh.rotateZ((turn * Math.PI) / 2)
  mesh.translateZ(LABEL_LIFT_M)
  mesh.scale.set(size.w, size.h, 1)
  mesh.name = "bay-label"
  mesh.userData = { danbyteLabel: text }
  mesh.castShadow = false
  mesh.receiveShadow = true
  mesh.raycast = () => {}
  parent.add(mesh)
  mesh.updateMatrixWorld(true)
  return mesh
}

/** The most of a serial number that is printed; more is unreadable. */
const MAX_SERIAL = 40

/**
 * Print a serial number in `part`'s own `label:serial` field: as large as
 * fits, from the field's left edge. Returns the print, or null when there
 * is no number, no usable field or no 2D canvas.
 */
export function printSerial(
  part: THREE.Object3D,
  serial: string | null | undefined
): THREE.Mesh | null {
  const text = serial?.trim().slice(0, MAX_SERIAL)
  const field = text ? findLabelField(part, LABEL_SERIAL) : null
  const parent = field?.node.parent
  if (!text || !field || !parent) return null
  const under = surfaceUnder(part, field.node)
  const look = makeLook(text, under ? inkOn(under) : INK_DARK)
  if (!look) return null
  // Read up close, and only a few of them: soft edges instead of a cut-out.
  look.material.alphaTest = 0
  look.material.transparent = true
  look.material.depthWrite = false
  const size = fitLabel(field.w, field.h, look.aspect, 0)
  const mesh = new THREE.Mesh(PLANE, look.material)
  mesh.position.copy(field.node.position)
  mesh.quaternion.copy(field.node.quaternion)
  mesh.translateX((size.w - field.w) / 2)
  mesh.translateZ(LABEL_LIFT_M)
  mesh.scale.set(size.w, size.h, 1)
  mesh.name = "serial-label"
  mesh.userData = { danbyteLabel: text, danbyteSerial: true }
  mesh.castShadow = false
  mesh.receiveShadow = true
  mesh.raycast = () => {}
  parent.add(mesh)
  mesh.updateMatrixWorld(true)
  return mesh
}

/** Free the serial numbers printed in an assembled model. */
export function disposeSerials(root: THREE.Object3D): void {
  root.traverse((o) => {
    if (!(o instanceof THREE.Mesh) || !o.userData.danbyteSerial) return
    const m = o.material as THREE.MeshStandardMaterial
    m.map?.dispose()
    m.dispose()
  })
}

/** Whether `o` is a printed label (no shadow of its own). */
export const isBayLabel = (o: THREE.Object3D): boolean =>
  typeof o.userData.danbyteLabel === "string"

/** The world's up in a model's own frame, for a model drawn turned by
 * `rotation` (its fit's up/front turn). */
export function upInModel(rotation: THREE.Euler): THREE.Vector3 {
  const q = new THREE.Quaternion().setFromEuler(rotation).invert()
  return new THREE.Vector3(0, 1, 0).applyQuaternion(q)
}
