import * as THREE from "three"

import type { MaterialTexture } from "@/lib/api"

/**
 * The surfaces of walls and ceilings (docs/architecture/floor-plans.md →
 * Walls and rooms): concrete, brick and the others are worked out in the
 * surface's shader from where a point lies, in real measures, so there are
 * no picture files and a brick is the same size on every wall.
 *
 * The geometry's own x runs along the wall, y up and z through it, or x and
 * z across a ceiling, in metres.
 */
const KIND: Record<MaterialTexture, number> = {
  plain: 0,
  concrete: 1,
  brick: 2,
  blocks: 3,
  drywall: 4,
  wood: 5,
  metal: 6,
  glass: 7,
  ceiling_tiles: 8,
}

/** How much of what lies behind glass it hides. */
const GLASS_OPACITY = 0.28

const PARS = `
uniform float uKind;
uniform float uGlow;
varying vec3 vMatPos;
varying vec3 vMatNormal;
float mHash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}
float mNoise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mHash(i), mHash(i + vec2(1.0, 0.0)), f.x),
             mix(mHash(i + vec2(0.0, 1.0)), mHash(i + vec2(1.0, 1.0)), f.x), f.y);
}
// Even grain: two sizes, turned, so that its cells don't show up close.
float mGrain(vec2 p) {
  vec2 q = mat2(0.8, 0.6, -0.6, 0.8) * p;
  return mNoise(q) * 0.6 + mNoise(q * 2.3 + 7.0) * 0.4;
}
// A line of half width h metres at every pitch: a pixel wide and fainter
// from afar, and gone before it would shimmer.
float mLine(float v, float pitch, float h, float px) {
  float w = max(h, px * 0.6);
  float d = abs(fract(v / pitch + 0.5) - 0.5) * pitch;
  float fall = (h / w) * (1.0 - smoothstep(pitch * 0.25, pitch * 0.6, px));
  return (1.0 - smoothstep(w - px * 0.5, w + px * 0.5, d)) * max(fall, 0.0);
}
// Stones of size s with joints, every other row moved by half.
vec2 mStones(vec2 p, vec2 s, float joint, vec2 px) {
  float row = floor(p.y / s.y);
  float x = p.x + 0.5 * s.x * mod(row, 2.0);
  float j = max(mLine(x, s.x, joint, px.x), mLine(p.y, s.y, joint, px.y));
  float far = smoothstep(s.y * 0.3, s.y, px.y);
  return vec2(j, mix(mHash(vec2(floor(x / s.x), row)), 0.5, far));
}
`

const COLOR = `
vec3 mN = abs(vMatNormal);
vec2 mP = mN.y > 0.5 ? vMatPos.xz : mN.z > 0.5 ? vMatPos.xy : vMatPos.zy;
vec2 mPx = max(fwidth(mP), vec2(1e-5));
float mFine = 1.0 - smoothstep(0.004, 0.02, max(mPx.x, mPx.y));
vec3 mBase = diffuseColor.rgb;
if (uKind < 1.5) {
  float n = mNoise(mP * 1.3) * 0.55 + mGrain(mP * 5.0) * 0.3 + mGrain(mP * 19.0) * 0.15;
  float grain = (mGrain(mP * 160.0) - 0.5) * mFine;
  float joint = max(mLine(mP.x, 2.4, 0.004, mPx.x), mLine(mP.y, 1.2, 0.004, mPx.y));
  vec2 cell = mod(mP, vec2(1.2, 0.6)) - vec2(0.6, 0.3);
  float tie = 1.0 - smoothstep(0.011, 0.014 + mPx.x, length(cell));
  mBase *= 0.84 + 0.32 * n + 0.14 * grain;
  mBase *= 1.0 - 0.3 * joint - 0.35 * tie * mFine;
} else if (uKind < 2.5) {
  vec2 s = mStones(mP, vec2(0.238, 0.067), 0.005, mPx);
  mBase *= 0.78 + 0.4 * s.y + 0.16 * (mGrain(mP * 90.0) - 0.5) * mFine;
  mBase = mix(mBase, vec3(0.55, 0.53, 0.49), s.x * 0.85);
} else if (uKind < 3.5) {
  vec2 s = mStones(mP, vec2(0.4, 0.2), 0.005, mPx);
  mBase *= 0.9 + 0.16 * s.y + 0.16 * (mGrain(mP * 120.0) - 0.5) * mFine;
  mBase *= 1.0 - 0.34 * s.x;
} else if (uKind < 4.5) {
  mBase *= 0.985 + 0.03 * mNoise(mP * 2.0);
  mBase *= 1.0 - 0.12 * mLine(mP.x, 1.2, 0.002, mPx.x);
} else if (uKind < 5.5) {
  float board = floor(mP.x / 0.14);
  float tone = mix(mHash(vec2(board, 3.0)), 0.5, smoothstep(0.04, 0.14, mPx.x));
  float grain = mNoise(vec2(mP.x * 70.0, mP.y * 2.2 + board * 7.0));
  mBase *= 0.84 + 0.2 * tone + 0.2 * (grain - 0.5) * mFine + 0.04;
  mBase *= 1.0 - 0.5 * mLine(mP.x, 0.14, 0.002, mPx.x);
} else if (uKind < 6.5) {
  float seam = mLine(mP.x, 0.3, 0.004, mPx.x);
  float brushed = (mNoise(vec2(mP.x * 260.0, mP.y * 3.0)) - 0.5) * mFine;
  mBase *= 0.97 + 0.08 * brushed;
  mBase *= 1.0 - 0.38 * seam;
} else if (uKind < 7.5) {
  float frame = mLine(mP.x, 1.2, 0.012, mPx.x);
  mBase = mix(mBase, vec3(0.06, 0.065, 0.07), frame);
  diffuseColor.a = mix(diffuseColor.a, 1.0, frame * 0.9);
} else {
  float bar = max(mLine(mP.x, 0.6, 0.012, mPx.x), mLine(mP.y, 0.6, 0.012, mPx.y));
  float pit = smoothstep(0.72, 0.8, mNoise(mP * 110.0)) * mFine;
  mBase *= 1.0 - 0.16 * pit;
  mBase = mix(mBase * 0.95, min(mBase * 1.12, vec3(1.0)), bar);
  float edge = max(mLine(mP.x + 0.014, 0.6, 0.0015, mPx.x), mLine(mP.y + 0.014, 0.6, 0.0015, mPx.y));
  mBase *= 1.0 - 0.45 * edge;
}
diffuseColor.rgb = mBase;
`

