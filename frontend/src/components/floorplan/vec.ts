/** A point or a direction, as three numbers. */
export type Vec3 = [number, number, number]

export const add = (a: Vec3, b: Vec3, k = 1): Vec3 => [
  a[0] + b[0] * k,
  a[1] + b[1] * k,
  a[2] + b[2] * k,
]
export const sub = (a: Vec3, b: Vec3): Vec3 => add(a, b, -1)
export const scale = (a: Vec3, k: number): Vec3 => [
  a[0] * k,
  a[1] * k,
  a[2] * k,
]
export const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
export const cross = (a: Vec3, b: Vec3): Vec3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
]
export const unit = (a: Vec3): Vec3 => scale(a, 1 / (Math.hypot(...a) || 1))

/** `v` turned about the unit axis `k`, right-handed (rad). */
export function turned(v: Vec3, k: Vec3, rad: number): Vec3 {
  const c = Math.cos(rad)
  const s = Math.sin(rad)
  return add(add(scale(v, c), cross(k, v), s), k, dot(k, v) * (1 - c))
}
