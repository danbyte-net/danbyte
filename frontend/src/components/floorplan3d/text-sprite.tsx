import { useEffect, useMemo } from "react"
import * as THREE from "three"

import { useTheme } from "@/components/theme-provider"

import { roomLook } from "./room-look"
import { useMaxAnisotropy } from "./texture-quality"

/** The room's plates' face: the system stack. */
export const ROOM_FONT = "ui-monospace, ui-sans-serif, system-ui, sans-serif"

/** Render text to a canvas texture (system font - no network fetch, so it's
 * airgap/CSP-safe, unlike drei's troika `<Text>`). Returns the texture plus
 * its pixel width/height so callers can size a plane to the text aspect. */
export function textTexture(
  text: string,
  {
    color = "#e4e4e7",
    background = "rgba(24,24,27,0.9)",
    /** A hairline round the plate, as the 2D plan's chips have. */
    border = "",
    fontPx = 44,
    /** The face; the room's plates use the system stack, port labels use
     * the app's own so they match the 2D faceplate. */
    fontFamily = ROOM_FONT,
    align = "left" as CanvasTextAlign,
    pad = 12,
    anisotropy = 4,
    /** Canvas pixels per texture pixel. Labels are small on screen but read at
     * a steep angle, where an undersampled canvas is exactly what makes a rack
     * name plate mushy - draw it at 2x and let mipmaps take it down. */
    scale = 2,
    /** Room left of the text (texture px before `scale`) for a glyph the
     * caller draws there - the readable names' icon. */
    lead = 0,
  } = {}
): { texture: THREE.CanvasTexture; w: number; h: number } {
  const font = `600 ${fontPx * scale}px ${fontFamily}`
  const canvas = document.createElement("canvas")
  const ctx = canvas.getContext("2d")!
  ctx.font = font
  const w =
    Math.ceil(ctx.measureText(text).width) + pad * scale * 2 + lead * scale
  const h = (fontPx + pad * 2) * scale
  canvas.width = w
  canvas.height = h
  ctx.font = font // reset (canvas resize clears state)
  ctx.fillStyle = background
  ctx.beginPath()
  ctx.roundRect(0, 0, w, h, 8 * scale)
  ctx.fill()
  if (border) {
    const lw = 2 * scale
    ctx.strokeStyle = border
    ctx.lineWidth = lw
    ctx.beginPath()
    ctx.roundRect(lw / 2, lw / 2, w - lw, h - lw, 8 * scale - lw / 2)
    ctx.stroke()
  }
  ctx.fillStyle = color
  ctx.textBaseline = "middle"
  ctx.textAlign = align
  ctx.fillText(
    text,
    align === "center" ? (w + lead * scale) / 2 : (pad + lead) * scale,
    h / 2 + 2 * scale
  )
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  texture.anisotropy = anisotropy
  return { texture, w, h }
}

/**
 * A FLAT text label lying in the scene (not billboarded), rendered as a
 * canvas-texture plane. Used for rack name plates, device names and U numbers
 * on the cabinet's front face: anchored to the hardware, they read cleanly
 * when you face the rack and - unlike sprites - never rotate to camera and
 * pile up in the aisle. The caller positions/rotates it (front face = rotate
 * π about Y so the text reads from the −Z aisle side).
 */
export function FaceLabel({
  text,
  position,
  rotation = [0, Math.PI, 0],
  heightM = 0.05,
  maxWidthM,
  align = "left",
  anchorX = "center",
  fontFamily,
  color,
  background,
}: {
  text: string
  position: [number, number, number]
  rotation?: [number, number, number]
  /** World height of the text band, in metres. */
  heightM?: number
  /** Widest the band may be: the height shrinks to keep the text inside
   * (a port label must never leave its marker). */
  maxWidthM?: number
  align?: CanvasTextAlign
  /** Where `position` sits on the band: its centre, or its left edge so the
   * band grows away from an anchor (a name plate starting at a rack edge). */
  anchorX?: "center" | "left"
  fontFamily?: string
  color?: string
  background?: string
}) {
  const anisotropy = useMaxAnisotropy()
  const { texture, aspect } = useMemo(() => {
    const t = textTexture(text, {
      align,
      color,
      background,
      anisotropy,
      ...(fontFamily ? { fontFamily } : {}),
    })
    return { texture: t.texture, aspect: t.w / t.h }
  }, [text, align, fontFamily, color, background, anisotropy])
  useEffect(() => () => texture.dispose(), [texture])
  const h = maxWidthM != null ? Math.min(heightM, maxWidthM / aspect) : heightM
  const w = h * aspect
  // A left anchor puts `position` at the band's start; the band then runs
  // along its local +x, which the π-about-Y rotation maps to world −x.
  const pos: [number, number, number] =
    anchorX === "left"
      ? [
          position[0] + (w / 2) * (rotation[1] ? -1 : 1),
          position[1],
          position[2],
        ]
      : position
  return (
    <mesh position={pos} rotation={rotation} raycast={() => null}>
      <planeGeometry args={[w, h]} />
      <meshBasicMaterial
        map={texture}
        transparent
        depthWrite={false}
        toneMapped={false}
      />
    </mesh>
  )
}

/**
 * A billboarded text label rendered into a canvas texture.
 *
 * Deliberately NOT drei's `<Text>`: troika loads its default font over the
 * network, which breaks airgapped deployments and the strict CSP. A 2D-canvas
 * sprite uses the system font stack, needs no fetch, and is plenty for rack
 * name plates.
 */
export function TextSprite({
  text,
  position,
  heightM = 0.22,
  color: colorProp,
  background: backgroundProp,
}: {
  text: string
  position: [number, number, number]
  /** World height of the label in metres. */
  heightM?: number
  color?: string
  background?: string
}) {
  // Same canvas painter as FaceLabel - one place that decides how crisp text
  // in the room is.
  const anisotropy = useMaxAnisotropy()
  // The room's plate in this theme unless the caller picks its own.
  const look = roomLook(useTheme().theme === "dark")
  const color = colorProp ?? look.plateText
  const background = backgroundProp ?? look.plate
  const border = backgroundProp ? "" : look.plateBorder
  const { texture, aspect } = useMemo(() => {
    const t = textTexture(text, { color, background, border, anisotropy })
    return { texture: t.texture, aspect: t.w / t.h }
  }, [text, color, background, border, anisotropy])
  useEffect(() => () => texture.dispose(), [texture])

  return (
    // raycast disabled: the label floats above the cabinet and would otherwise
    // swallow clicks meant for the rack/devices behind it (the raycaster hits
    // sprites even when they draw on top). depthTest stays ON so labels are
    // occluded naturally instead of bleeding through nearer cabinets.
    <sprite
      position={position}
      scale={[heightM * aspect, heightM, 1]}
      raycast={() => null}
    >
      <spriteMaterial map={texture} transparent toneMapped={false} />
    </sprite>
  )
}
