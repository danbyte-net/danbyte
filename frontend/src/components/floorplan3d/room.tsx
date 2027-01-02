import { useEffect, useMemo, useState } from "react"
import * as THREE from "three"

import { useTheme } from "@/components/theme-provider"
import { mutesBasemap, muteRgb } from "@/components/floorplan/background-look"

import { mixHex } from "../floorplan/shapes"
import { outlineContains } from "../floorplan/raised-floor-shape"
import type { Pt, RaisedRegion } from "../floorplan/raised-floor-shape"
import { materialColor } from "@/lib/building-materials"
import { slabOutline } from "./building-math"
import { ceilingGeometry, surfaceMaterial } from "./building-material"
import { openedFloor, slabOpenings, tileMaterial } from "./floor-tiles"
import { gridFade, roomLook } from "./room-look"

import {
  cellToWorld,
  tileWorldPose,
  cellM,
  mm,
  type ScenePayload,
  type SceneTile,
} from "./world"

/** The room shell: floor slab, grid lines, optional blueprint texture, and
 * zone tiles painted flat on the floor. Everything static - one draw each.
 * `xray` ghosts the slab so underfloor runs read through. Zone patches are
 * deliberately inert: a first version made them clickable (isolate), and
 * every empty-floor click inside a zone hid the room instead of
 * deselecting - isolation lives on the rack HUD now. */
/** How many cells apart the 3D grid's lines are: one per cell up to 120
 * cells a side, then the smallest step that keeps it near 120 lines. */
export function gridStep(
  cellsWide: number,
  cellsDeep: number,
  maxLines = 120
): number {
  return Math.max(1, Math.ceil(Math.max(cellsWide, cellsDeep) / maxLines))
}

/** Grid lines that fade out with their distance from the camera (`near`
 * whole, `far` gone), so the grid is a soft guide where you look and never
 * a dense hatch across the whole slab. One draw, no per-frame work: the
 * shader reads the camera's position itself. */
function gridMaterial(
  color: string,
  opacity: number,
  near: number,
  far: number
) {
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    uniforms: {
      color: { value: new THREE.Color(color) },
      opacity: { value: opacity },
      near: { value: near },
      far: { value: far },
    },
    vertexShader: `
      varying vec3 vWorld;
      void main() {
        vec4 w = modelMatrix * vec4(position, 1.0);
        vWorld = w.xyz;
        gl_Position = projectionMatrix * viewMatrix * w;
      }`,
    fragmentShader: `
      uniform vec3 color;
      uniform float opacity;
      uniform float near;
      uniform float far;
      varying vec3 vWorld;
      void main() {
        float d = distance(vWorld, cameraPosition);
        float a = opacity * (1.0 - smoothstep(near, far, d));
        if (a < 0.004) discard;
        gl_FragColor = vec4(color, a);
        #include <colorspace_fragment>
      }`,
  })
}