/** The material of a wall or ceiling with `texture`, in `color`. `glow`: its
 * share of light of its own, for a ceiling the room's lights stand above. */
export function surfaceMaterial(
  texture: MaterialTexture,
  color: string,
  glow = 0
): THREE.MeshStandardMaterial {
  const glass = texture === "glass"
  const metal = texture === "metal"
  const m = new THREE.MeshStandardMaterial({
    color,
    roughness: glass ? 0.1 : metal ? 0.5 : 0.92,
    metalness: metal ? 0.35 : 0,
    transparent: glass,
    opacity: glass ? GLASS_OPACITY : 1,
    depthWrite: !glass,
    emissive: new THREE.Color(glow ? color : "#000000"),
    emissiveIntensity: glow,
  })
  if (texture === "plain") return m
  m.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, {
      uKind: { value: KIND[texture] },
      uGlow: { value: glow },
    })
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        "#include <common>\nvarying vec3 vMatPos;\nvarying vec3 vMatNormal;"
      )
      .replace(
        "#include <begin_vertex>",
        "#include <begin_vertex>\nvMatPos = position;\nvMatNormal = normal;"
      )
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\n${PARS}`)
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>\n${COLOR}`
      )
      .replace(
        "#include <emissivemap_fragment>",
        "#include <emissivemap_fragment>\nif (uGlow > 0.0) totalEmissiveRadiance = diffuseColor.rgb * uGlow;"
      )
  }
  m.customProgramCacheKey = () => "building-material"
  return m
}

/** A ceiling over `outline` (x, z in metres) with its underside at y = 0: it
 * faces down and, `thick` metres up, out. Nothing faces up, so that the room
 * can still be looked into from above. */
export function ceilingGeometry(
  outline: readonly (readonly [number, number])[],
  thick: number
): THREE.BufferGeometry {
  const pts = outline.map(([x, z]) => new THREE.Vector2(x, z))
  // Ordered so that the sides face out.
  if (THREE.ShapeUtils.isClockWise(pts)) pts.reverse()
  const pos: number[] = []
  const normal: number[] = []
  const put = (p: [number, number, number][], n: [number, number, number]) => {
    for (const v of p) {
      pos.push(...v)
      normal.push(...n)
    }
  }
  for (const [a, b, c] of THREE.ShapeUtils.triangulateShape(pts, []))
    put(
      [pts[a], pts[b], pts[c]].map((p) => [p.x, 0, p.y]),
      [0, -1, 0]
    )
  if (thick > 0)
    pts.forEach((p, i) => {
      const q = pts[(i + 1) % pts.length]
      const len = Math.hypot(q.x - p.x, q.y - p.y)
      if (len < 1e-6) return
      const n: [number, number, number] = [
        (q.y - p.y) / len,
        0,
        -(q.x - p.x) / len,
      ]
      const [a, b] = [p, q].map((v) => [v.x, v.y] as const)
      put(
        [
          [a[0], 0, a[1]],
          [a[0], thick, a[1]],
          [b[0], thick, b[1]],
          [a[0], 0, a[1]],
          [b[0], thick, b[1]],
          [b[0], 0, b[1]],
        ],
        n
      )
    })
  const g = new THREE.BufferGeometry()
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3))
  g.setAttribute("normal", new THREE.Float32BufferAttribute(normal, 3))
  return g
}
