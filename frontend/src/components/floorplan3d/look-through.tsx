import { useEffect, useLayoutEffect, useMemo, useState } from "react"
import type { ReactNode } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import { Video } from "lucide-react"
import * as THREE from "three"

import { BarButton } from "@/components/map-toolbar"
import { cameraPose } from "@/components/floorplan/camera-pose"
import type { LensPose } from "@/components/floorplan/camera-pose"

import type { RigControls } from "./camera-rig"
import { sceneTileName } from "./world"
import type { ScenePayload, SceneTile } from "./world"

/**
 * "Look through": the room as the selected camera sees it, framed to its
 * lens. The room's own camera stands still meanwhile - this one is only
 * rendered with - so going back is where the reader was. In Edit the
 * picture follows the aim as it is changed.
 */

/** A wider lens is not a flat picture any more; it is shown this wide. */
export const FLAT_MAX_DEG = 120
/** Room round the picture, and for the bar under it (px). */
const PAD = 24
const BAR = 64
/** What is nearer than this is the camera's own dome (m). */
const NEAR_M = 0.12

const half = (deg: number) =>
  Math.tan((Math.min(deg, FLAT_MAX_DEG) * Math.PI) / 360)

type Picture = Record<"left" | "top" | "width" | "height", number>

/** The lens's picture in a canvas of `w` by `h` px, and the angle up and
 * down (degrees) that makes the canvas show it there. */
export function lensPicture(
  lens: Pick<LensPose, "h" | "v">,
  w: number,
  h: number
): { box: Picture; fov: number } {
  const aspect = half(lens.h) / half(lens.v)
  const height = Math.max(40, Math.min(h - 2 * BAR, (w - 2 * PAD) / aspect))
  const width = height * aspect
  return {
    box: { left: (w - width) / 2, top: (h - height) / 2, width, height },
    fov: (2 * Math.atan((half(lens.v) * h) / height) * 180) / Math.PI,
  }
}

/** The first lens of a tile's camera, where it is in the room. */
function lensOf(data: ScenePayload, tile: SceneTile): LensPose | null {
  const dev = tile.device
  if (!dev?.camera?.lenses.length) return null
  return (
    cameraPose(data, tile, {
      camera: dev.camera,
      size_mm: dev,
      u_height: dev.u_height,
    }).lenses.at(0) ?? null
  )
}

function LensCamera({
  lens,
  onPicture,
}: {
  lens: LensPose
  onPicture: (p: Picture) => void
}) {
  const controls = useThree((s) => s.controls) as unknown as RigControls | null
  const size = useThree((s) => s.size)
  const invalidate = useThree((s) => s.invalidate)
  const [camera] = useState(() => new THREE.PerspectiveCamera())
  useLayoutEffect(() => {
    if (!controls) return
    controls.enabled = false
    return () => {
      controls.enabled = true
    }
  }, [controls])
  useLayoutEffect(() => {
    const { box, fov } = lensPicture(lens, size.width, size.height)
    camera.position.set(...lens.eye)
    // A camera under a ceiling is fixed the other way up; its picture is
    // turned the right way round, as its own settings do.
    camera.up.set(...lens.up)
    if (lens.up[1] < 0) camera.up.negate()
    camera.lookAt(
      lens.eye[0] + lens.look[0],
      lens.eye[1] + lens.look[1],
      lens.eye[2] + lens.look[2]
    )
    camera.fov = fov
    camera.aspect = size.width / Math.max(1, size.height)
    camera.near = NEAR_M
    camera.far = 1000
    camera.updateProjectionMatrix()
    camera.updateMatrixWorld()
    onPicture(box)
    invalidate()
  }, [camera, lens, size.width, size.height, invalidate, onPicture])
  useEffect(() => () => invalidate(), [invalidate])
  // A priority of its own: it draws the frame instead of the room's camera.
  useFrame(({ gl, scene }) => gl.render(scene, camera), 1)
  return null
}

/** Escape goes back while a camera is looked through, before anything else
 * takes it. */
function useBackKey(on: boolean, back: () => void) {
  useEffect(() => {
    if (!on) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return
      e.preventDefault()
      e.stopImmediatePropagation()
      back()
    }
    window.addEventListener("keydown", onKey, true)
    return () => window.removeEventListener("keydown", onKey, true)
  }, [on, back])
}

/** The button for the selected tile when it is a camera with a lens, and the
 * view through it: `room` goes in the canvas, `hud` over it. */
export function useLookThrough(
  data: ScenePayload | undefined,
  tileId: string | null
): { on: boolean; room: ReactNode; hud: ReactNode } {
  const [through, setThrough] = useState<string | null>(null)
  const [picture, setPicture] = useState<Picture | null>(null)
  const tile = tileId ? data?.tiles.find((t) => t.id === tileId) : undefined
  const lens = useMemo(
    () => (data && tile ? lensOf(data, tile) : null),
    [data, tile]
  )
  const on = !!lens && through === tileId
  const [back] = useState(() => () => {
    setThrough(null)
    setPicture(null)
  })
  // Another object, or none: it does not start by itself later.
  useEffect(() => {
    if (through && !on) back()
  }, [through, on, back])
  useBackKey(on, back)
  if (!lens || !tile) return { on: false, room: null, hud: null }
  if (!on)
    return {
      on,
      room: null,
      hud: (
        <div className="absolute top-3 left-1/2 -translate-x-1/2">
          <BarButton
            className="bg-popover/95"
            onClick={() => setThrough(tile.id)}
          >
            <Video />
            Look through
          </BarButton>
        </div>
      ),
    }
  return {
    on,
    room: <LensCamera lens={lens} onPicture={setPicture} />,
    hud: (
      <div className="absolute inset-0 z-10 overflow-hidden" data-look-through>
        {picture && (
          <div
            className="absolute shadow-[0_0_0_9999px_rgb(0_0_0/0.55)]"
            style={picture}
          />
        )}
        <div className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-3 rounded-lg border border-border bg-popover px-3 py-1.5 text-[12px] whitespace-nowrap text-popover-foreground shadow-lg">
          <span className="font-medium">{sceneTileName(tile)}</span>
          <span className="num text-muted-foreground">
            {lens.h}° × {lens.v}°
          </span>
          <BarButton onClick={back}>Back</BarButton>
        </div>
      </div>
    ),
  }
}
