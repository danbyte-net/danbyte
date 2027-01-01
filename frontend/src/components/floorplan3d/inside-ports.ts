import * as THREE from "three"

import type { ModelView } from "@/lib/api"
import { parseAnchor } from "@/lib/model-assembly"

import { PartRig } from "./part-rig"
import { openPose } from "./view-motion"

/**
 * The ports that lie inside a model's body (docs/architecture/model-packs.md
 * → Ports inside the body): a camera's jack behind its cover. Such a port
 * shows no plug and no marker, and its cable starts where it enters the
 * body.
 *
 * Read from the model's own triangles, once per model and per open view, and
 * kept with it. A port is inside when everything straight out of its opening
 * runs into the body, and so does nearly everything to the sides of a plug
 * in it. A port a little deep - a cage, a recessed jack - looks straight
 * out, so it never is.
 */

/** What stands this close in front of a port is the port's own edge (m). */
const LIP_M = 0.003
/** How far out the middle of a plug is, at most (m). */
const PLUG_MIDDLE_M = 0.015
/** The opening of a port that names none (m). */
const OPENING_M = 0.01
/** The share of ways to the outside a port inside may have: the gap round a
 * lens is no opening for a plug. */
const GAPS = 0.25

/** The models that assembled copies were made of: a copy's chassis ports are
 * its model's. */
const sources = new WeakMap<THREE.Object3D, THREE.Object3D>()

export function copyOf(root: THREE.Object3D, source: THREE.Object3D) {
  sources.set(root, source)
}

const nameOf = (o: THREE.Object3D): string =>
  typeof o.userData.gltfName === "string" ? o.userData.gltfName : ""

/** The corners of every triangle drawn, in the model's frame; without the
 * dust caps and fillers, which go when something is plugged in. */
function trianglesOf(root: THREE.Object3D): Float32Array {
  const meshes: THREE.Mesh[] = []
  const walk = (o: THREE.Object3D) => {
    if (!o.visible || /^(cover|empty):/.test(nameOf(o))) return
    if (o instanceof THREE.Mesh) meshes.push(o)
    o.children.forEach(walk)
  }
  walk(root)
  const count = (g: THREE.BufferGeometry) =>
    g.index ? g.index.count : g.getAttribute("position").count
  let n = 0
  for (const m of meshes) n += count(m.geometry)
  const out = new Float32Array(n * 3)
  const v = new THREE.Vector3()
  let at = 0
  for (const m of meshes) {
    const g = m.geometry as THREE.BufferGeometry
    const pos = g.getAttribute("position")
    for (let i = 0, c = count(g); i < c; i++) {
      v.fromBufferAttribute(pos, g.index ? g.index.getX(i) : i)
      v.applyMatrix4(m.matrixWorld)
      out[at++] = v.x
      out[at++] = v.y
      out[at++] = v.z
    }
  }
  return out
}

interface Ray {
  from: THREE.Vector3
  /** How far along it the nearest triangle is; Infinity: none. */
  hit: number
}

/** The nearest hit of each ray, all going along `dir`. Both sides of a
 * triangle count: a shell is seen from within. */