export function Room({
  scene,
  xray = false,
  ceiling = false,
  drawingFloor = null,
  muted = true,
  slab = true,
  lifted,
  onFloor,
}: {
  scene: ScenePayload
  /** The raised floors that are see-through now: the slab, and a picture
   * on it, is open under them, or it would hide what is below. */
  lifted: readonly RaisedRegion<unknown>[]
  /** The background image muted, as Display > Muted background draws it
   * on the 2D plan. */
  muted?: boolean
  /** Draw the slab over the whole grid. Off on a building's level, where
   * the level's own outline (building.tsx `Slab`) is its floor: a level
   * framed on a site-sized map would otherwise float a slab the size of
   * the map over the ground. */
  slab?: boolean
  /** A click on a picture on the floor. In a building it must stop there,
   * or it would reach the level below. */
  onFloor?: () => void
  xray?: boolean
  /** The plan's CAD drawing rasterised for the floor (cad-layer.tsx
   * `useCadFloorImage`), with its placement. Takes the blueprint's place:
   * a plan has one background. */
  drawingFloor?: DrawingFloor | null
  /** Draw the ceiling plane - single-sided facing DOWN, so it encloses the
   * room from inside but never blocks the bird's-eye view (and it neither
   * casts nor receives shadow: the key light sits above it). */
  ceiling?: boolean
}) {
  const { plan } = scene
  const [w, d] = cellToWorld(plan, plan.grid_width, plan.grid_height)
  const dark = useTheme().theme === "dark"
  const look = roomLook(dark)
  const fade = gridFade(cellM(plan))
  const gridMat = useMemo(
    () => gridMaterial(look.grid, look.gridOpacity, fade.near, fade.far),
    [look.grid, look.gridOpacity, fade.near, fade.far]
  )
  useEffect(() => () => gridMat.dispose(), [gridMat])

  const floor = useMemo(
    () =>
      openedFloor(
        [
          [0, 0],
          [w, 0],
          [w, d],
          [0, d],
        ],
        slabOpenings(liftedOutlines(plan, lifted)),
        { w, d }
      ),
    [plan, lifted, w, d]
  )
  useEffect(() => () => floor.dispose(), [floor])

  const grid = useMemo(() => {
    const pts: number[] = []
    const c = cellM(plan)
    // Every cell near the camera (the lines fade out with distance); a
    // huge plan still skips some, to keep the line count sane.
    const step = gridStep(plan.grid_width, plan.grid_height, 1000)
    for (let x = 0; x <= plan.grid_width; x += step)
      pts.push(x * c, 0, 0, x * c, 0, d)
    for (let y = 0; y <= plan.grid_height; y += step)
      pts.push(0, 0, y * c, w, 0, y * c)
    const g = new THREE.BufferGeometry()
    g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3))
    return g
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan.grid_width, plan.grid_height, plan.cell_mm])

  // The slab's edge: a fine line round the floor, so the model reads as a
  // plate on the page rather than fading into it.
  const rim = useMemo(
    () =>
      new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(0, 0, 0),
        new THREE.Vector3(w, 0, 0),
        new THREE.Vector3(w, 0, d),
        new THREE.Vector3(0, 0, d),
      ]),
    [w, d]
  )
  useEffect(() => () => rim.dispose(), [rim])

  return (
    <group>
      <lineLoop geometry={rim} position={[0, 0.003, 0]} raycast={() => null}>
        <lineBasicMaterial color={look.wallEdge} transparent opacity={0.8} />
      </lineLoop>
      {/* Floor slab - ghosted in x-ray so the plenum reads from above. */}
      {slab && (
        <mesh geometry={floor} position={[0, -0.01, 0]} receiveShadow>
          {/* Keyed single material with explicit mode props - a same-type
            solid/ghost ternary is diffed in place and r3f resets removed
            props to 0 (transparent=0 breaks three's strict checks; see
            WallMesh). */}
          <meshStandardMaterial
            key={xray ? "ghost" : "solid"}
            color={look.slab}
            roughness={0.95}
            transparent={xray}
            opacity={xray ? 0.35 : 1}
            depthWrite={!xray}
          />
        </mesh>
      )}
      {/* Two layers
: the base map (on the ground level only - the server
          leaves it out elsewhere), then the floor drawing over it. */}
      {plan.base_map && (
        <Blueprint
          url={plan.base_map}
          w={w}
          d={d}
          floor={floor}
          opacity={(plan.map_opacity ?? 60) / 100}
          muted={muted && mutesBasemap(plan.basemap)}
          dark={dark}
          under
          onClick={onFloor}
        />
      )}
      {drawingFloor && plan.background_shown !== false && (
        <DrawingFloorMesh floor={drawingFloor} />
      )}
      {!drawingFloor && plan.background_image && (
        <Blueprint
          url={plan.background_image}
          w={w}
          d={d}
          floor={floor}
          opacity={plan.background_opacity / 100}
          muted={muted}
          dark={dark}
          onClick={onFloor}
        />
      )}
      {/* Grid lines a hair above the slab, fading with distance */}
      <lineSegments
        geometry={grid}
        material={gridMat}
        position={[0, 0.002, 0]}
        raycast={() => null}
      />
      {/* Zone tiles → translucent floor patches */}
      {scene.tiles
        .filter((t) => t.is_zone)
        .map((t) => (
          <ZonePatch
            key={t.id}
            plan={plan}
            tile={t}
            tileColor={look.tile}
            lifted={
              lifted.length > 0 &&
              lifted.some((r) =>
                r.pieces.some((p) =>
                  outlineContains(p, [t.x + t.w / 2, t.y + t.h / 2], 1e-6)
                )
              )
            }
          />
        ))}
      {ceiling && !xray && (
        // Faces DOWN, so it encloses the room from inside and never blocks
        // the bird's-eye. It also has to be light enough to SEE from below:
        // the key light sits above it, so the underside gets ambient only -
        // at near-black (#1c1c1f) it was indistinguishable from the empty
        // background and read as "the ceiling toggle does nothing".
        <Ceiling scene={scene} />
      )}
    </group>
  )
}

/** A ceiling with no material or color. */
const CEILING_COLOR = "#4b4b52"

/** Light from below while a ceiling is on show, as a floor throws it back:
 * the lights stand above the ceiling, so what hangs under it would be much
 * darker than the ceiling itself. */
const BOUNCE = 0.6

