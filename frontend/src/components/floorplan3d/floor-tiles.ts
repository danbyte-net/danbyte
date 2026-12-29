import * as THREE from "three"

import { outlineContains } from "../floorplan/raised-floor-shape"
import type { Pt } from "../floorplan/raised-floor-shape"

/**
 * Raised-floor tiles (docs/architecture/floor-plans.md → 3D): the joints,
 * their soft bevel and the slots of a perforated tile are worked out in
 * the surface's shader, so a hall of ten thousand tiles is two triangles.
 */

/** A real tile's thickness: the floor's visible edge. */
export const TILE_THICK_M = 0.035

export interface TileFrame {
  /** Where a joint crossing lies (local x/z, metres). */
  origin: Pt
  /** Unit direction of the first axis; the second is square to it. */
  dir: Pt
  /** Tile size along both. */
  pitch: Pt
}

const FRAG_PARS = `
uniform vec2 uTileOrigin;
uniform vec2 uTileDir;
uniform vec2 uTilePitch;
uniform float uSlots;
varying vec2 vTileXZ;
varying vec3 vTileU;
varying vec3 vTileV;
`

/** `fall`: a joint is 3 mm. Further off it is drawn a pixel wide and
 * fainter, so the grid stays without shimmering. */
const FRAG_COLOR = `
vec2 tq = vTileXZ - uTileOrigin;
vec2 tuv = vec2(dot(tq, uTileDir), dot(tq, vec2(-uTileDir.y, uTileDir.x))) / uTilePitch;
vec2 tpx = max(fwidth(tuv) * uTilePitch, vec2(1e-5));
vec2 tf = fract(tuv);
vec2 tEdge = min(tf, 1.0 - tf) * uTilePitch;
vec2 tHalf = max(vec2(0.0015), tpx * 0.6);
vec2 tLine = 1.0 - smoothstep(tHalf - tpx * 0.5, tHalf + tpx * 0.5, tEdge);
vec2 tFall = max(0.0015 / tHalf, vec2(0.34));
tLine *= mix(tFall, vec2(0.05), smoothstep(vec2(0.06), vec2(0.3), tpx));
float tJoint = max(tLine.x, tLine.y);
if (uSlots > 0.5) {
  vec2 per = 0.84 * uTilePitch / vec2(12.0, 2.0);
  vec2 sq = (tf - 0.08) * uTilePitch / per;
  vec2 sd = vec2(0.24, 0.45) * per - abs(fract(sq) - 0.5) * per;
  vec2 cov = smoothstep(-tpx * 0.5, tpx * 0.5, sd);
  cov = mix(cov, vec2(0.48, 0.9), smoothstep(per * 0.4, per, tpx));
  vec2 within = step(vec2(0.08), tf) * step(tf, vec2(0.92));
  tJoint = max(tJoint, cov.x * cov.y * within.x * within.y);
}
diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.012), tJoint * 0.93);
// See-through floors keep their joints, so the tiles still read.
diffuseColor.a = max(diffuseColor.a, tJoint * 0.55);
`

const FRAG_NORMAL = `
vec2 tBev = (1.0 - smoothstep(vec2(0.0015), vec2(0.007), tEdge))
  * (1.0 - smoothstep(vec2(0.002), vec2(0.006), tpx));
vec2 tDir = mix(vec2(-1.0), vec2(1.0), step(0.5, tf));
normal = normalize(normal + 0.6 * (tBev.x * tDir.x * vTileU + tBev.y * tDir.y * vTileV));
`

/** The tiles' material over a surface lying in local x/z. */
export function tileMaterial(
  frame: TileFrame,
  slots: boolean
): THREE.MeshStandardMaterial {
  const m = new THREE.MeshStandardMaterial({
    roughness: 0.62,
    metalness: 0,
    side: THREE.DoubleSide,
  })
  drawTiles(m, frame, slots)
  return m
}

/** The same tiles without light, for a floor that is lifted: a film this
 * thin shows no shading, and it lies over everything that does. */