function cast(tris: Float32Array, dir: THREE.Vector3, rays: Ray[]) {
  const n = dir.clone().normalize()
  const u = new THREE.Vector3(...(Math.abs(n.y) < 0.9 ? [0, 1, 0] : [1, 0, 0]))
    .cross(n)
    .normalize()
  const v = new THREE.Vector3().crossVectors(n, u)
  const flat = rays
    .map((ray) => ({
      ray,
      x: ray.from.dot(u),
      y: ray.from.dot(v),
      z: ray.from.dot(n),
    }))
    .sort((a, b) => a.x - b.x)
  for (let i = 0; i < tris.length; i += 9) {
    const x = (k: number) =>
      tris[i + k] * u.x + tris[i + k + 1] * u.y + tris[i + k + 2] * u.z
    const ax = x(0)
    const bx = x(3)
    const cx = x(6)
    const lo = Math.min(ax, bx, cx)
    const hi = Math.max(ax, bx, cx)
    if (hi < flat[0].x || lo > flat[flat.length - 1].x) continue
    const y = (k: number) =>
      tris[i + k] * v.x + tris[i + k + 1] * v.y + tris[i + k + 2] * v.z
    const ay = y(0)
    const by = y(3)
    const cy = y(6)
    const area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
    if (Math.abs(area) < 1e-18) continue
    for (const r of flat) {
      if (r.x < lo) continue
      if (r.x > hi) break
      const b = ((r.x - ax) * (cy - ay) - (cx - ax) * (r.y - ay)) / area
      const c = ((bx - ax) * (r.y - ay) - (r.x - ax) * (by - ay)) / area
      if (b < 0 || c < 0 || b + c > 1) continue
      const z = (k: number) =>
        tris[i + k] * n.x + tris[i + k + 1] * n.y + tris[i + k + 2] * n.z
      const d = (1 - b - c) * z(0) + b * z(3) + c * z(6) - r.z
      if (d > 0 && d < r.ray.hit) r.ray.hit = d
    }
  }
}

const AROUND = [-1, 0, 1].flatMap((x) =>
  [-1, 0, 1].flatMap((y) =>
    [-1, 0, 1].flatMap((z) =>
      x || y || z ? [new THREE.Vector3(x, y, z).normalize()] : []
    )
  )
)

interface Body {
  inside: Set<string>
  box: THREE.Box3
}

function measure(root: THREE.Object3D): Body {
  root.updateMatrixWorld(true)
  const ports: { name: string; frame: THREE.Matrix4; w: number; h: number }[] =
    []
  const seen = new Set<string>()
  root.traverse((o) => {
    const a = parseAnchor(nameOf(o))
    if (a?.kind !== "port" || seen.has(a.name)) return
    seen.add(a.name)
    ports.push({
      name: a.name,
      frame: o.matrixWorld,
      w: Number(o.userData.danbyte_w) || OPENING_M,
      h: Number(o.userData.danbyte_h) || OPENING_M,
    })
  })
  const inside = new Set<string>()
  const box = new THREE.Box3()
  if (!ports.length) return { inside, box }
  const tris = trianglesOf(root)
  const p = new THREE.Vector3()
  for (let i = 0; i < tris.length; i += 3)
    box.expandByPoint(p.set(tris[i], tris[i + 1], tris[i + 2]))

  // Straight out of each opening: its middle and four points of it. An
  // exported empty's arrow is its +Y, its up is -Z (port-plugs).
  const ways = new Map<string, { dir: THREE.Vector3; rays: Ray[] }>()
  const looks = ports.flatMap((port) => {
    const x = new THREE.Vector3()
    const out = new THREE.Vector3()
    const z = new THREE.Vector3()
    port.frame.extractBasis(x, out, z)
    x.normalize()
    out.normalize()
    z.normalize()
    const at = new THREE.Vector3().setFromMatrixPosition(port.frame)
    const start = at.clone().addScaledVector(out, LIP_M)
    // On the outside already: nothing can stand before it.
    if (!box.containsPoint(start)) return []
    const rays = [
      [0, 0],
      [-1, -1],
      [1, -1],
      [1, 1],
      [-1, 1],
    ].map(([i, j]): Ray => ({
      from: start
        .clone()
        .addScaledVector(x, i * port.w * 0.35)
        .addScaledVector(z, j * port.h * 0.35),
      hit: Infinity,
    }))
    const key = out
      .toArray()
      .map((c) => c.toFixed(3) + 0)
      .join()
    const way = ways.get(key)
    if (way) way.rays.push(...rays)
    else ways.set(key, { dir: out, rays: [...rays] })
    return [{ port, out, start, rays }]
  })
  for (const w of ways.values()) cast(tris, w.dir, w.rays)

  // Those with the body before them: is there a way out beside the plug?
  const shut = looks
    .filter((l) => l.rays.every((r) => r.hit < Infinity))
    .map((l) => ({
      ...l,
      from: l.start
        .clone()
        .addScaledVector(l.out, Math.min(PLUG_MIDDLE_M, l.rays[0].hit / 2)),
      tried: 0,
      free: 0,
    }))
  if (shut.length)
    for (const dir of AROUND) {
      const asked = shut
        .filter((s) => dir.dot(s.out) > -0.1)
        .map((s) => ({ s, ray: { from: s.from, hit: Infinity } }))
      if (!asked.length) continue
      cast(
        tris,
        dir,
        asked.map((a) => a.ray)
      )
      for (const { s, ray } of asked) {
        s.tried += 1
        if (ray.hit === Infinity) s.free += 1
      }
    }
  for (const s of shut) if (s.free <= s.tried * GAPS) inside.add(s.port.name)
  return { inside, box }
}

