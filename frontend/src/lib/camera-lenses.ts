import type { DeviceTypeCamera } from "@/lib/api"

/** A device type's lenses (docs/dcim/device-catalog.md → Camera) as its form
 * holds them: text, blank for not given. */
export interface LensDraft {
  name: string
  fov_h: string
  fov_v: string
  fov_h_tele: string
  fov_v_tele: string
}

export const NEW_LENS: LensDraft = {
  name: "",
  fov_h: "",
  fov_v: "",
  fov_h_tele: "",
  fov_v_tele: "",
}

const text = (v: number | undefined) => (v == null ? "" : String(v))

export const lensDrafts = (
  camera: DeviceTypeCamera | null | undefined
): LensDraft[] =>
  (camera?.lenses ?? []).map((l) => ({
    name: l.name,
    fov_h: text(l.fov_h),
    fov_v: text(l.fov_v),
    fov_h_tele: text(l.fov_h_tele),
    fov_v_tele: text(l.fov_v_tele),
  }))

/** The `camera` block to save; a row nothing was typed in is left out. What
 * is missing in the others the server says. */
export function lensPayload(rows: readonly LensDraft[]) {
  const lenses = rows
    .map((r) =>
      Object.fromEntries(
        Object.entries(r).flatMap(([k, v]) => {
          const t = v.trim()
          return t ? [[k, k === "name" ? t : Number(t)]] : []
        })
      )
    )
    .filter((r) => Object.keys(r).length)
  return lenses.length ? ({ lenses } as unknown as DeviceTypeCamera) : null
}

/** One line for the type's page: `101° × 52°`, a zoom's far end after it. */
export function lensSummary(
  camera: DeviceTypeCamera | null | undefined
): string | null {
  if (!camera?.lenses.length) return null
  return camera.lenses
    .map((l) => {
      const wide = `${l.fov_h}° × ${l.fov_v}°`
      const tele =
        l.fov_h_tele != null ? ` to ${l.fov_h_tele}° × ${l.fov_v_tele}°` : ""
      const name = camera.lenses.length > 1 ? `${l.name}: ` : ""
      return name + wide + tele
    })
    .join(", ")
}
