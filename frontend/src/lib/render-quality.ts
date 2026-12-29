/**
 * 3D render-quality tiers: what the effects stack (shadows, ambient
 * occlusion, device-pixel ratio) is allowed to cost on this machine.
 *
 * Deliberately a PER-DEVICE setting (localStorage), not a plan preference -
 * the workstation's High must not follow the plan onto a weak laptop. And
 * deliberately three-free: the route imports this for its View-popover
 * control, and the 3D stack must stay in its own lazy chunk.
 */

/** `flat` is the escape hatch: no lights, no shadow pass, no environment
 * probe - every surface renders at its own colour. It exists so "is the light
 * rig what's slow?" is a question you can answer by clicking one menu item
 * instead of taking someone's word for it. */
export type RenderQuality = "flat" | "low" | "medium" | "high"
export type RenderQualitySetting = "auto" | RenderQuality

export const RENDER_QUALITY_SETTINGS = [
  "auto",
  "flat",
  "low",
  "medium",
  "high",
] as const satisfies readonly RenderQualitySetting[]

const STORAGE_KEY = "danbyte.3d.quality"

/**
 * Classify a WEBGL_debug_renderer_info string into a tier. Software
 * rasterisers get Low (shadows alone would slideshow them); known discrete
 * GPUs and Apple silicon get High; everything else - typically integrated
 * graphics behind an ANGLE string - gets Medium, nudged up on a hi-DPI
 * display since those ship on capable machines. Pure and unit-tested.
 */
export function classifyRenderer(renderer: string, dpr: number): RenderQuality {
  const r = renderer.toLowerCase()
  if (/swiftshader|llvmpipe|softpipe|software|microsoft basic render/.test(r))
    return "low"
  if (/nvidia|geforce|rtx|quadro|radeon|\brx\s?\d|apple m\d|arc\s?a\d/.test(r))
    return "high"
  return dpr >= 2 ? "high" : "medium"
}

let detected: RenderQuality | null = null

/** Probe the GPU once (cached) - the "auto" tier resolves through this. */
export function detectRenderQuality(): RenderQuality {
  if (detected) return detected
  let renderer = ""
  try {
    const canvas = document.createElement("canvas")
    const gl = canvas.getContext("webgl2") ?? canvas.getContext("webgl")
    if (gl) {
      // Modern browsers expose the real renderer via RENDERER; older ones
      // hide it behind the debug extension.
      const ext = gl.getExtension("WEBGL_debug_renderer_info") as {
        UNMASKED_RENDERER_WEBGL: number
      } | null
      renderer = String(
        gl.getParameter(ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER) ?? ""
      )
      gl.getExtension("WEBGL_lose_context")?.loseContext()
    }
  } catch {
    // Headless / test environments: fall through to the dpr heuristic.
  }
  detected = classifyRenderer(
    renderer,
    typeof window === "undefined" ? 1 : window.devicePixelRatio || 1
  )
  return detected
}

/** Above this many racks, Auto draws a room at Low. */
export const BIG_HALL_RACKS = 40

/**
 * The tier a room with this many racks is drawn at. Low = no shadows or AO
 * and a capped dpr, Medium = shadows, High = shadows and AO. Auto asks the
 * GPU once - and past BIG_HALL_RACKS falls back to Low: the shadow pass
 * draws the whole room again every frame, which a hundred cabinets of gear
 * make the dominant cost. A picked tier is the operator's call and stays.
 */
export function roomQuality(
  setting: RenderQualitySetting,
  racks = 0
): RenderQuality {
  if (setting !== "auto") return setting
  const own = detectRenderQuality()
  return racks > BIG_HALL_RACKS ? "low" : own
}

const CABLE_SCALE_KEY = "danbyte.floorplan3d.cableScale"
// A quarter to double life size: a cat6 jacket is 4.5 mm in radius, so the
// top end is an 18 mm tube - readable across an aisle without turning into
// a drainpipe - and the bottom a hairline on a hall view.
export const CABLE_SCALE_MIN = 0.25
export const CABLE_SCALE_MAX = 2

/** How much fatter than life the 3D room draws cables - a per-device
 * viewing preference like the quality tier, since it is about what reads on
 * this screen at this distance, not about the plan. 1 = real jacket size. */
export function storedCableScale(): number {
  try {
    const v = Number(window.localStorage.getItem(CABLE_SCALE_KEY))
    return v >= CABLE_SCALE_MIN && v <= CABLE_SCALE_MAX ? v : 1
  } catch {
    return 1
  }
}

export function storeCableScale(v: number): void {
  try {
    window.localStorage.setItem(CABLE_SCALE_KEY, String(v))
  } catch {
    // Storage full/blocked - the session keeps the in-memory choice.
  }
}

const CABLE_LOOK_KEY = "danbyte.floorplan3d.cableLook"
export type CableLook = "auto" | "tubes" | "lines"

/** How cables draw. "tubes": shaded tubes with a real jacket radius, whatever
 * the count. "lines": the screen-space line renderer for every run -
 * constant width at any distance, flat solid colour. "auto": tubes up to
 * the room's tube limit, lines past it. Per device. */
export function storedCableLook(): CableLook {
  try {
    const v = window.localStorage.getItem(CABLE_LOOK_KEY)
    return v === "tubes" || v === "lines" ? v : "auto"
  } catch {
    return "auto"
  }
}

export function storeCableLook(v: CableLook): void {
  try {
    window.localStorage.setItem(CABLE_LOOK_KEY, v)
  } catch {
    // Storage full/blocked - the session keeps the in-memory choice.
  }
}

/** The stored setting, sanitised - anything unrecognised reads as "auto". */
export function storedQualitySetting(): RenderQualitySetting {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    return RENDER_QUALITY_SETTINGS.includes(raw as RenderQualitySetting)
      ? (raw as RenderQualitySetting)
      : "auto"
  } catch {
    return "auto"
  }
}

export function storeQualitySetting(v: RenderQualitySetting): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, v)
  } catch {
    // Storage full/blocked - the session keeps the in-memory choice.
  }
}