const bodies = new WeakMap<THREE.Object3D, Map<string, Body>>()

function bodyOf(root: THREE.Object3D, view: ModelView | null): Body {
  const source = sources.get(root) ?? root
  let known = bodies.get(source)
  if (!known) bodies.set(source, (known = new Map()))
  const key = view ? JSON.stringify(view) : ""
  let body = known.get(key)
  if (!body) {
    const copy = source.clone(true)
    if (view) new PartRig(copy).apply(openPose(view))
    known.set(key, (body = measure(copy)))
  }
  return body
}

/** The chassis ports of a model, by their anchor's name, that lie inside its
 * body: closed, or with `view` open. */
export function insidePorts(
  root: THREE.Object3D,
  view: ModelView | null = null
): ReadonlySet<string> {
  return bodyOf(root, view).inside
}

/** A hole a cable goes through: `pass:<name>`, its arrow the way out. A
 * gasket is on the way to one, inside. */
const PASS = /^pass:(?!gasket)./
/** The hole a model says is the usual one. */
const FIRST = "pass:cable:1"

/**
 * Where the cable of a port inside the body comes out of it, as the frame a
 * cord there would take (+Z on along the cable), in the model's own frame:
 * a `pass:` hole on the side `back` looks to, else one elsewhere, else the
 * point of the back right behind the port. Of several, `pass:cable:1`, else
 * the nearest.
 */
export function cableEntry(
  root: THREE.Object3D,
  port: string,
  back: THREE.Vector3
): THREE.Matrix4 | null {
  const source = sources.get(root) ?? root
  source.updateMatrixWorld(true)
  const inv = source.matrixWorld.clone().invert()
  let from: THREE.Vector3 | null = null
  const holes: { name: string; at: THREE.Vector3; out: THREE.Vector3 }[] = []
  source.traverse((o) => {
    const name = nameOf(o)
    const hole = PASS.test(name)
    if (!hole && (from || name !== `port:${port}`)) return
    const m = new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld)
    const at = new THREE.Vector3().setFromMatrixPosition(m)
    if (!hole) from = at
    else
      holes.push({
        name,
        at,
        out: new THREE.Vector3(0, 1, 0).transformDirection(m),
      })
  })
  if (!from) return null
  const port0 = from as THREE.Vector3
  const behind = holes.filter((h) => h.out.dot(back) > 0.7)
  const [hole] = (behind.length ? behind : holes).sort(
    (a, b) =>
      Number(b.name === FIRST) - Number(a.name === FIRST) ||
      a.at.distanceTo(port0) - b.at.distanceTo(port0)
  )
  const out = hole ? hole.out : back.clone().normalize()
  const at = hole ? hole.at : port0.clone()
  if (!hole) {
    const { box } = bodyOf(root, null)
    const corner = new THREE.Vector3(
      out.x > 0 ? box.max.x : box.min.x,
      out.y > 0 ? box.max.y : box.min.y,
      out.z > 0 ? box.max.z : box.min.z
    )
    at.addScaledVector(out, corner.sub(port0).dot(out))
  }
  const x = new THREE.Vector3(
    ...(Math.abs(out.y) < 0.9 ? [0, 1, 0] : [1, 0, 0])
  )
    .cross(out)
    .normalize()
  return new THREE.Matrix4()
    .makeBasis(x, new THREE.Vector3().crossVectors(out, x), out)
    .setPosition(at)
}