/** The ceiling over the building's outline, as thick as it is set. */
function Ceiling({ scene }: { scene: ScenePayload }) {
  const { plan } = scene
  const of = plan.ceiling_material ?? null
  const thick = mm(plan.ceiling_thickness_mm ?? of?.thickness_mm ?? 0)
  const geometry = useMemo(
    () =>
      ceilingGeometry(
        slabOutline(scene.walls, plan).map(([x, y]) => cellToWorld(plan, x, y)),
        thick
      ),
    [plan, scene.walls, thick]
  )
  const set = materialColor(plan.ceiling_color, of)
  const material = useMemo(
    () =>
      surfaceMaterial(
        of?.texture ?? "plain",
        set ?? CEILING_COLOR,
        set ? 0.16 : 0
      ),
    [of?.texture, set]
  )
  useEffect(() => () => geometry.dispose(), [geometry])
  useEffect(() => () => material.dispose(), [material])
  return (
    <>
      <hemisphereLight args={["#000000", "#ffffff", BOUNCE]} />
      <mesh
        geometry={geometry}
        material={material}
        position={[0, mm(plan.ceiling_mm), 0]}
        raycast={() => null}
      />
    </>
  )
}

/** Lifted regions' outer boundaries, in metres. */
export const liftedOutlines = (
  plan: ScenePayload["plan"],
  lifted: readonly RaisedRegion<unknown>[]
): Pt[][][] =>
  lifted.map((r) =>
    r.outline.map((l) => l.map(([x, y]) => cellToWorld(plan, x, y)))
  )

/** A zone 0.015 up: over a raised floor's top (0.012), so a cold aisle
 * drawn on a raised floor tints it instead of vanishing inside it. */
const ZONE_Y = 0.015

function ZonePatch({
  plan,
  tile,
  tileColor,
  lifted,
}: {
  plan: ScenePayload["plan"]
  tile: SceneTile
  tileColor: string
  /** It lies on a see-through raised floor. */
  lifted: boolean
}) {
  // Turned by its residual about its centre, as the 2D canvas draws it.
  const pose = tileWorldPose(plan, tile)
  const [x, z] = pose.centre
  const { w, d } = pose.footprint
  if (tile.perforated)
    return (
      <SlottedTiles
        at={[x, ZONE_Y, z]}
        rotY={pose.residualRotY}
        w={w}
        d={d}
        color={tile.color ? mixHex(tile.color, tileColor, 0.16) : tileColor}
        lifted={lifted}
      />
    )
  return (
    <mesh
      rotation={[-Math.PI / 2, 0, pose.residualRotY]}
      position={[x, ZONE_Y, z]}
    >
      <planeGeometry args={[w, d]} />
      <meshBasicMaterial
        color={tile.color || "#52525b"}
        transparent
        opacity={0.18}
      />
    </mesh>
  )
}

/** A zone of perforated tiles: slotted tiles of about 600 mm, a whole
 * number of them each way. */
function SlottedTiles({
  at,
  rotY,
  w,
  d,
  color,
  lifted,
}: {
  at: [number, number, number]
  rotY: number
  w: number
  d: number
  color: string
  lifted: boolean
}) {
  const { geometry, material } = useMemo(() => {
    const g = new THREE.PlaneGeometry(w, d)
    g.rotateX(-Math.PI / 2)
    return {
      geometry: g,
      material: tileMaterial(
        {
          origin: [-w / 2, -d / 2],
          dir: [1, 0],
          pitch: [
            w / Math.max(1, Math.round(w / 0.6)),
            d / Math.max(1, Math.round(d / 0.6)),
          ],
        },
        true
      ),
    }
  }, [w, d])
  useEffect(
    () => () => {
      geometry.dispose()
      material.dispose()
    },
    [geometry, material]
  )
  useEffect(() => {
    material.color.set(color)
    material.transparent = lifted
    material.opacity = lifted ? 0.14 : 1
    material.depthWrite = !lifted
    material.needsUpdate = true
  }, [material, color, lifted])
  return (
    <mesh
      geometry={geometry}
      material={material}
      position={at}
      rotation={[0, rotY, 0]}
      receiveShadow
    />
  )
}

/** A CAD drawing on the floor: a PNG of its visible layers, `sizeMm` before
 * rotation, centred on the placed box and turned by the plan rotation. */
export interface DrawingFloor {
  url: string
  /** The drawing's own size in mm, unrotated. */
  sizeMm: { width: number; height: number }
  /** Centre of the placed box on the plan, mm from the top-left corner. */
  centreMm: { x: number; y: number }
  rotation: number
  /** 0-1 */
  opacity: number
}