export function tileFilm(
  frame: TileFrame,
  slots: boolean,
  opacity: number
): THREE.MeshBasicMaterial {
  const m = new THREE.MeshBasicMaterial({
    side: THREE.DoubleSide,
    transparent: true,
    depthWrite: false,
    opacity,
  })
  drawTiles(m, frame, slots)
  return m
}

function drawTiles(m: THREE.Material, frame: TileFrame, slots: boolean): void {
  m.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, {
      uTileOrigin: { value: new THREE.Vector2(...frame.origin) },
      uTileDir: { value: new THREE.Vector2(...frame.dir) },
      uTilePitch: { value: new THREE.Vector2(...frame.pitch) },
      uSlots: { value: slots ? 1 : 0 },
    })
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
uniform vec2 uTileDir;
varying vec2 vTileXZ;
varying vec3 vTileU;
varying vec3 vTileV;`
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
vTileXZ = position.xz;
vTileU = normalize(mat3(modelViewMatrix) * vec3(uTileDir.x, 0.0, uTileDir.y));
vTileV = normalize(mat3(modelViewMatrix) * vec3(-uTileDir.y, 0.0, uTileDir.x));`
      )
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\n${FRAG_PARS}`)
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>\n${FRAG_COLOR}`
      )
      .replace(
        "#include <normal_fragment_maps>",
        `#include <normal_fragment_maps>\n${FRAG_NORMAL}`
      )
  }
  m.customProgramCacheKey = () => "raised-floor-tiles"
}

/**
 * The part of the room's slab left open under lifted floors: the loops to
 * cut and the islands standing inside them (slab with no raised floor
 * over it). `outlines`: each region's boundary, closed loops in metres. A
 * loop is drawn in by a hair, so that two floors side by side, or one
 * reaching the slab's edge, still leave a shape that can be filled.
 */
export function slabOpenings(outlines: readonly (readonly Pt[][])[]): {
  holes: Pt[][]
  islands: Pt[][]
} {
  const holes: Pt[][] = []
  const islands: Pt[][] = []
  for (const loops of outlines) {
    const rings = loops
      .map((l) => {
        const [a, z] = [l[0], l[l.length - 1]]
        return Math.hypot(a[0] - z[0], a[1] - z[1]) < 1e-6 ? l.slice(0, -1) : l
      })
      .filter((l) => l.length >= 3)
    rings.forEach((ring, i) => {
      const inside = rings.some(
        (o, j) => j !== i && ring.every((p) => outlineContains(o, p, 1e-6))
      )
      if (inside) {
        islands.push(ring)
        return
      }
      const cx = ring.reduce((s, p) => s + p[0], 0) / ring.length
      const cy = ring.reduce((s, p) => s + p[1], 0) / ring.length
      const k = 1 - 2e-4
      holes.push(ring.map(([x, y]) => [cx + (x - cx) * k, cy + (y - cy) * k]))
    })
  }
  return { holes, islands }
}

/** A floor of `outline` with `openings` cut out, flat in x/z and facing
 * up. Its uv run 0-1 over `size`, as a picture lies on it. */
export function openedFloor(
  outline: readonly Pt[],
  openings: ReturnType<typeof slabOpenings>,
  size: { w: number; d: number }
): THREE.BufferGeometry {
  // Shape (x, −z), so that turning it flat faces it up.
  const path = (pts: readonly Pt[]) =>
    pts.map(([x, z]) => new THREE.Vector2(x, -z))
  const shape = new THREE.Shape(path(outline))
  shape.holes = openings.holes.map((h) => new THREE.Path(path(h)))
  const g = new THREE.ShapeGeometry([
    shape,
    ...openings.islands.map((i) => new THREE.Shape(path(i))),
  ])
  g.rotateX(-Math.PI / 2)
  const pos = g.getAttribute("position")
  const uv = g.getAttribute("uv")
  for (let i = 0; i < pos.count; i++)
    uv.setXY(i, pos.getX(i) / size.w, 1 - pos.getZ(i) / size.d)
  return g
}
