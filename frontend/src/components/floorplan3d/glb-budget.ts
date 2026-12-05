// What a glTF makes the browser build, read from its JSON before three
// parses it (#556). A few hundred bytes can declare gigabytes: an accessor
// with no buffer view is all zeros by the spec and the loader allocates it in
// full, and a node shared by two parents is cloned under each. The server
// refuses such a model on upload (api/model_3d.py check_budget, same
// numbers); this keeps one stored before that check from freezing the page.

export const MAX_TRIANGLES = 1_000_000
export const MAX_DECODED_BYTES = 256 * 1024 * 1024
export const MAX_ZERO_FILLED_BYTES = 16 * 1024 * 1024
export const MAX_ITEMS = 100_000
export const MAX_DEPTH = 256

const COMPONENT_BYTES: Record<number, number> = {
  5120: 1,
  5121: 1,
  5122: 2,
  5123: 2,
  5125: 4,
  5126: 4,
}
const TYPE_COMPONENTS: Record<string, number> = {
  SCALAR: 1,
  VEC2: 2,
  VEC3: 3,
  VEC4: 4,
  MAT2: 4,
  MAT3: 9,
  MAT4: 16,
}

type Obj = Record<string, unknown>

const isObj = (v: unknown): v is Obj =>
  typeof v === "object" && v !== null && !Array.isArray(v)
const list = (doc: Obj, key: string): unknown[] => {
  const v = doc[key]
  return Array.isArray(v) ? v : []
}
const count = (v: unknown): number =>
  typeof v === "number" && Number.isInteger(v) && v > 0 ? v : 0

/** The JSON chunk of a binary glTF, or null when it has none. */
export function glbJson(buf: ArrayBuffer): unknown {
  if (buf.byteLength < 20) return null
  const view = new DataView(buf)
  if (view.getUint32(0, true) !== 0x46546c67) return null // "glTF"
  const len = view.getUint32(12, true)
  if (view.getUint32(16, true) !== 0x4e4f534a || 20 + len > buf.byteLength)
    return null
  try {
    return JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, len)))
  } catch {
    return null
  }
}

/** Why the browser should not build this glTF, or null when it may. */
export function gltfBudgetError(doc: unknown): string | null {
  if (!isObj(doc)) return null
  for (const key of ["nodes", "meshes", "accessors", "bufferViews"])
    if (list(doc, key).length > MAX_ITEMS)
      return `The model has more than ${MAX_ITEMS} ${key}.`

  const accessors = list(doc, "accessors")
  let decoded = 0
  let zeros = 0
  for (const v of list(doc, "bufferViews")) {
    const mo =
      isObj(v) && isObj(v.extensions) && v.extensions.EXT_meshopt_compression
    if (isObj(mo)) decoded += count(mo.count) * count(mo.byteStride)
  }
  for (const a of accessors) {
    if (!isObj(a)) continue
    const elem =
      (COMPONENT_BYTES[a.componentType as number] ?? 4) *
      (TYPE_COMPONENTS[a.type as string] ?? 16)
    const bytes = count(a.count) * elem
    decoded += a.sparse === undefined ? bytes : 2 * bytes
    if (a.bufferView === undefined) zeros += bytes
  }
  if (zeros > MAX_ZERO_FILLED_BYTES)
    return "The model declares empty geometry with no data behind it."
  if (decoded > MAX_DECODED_BYTES) return "The model decodes to too much data."

  const nodes = list(doc, "nodes")
  const parent = new Map<number, number>()
  for (let i = 0; i < nodes.length; i++) {
    const node = nodes[i]
    const kids =
      isObj(node) && Array.isArray(node.children) ? node.children : []
    for (const c of kids) {
      if (typeof c !== "number" || c === i || parent.has(c))
        return "The model's node tree is malformed."
      parent.set(c, i)
    }
  }
  for (let i = 0; i < nodes.length; i++) {
    let depth = 0
    for (let j = i; parent.has(j); j = parent.get(j)!)
      if (++depth > MAX_DEPTH) return "The model's node tree is too deep."
  }

  const tri = sceneTriangles(doc, nodes, accessors)
  if (tri > MAX_TRIANGLES)
    return `${tri} triangles; a model may have ${MAX_TRIANGLES}.`
  return null
}

/** Triangles the default scene draws, instances included - the server's
 * api.model_pack_check.triangles. */
function sceneTriangles(doc: Obj, nodes: unknown[], accessors: unknown[]) {
  const meshes = list(doc, "meshes")
  const scenes = list(doc, "scenes")
  const at = typeof doc.scene === "number" ? doc.scene : 0
  const scene = scenes[at] ?? scenes[0]
  const roots =
    isObj(scene) && Array.isArray(scene.nodes)
      ? scene.nodes
      : nodes.map((_, i) => i)
  const acc = (i: unknown) =>
    typeof i === "number" && isObj(accessors[i]) ? count(accessors[i].count) : 0
  const seen = new Set<number>()
  const stack = roots.filter((r): r is number => typeof r === "number")
  let total = 0
  while (stack.length) {
    const i = stack.pop()!
    const node = nodes[i]
    if (seen.has(i) || !isObj(node)) continue
    seen.add(i)
    if (Array.isArray(node.children))
      for (const c of node.children) if (typeof c === "number") stack.push(c)
    const mesh = typeof node.mesh === "number" ? meshes[node.mesh] : undefined
    if (!isObj(mesh) || !Array.isArray(mesh.primitives)) continue
    const inst =
      isObj(node.extensions) && isObj(node.extensions.EXT_mesh_gpu_instancing)
        ? node.extensions.EXT_mesh_gpu_instancing.attributes
        : undefined
    const times = isObj(inst) ? Math.max(1, ...Object.values(inst).map(acc)) : 1
    for (const p of mesh.primitives) {
      if (!isObj(p)) continue
      const mode = typeof p.mode === "number" ? p.mode : 4
      const n =
        p.indices !== undefined
          ? acc(p.indices)
          : acc(isObj(p.attributes) ? p.attributes.POSITION : undefined)
      if (mode === 4) total += times * Math.floor(n / 3)
      else if (mode === 5 || mode === 6) total += times * Math.max(n - 2, 0)
    }
  }
  return total
}

/** Why the browser should not build this binary glTF, or null. */
export function glbBudgetError(buf: ArrayBuffer): string | null {
  return gltfBudgetError(glbJson(buf))
}