function DrawingFloorMesh({ floor }: { floor: DrawingFloor }) {
  const [texture, setTexture] = useState<THREE.Texture | null>(null)
  useEffect(() => {
    let disposed = false
    new THREE.TextureLoader().load(floor.url, (t) => {
      if (disposed) {
        t.dispose()
        return
      }
      t.colorSpace = THREE.SRGBColorSpace
      t.anisotropy = 8
      setTexture(t)
    })
    return () => {
      disposed = true
    }
  }, [floor.url])
  useEffect(() => () => texture?.dispose(), [texture])
  if (!texture) return null
  // The 2D plan turns the drawing clockwise on screen (y down); seen from
  // above with Z south that is a turn about +Y by minus the angle.
  return (
    <group
      position={[mm(floor.centreMm.x), 0.001, mm(floor.centreMm.y)]}
      rotation={[0, (-floor.rotation * Math.PI) / 180, 0]}
    >
      <mesh rotation={[-Math.PI / 2, 0, 0]} raycast={() => null}>
        <planeGeometry
          args={[mm(floor.sizeMm.width), mm(floor.sizeMm.height)]}
        />
        <meshBasicMaterial
          map={texture}
          transparent
          opacity={floor.opacity}
          depthWrite={false}
        />
      </mesh>
    </group>
  )
}

/** The uploaded blueprint (or the base map, `under` it), textured onto
 * the floor. Loaded manually (not useLoader) so a missing/broken image
 * degrades to the plain slab instead of suspending forever. */
export function Blueprint({
  url,
  w,
  d,
  opacity,
  muted,
  dark,
  under = false,
  floor,
  onClick,
}: {
  url: string
  /** What it lies on (`openedFloor`); left out, the whole rectangle. */
  floor?: THREE.BufferGeometry
  w: number
  d: number
  opacity: number
  muted: boolean
  dark: boolean
  /** The base map: drawn first, a hair lower, so the floor drawing lies
   * over it. */
  under?: boolean
  onClick?: () => void
}) {
  const [texture, setTexture] = useState<THREE.Texture | null>(null)
  useEffect(() => {
    let disposed = false
    const loader = new THREE.TextureLoader()
    loader.load(url, (t) => {
      if (disposed) {
        t.dispose()
        return
      }
      const img = t.image as HTMLImageElement | undefined
      const canvas = muted && img ? mutedCanvas(img, dark) : null
      let out: THREE.Texture = t
      if (canvas) {
        t.dispose()
        out = new THREE.CanvasTexture(canvas)
      }
      out.colorSpace = THREE.SRGBColorSpace
      out.anisotropy = 8
      setTexture(out)
    })
    return () => {
      disposed = true
    }
  }, [url, muted, dark])
  useEffect(() => () => texture?.dispose(), [texture])
  if (!texture) return null
  const y = under ? 0.0005 : 0.001
  return (
    <mesh
      geometry={floor}
      rotation={floor ? undefined : [-Math.PI / 2, 0, 0]}
      position={floor ? [0, y, 0] : [w / 2, y, d / 2]}
      renderOrder={under ? -1 : 0}
      onClick={
        onClick
          ? (e) => {
              e.stopPropagation()
              onClick()
            }
          : undefined
      }
    >
      {!floor && <planeGeometry args={[w, d]} />}
      <meshBasicMaterial
        map={texture}
        transparent
        opacity={opacity}
        // The picture's own colours, not tone-mapped into a grey wash.
        toneMapped={false}
        // A picture on the floor: it never hides what lies on it.
        depthWrite={false}
        polygonOffset
        polygonOffsetFactor={under ? -0.5 : -1}
        polygonOffsetUnits={under ? -1 : -2}
      />
    </mesh>
  )
}

/** The longest side a muted floor picture keeps (px): a site map can be
 * huge, and the floor never needs more. */
const MUTED_MAX_PX = 4096

/** The picture through the 2D plan's muted look, pixel by pixel
 * (background-look.tsx `muteRgb`), on a canvas. Null where a canvas has
 * no 2D context (a test's DOM). */
function mutedCanvas(
  img: HTMLImageElement | ImageBitmap,
  dark: boolean
): HTMLCanvasElement | null {
  const scale = Math.min(1, MUTED_MAX_PX / Math.max(img.width, img.height))
  const c = document.createElement("canvas")
  c.width = Math.max(1, Math.round(img.width * scale))
  c.height = Math.max(1, Math.round(img.height * scale))
  const ctx = c.getContext("2d", { willReadFrequently: true })
  if (!ctx) return null
  ctx.drawImage(img, 0, 0, c.width, c.height)
  const data = ctx.getImageData(0, 0, c.width, c.height)
  const px = data.data
  for (let i = 0; i < px.length; i += 4) {
    const [r, g, b] = muteRgb(px[i], px[i + 1], px[i + 2], dark)
    px[i] = r
    px[i + 1] = g
    px[i + 2] = b
  }
  ctx.putImageData(data, 0, 0)
  return c
}
