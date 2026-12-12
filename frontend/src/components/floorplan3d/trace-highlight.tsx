import { useContext, useEffect, useMemo, useRef, useState } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import { Html } from "@react-three/drei"
import { useQuery } from "@tanstack/react-query"
import { ChevronLeft, ChevronRight, Scan } from "lucide-react"
import * as THREE from "three"

import { api } from "@/lib/api"
import type { TraceGraph } from "@/lib/api"
import { readCssColor } from "@/lib/css-color"
import { linearizeTrace, traceUrl } from "@/components/cable-trace-path"
import { useTheme } from "@/components/theme-provider"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

import { CableWaysContext, useWaySelected } from "./cable-ways-3d"
import { frameBox, viewDirection } from "./camera-math"
import { shiftIntoView } from "./keep-in-view"
import type { RigControls } from "./camera-rig"
import { prefersReducedMotion } from "./camera-motion"
import {
  meanFace,
  startSweep,
  SweepClock,
  traceBox,
  traceChain,
  traceHops,
  traceTubeGeometry,
} from "./trace-path"
import type { Face, TraceChain, TraceLink, TraceStop } from "./trace-path"
import { useTraceParts, useTraceView } from "./trace-store"
import type { TraceStore } from "./trace-store"
import type { Vec3 } from "./way-geometry"

/**
 * The traced cable, drawn as itself (docs/dcim/racks.md → Trace): its real
 * path as one tube in the trace colour, never thinner on screen than
 * `FLOOR_PX`, unlit so no shadow hides it.
 *
 * - **Two passes** over one merged geometry: the visible stretch solid and
 *   depth-tested; the stretch behind cabinets and gear again, see-through,
 *   only where something is in front of it (`GreaterDepth`) - so it shows
 *   both where the cable runs and that it is behind something.
 * - **Ends and hops**: a ring at each end port and at every panel the
 *   trace passes through, numbered; a short `device · port` label per end.
 * - **Motion**: on a pick one bright band runs A → B once (`SWEEP_MS`),
 *   asking for frames only while it runs; none under reduced motion.
 *
 * The layers that know the geometry put their stretches in the view's
 * `TraceStore` (the room's runs, each rack's ways); the cards ask it for
 * Fit and the hops.
 */
export function TraceHighlight() {
  const ctx = useContext(CableWaysContext)
  const store = ctx?.trace ?? null
  const selected = useWaySelected()
  const parts = useTraceParts(store)
  const link = useTraceLink(selected)

  // The cables the trace is made of: the layers put their stretches.
  useEffect(() => {
    if (!store) return
    const ids = new Set<string>()
    if (selected) {
      ids.add(selected)
      for (const c of link?.cables ?? []) if (c) ids.add(c)
    }
    store.setCables(ids)
  }, [store, selected, link])
  useEffect(() => () => store?.setCables([]), [store])

  const chain = useMemo(
    () => (selected ? traceChain(parts, link, selected) : null),
    [parts, link, selected]
  )
  const geometry = useMemo(
    () => (chain ? traceTubeGeometry(chain) : null),
    [chain]
  )
  useEffect(() => () => geometry?.dispose(), [geometry])

  const color = useTraceColor()
  const uniforms = useMemo(() => traceUniforms(), [])
  useEffect(() => {
    uniforms.uColor.value.set(color)
  }, [uniforms, color])
  const passes = useMemo(() => tracePasses(uniforms), [uniforms])
  useEffect(
    () => () => {
      passes.visible.dispose()
      passes.xray.dispose()
      passes.marker.dispose()
    },
    [passes]
  )

  const invalidate = useThree((s) => s.invalidate)
  // A change of colour or geometry is a frame of its own.
  useEffect(() => invalidate(), [invalidate, geometry, color])

  // ── the sweep: once per pick, frames only while it runs ─────────────────
  const clock = useRef(new SweepClock())
  const sweptFor = useRef<string | null>(null)
  useEffect(() => {
    if (!selected) {
      sweptFor.current = null
      clock.current.stop()
      return
    }
    if (!geometry || sweptFor.current === selected) return
    sweptFor.current = selected
    uniforms.uBand.value = sweepBand(chain?.length ?? 0)
    if (startSweep(clock.current, performance.now(), prefersReducedMotion()))
      invalidate()
  }, [selected, geometry, chain, uniforms, invalidate])

  const size = useThree((s) => s.size)
  useFrame(({ camera }) => {
    setScreenScale(uniforms, camera, size.height)
    const s = clock.current.tick(performance.now())
    uniforms.uSweep.value = s.at
    if (s.active) invalidate()
  })

  useTraceNav(store, chain, selected)

  if (!chain || !geometry) return null
  return (
    <group>
      <mesh
        geometry={geometry}
        material={passes.visible}
        renderOrder={TRACE_ORDER}
        raycast={noRaycast}
        frustumCulled={false}
      />
      <mesh
        geometry={geometry}
        material={passes.xray}
        renderOrder={TRACE_XRAY_ORDER}
        raycast={noRaycast}
        frustumCulled={false}
      />
      <TraceMarkers stops={chain.stops} material={passes.marker} />
      <TraceLabels stops={chain.stops} />
    </group>
  )
}

/** After the room's glass and ghosts (TRANSPARENT_ORDER, plugs). */
const TRACE_ORDER = 30
const TRACE_XRAY_ORDER = 31
const MARKER_ORDER = 32

/** The tube's least width on screen: 6 px across. */
export const FLOOR_PX = 3
/** The behind-something pass. */
export const XRAY_OPACITY = 0.35
/** Rings on screen (px across): ends, hops. */
const END_RING_PX = 26
const HOP_RING_PX = 20

/** The trace colour's token (styles.css): see the docs' Trace note. */
export const TRACE_TOKEN = "--syntax-number"
const TRACE_FALLBACK = "#a78bfa"

const noRaycast = () => null

/** The trace colour, following the theme. */
function useTraceColor(): string {
  const { theme } = useTheme()
  const [color, setColor] = useState(TRACE_FALLBACK)
  useEffect(() => {
    // After the theme provider has set the root's class.
    const id = requestAnimationFrame(() =>
      setColor(readCssColor(TRACE_TOKEN, TRACE_FALLBACK))
    )
    return () => cancelAnimationFrame(id)
  }, [theme])
  return color
}

/** The end-to-end trace through panels, when it is one line. */
function useTraceLink(cableId: string | null): TraceLink | null {
  const q = useQuery({
    queryKey: ["trace", "cable", cableId],
    queryFn: () => api<TraceGraph>(traceUrl("cable", cableId!)),
    enabled: !!cableId,
    staleTime: 30_000,
  })
  return useMemo(() => {
    if (!cableId || !q.data) return null
    return traceLinkOf(q.data, cableId)
  }, [q.data, cableId])
}

/** `linearizeTrace` as the chain wants it (null: a fan-out or no path). */
export function traceLinkOf(g: TraceGraph, cableId: string): TraceLink | null {
  const steps = linearizeTrace(g, cableId)
  if (!steps) return null
  const chips: TraceLink["chips"] = []
  const cables: TraceLink["cables"] = []
  for (const s of steps) {
    if (s.t === "chip")
      chips.push({
        device: s.chip.device,
        ports: s.chip.ports.map((p) => p.label || p.name),
      })
    else cables.push(s.seg.cableId)
  }
  return chips.length >= 2 && cables.length === chips.length - 1
    ? { chips, cables }
    : null
}

/** The sweep's half-width (share of the trace): about 15 cm of cable,
 * never under 6 % nor over 20 % of a short or long one. */
export function sweepBand(length: number): number {
  if (length <= 0) return 0.1
  return Math.min(0.2, Math.max(0.06, 0.15 / length))
}

// ── materials ───────────────────────────────────────────────────────────────

export interface TraceUniforms {
  [name: string]: THREE.IUniform
  uColor: THREE.IUniform<THREE.Color>
  uSweep: THREE.IUniform<number>
  uBand: THREE.IUniform<number>
  uFloorPx: THREE.IUniform<number>
  uPxScale: THREE.IUniform<number>
  uOrthoPx: THREE.IUniform<number>
}

export function traceUniforms(): TraceUniforms {
  return {
    uColor: { value: new THREE.Color(TRACE_FALLBACK) },
    uSweep: { value: -1 },
    uBand: { value: 0.1 },
    uFloorPx: { value: FLOOR_PX },
    uPxScale: { value: 0.001 },
    uOrthoPx: { value: 0 },
  }
}

/** World size of a screen pixel at unit depth (perspective) or anywhere
 * (orthographic), for the shaders' screen floor. Cheap; each frame. */
export function setScreenScale(
  u: TraceUniforms,
  camera: THREE.Camera,
  heightPx: number
): void {
  const h = Math.max(heightPx, 1)
  const ortho = camera as THREE.OrthographicCamera
  if (ortho.isOrthographicCamera) {
    u.uOrthoPx.value = (ortho.top - ortho.bottom) / ortho.zoom / h
    return
  }
  const fov = (camera as THREE.PerspectiveCamera).fov * (Math.PI / 180)
  u.uOrthoPx.value = 0
  u.uPxScale.value = (2 * Math.tan(fov / 2)) / h
}

const TUBE_VERTEX = /* glsl */ `
attribute vec3 aRing;
attribute float aRadius;
attribute float aT;
uniform float uFloorPx;
uniform float uPxScale;
uniform float uOrthoPx;
varying float vT;
varying vec3 vN;
varying vec3 vView;
void main() {
  vec4 c = modelViewMatrix * vec4(position, 1.0);
  float perPx = uOrthoPx > 0.0 ? uOrthoPx : max(-c.z, 0.0) * uPxScale;
  float r = max(aRadius, uFloorPx * perPx);
  vec4 mv = modelViewMatrix * vec4(position + aRing * r, 1.0);
  vN = normalize(normalMatrix * aRing);
  vView = -mv.xyz;
  vT = aT;
  gl_Position = projectionMatrix * mv;
}
`

const TUBE_FRAGMENT = /* glsl */ `
uniform vec3 uColor;
uniform float uOpacity;
uniform float uSweep;
uniform float uBand;
varying float vT;
varying vec3 vN;
varying vec3 vView;
void main() {
  float facing = abs(dot(normalize(vN), normalize(vView)));
  // Unlit, with just enough roundness to read as a cable.
  vec3 col = uColor * (0.6 + 0.4 * facing) + vec3(0.12) * pow(facing, 8.0);
  if (uSweep > -0.5) {
    float g = 1.0 - smoothstep(0.0, uBand, abs(vT - uSweep));
    col = mix(col, vec3(1.0), g * 0.85);
  }
  gl_FragColor = vec4(col, uOpacity);
  #include <colorspace_fragment>
}
`

const MARKER_VERTEX = /* glsl */ `
attribute vec3 iCenter;
attribute float iSize;
attribute float iKind;
uniform float uPxScale;
uniform float uOrthoPx;
varying vec2 vUv;
varying float vKind;
void main() {
  vec4 c = modelViewMatrix * vec4(iCenter, 1.0);
  float perPx = uOrthoPx > 0.0 ? uOrthoPx : max(-c.z, 0.0) * uPxScale;
  c.xy += position.xy * iSize * 0.5 * perPx;
  vUv = position.xy;
  vKind = iKind;
  gl_Position = projectionMatrix * c;
}
`

const MARKER_FRAGMENT = /* glsl */ `
uniform vec3 uColor;
varying vec2 vUv;
varying float vKind;
void main() {
  float r = length(vUv);
  if (r > 1.0) discard;
  float aa = fwidth(r) * 1.5;
  float ring = smoothstep(0.52 - aa, 0.52 + aa, r) * (1.0 - smoothstep(0.74 - aa, 0.74 + aa, r));
  float edge = smoothstep(0.74 - aa, 0.74 + aa, r) * (1.0 - smoothstep(0.84 - aa, 0.84 + aa, r));
  float halo = (1.0 - smoothstep(0.84, 1.0, r)) * 0.22;
  float core = vKind < 0.5 ? 1.0 - smoothstep(0.24 - aa, 0.24 + aa, r) : 0.0;
  vec3 col = uColor;
  float a = max(ring, core);
  // A dark rim, so the ring reads on a pale wall as on a dark rack.
  col = mix(col, vec3(0.04), edge * (1.0 - a));
  a = max(a, max(edge * 0.75, halo));
  gl_FragColor = vec4(col, a);
  #include <colorspace_fragment>
}
`

/** The trace's three materials over shared uniforms: the visible pass,
 * the behind-something pass, and the rings. */
export function tracePasses(u: TraceUniforms): {
  visible: THREE.ShaderMaterial
  xray: THREE.ShaderMaterial
  marker: THREE.ShaderMaterial
} {
  const visible = new THREE.ShaderMaterial({
    uniforms: { ...u, uOpacity: { value: 1 } },
    vertexShader: TUBE_VERTEX,
    fragmentShader: TUBE_FRAGMENT,
    depthTest: true,
    depthWrite: true,
  })
  // Only where the tube is BEHIND what is already drawn: the room's opaque
  // gear wrote its depth first, so a fragment further than it is hidden -
  // drawn faint, over it. Not depthTest off: that would lay the faint pass
  // over the solid one too.
  const xray = new THREE.ShaderMaterial({
    uniforms: { ...u, uOpacity: { value: XRAY_OPACITY } },
    vertexShader: TUBE_VERTEX,
    fragmentShader: TUBE_FRAGMENT,
    transparent: true,
    depthTest: true,
    depthWrite: false,
    depthFunc: THREE.GreaterDepth,
  })
  const marker = new THREE.ShaderMaterial({
    uniforms: u,
    vertexShader: MARKER_VERTEX,
    fragmentShader: MARKER_FRAGMENT,
    transparent: true,
    depthTest: false,
    depthWrite: false,
  })
  return { visible, xray, marker }
}

// ── ends and hops ───────────────────────────────────────────────────────────

/** The rings: one instanced quad each, billboarded in the shader. */
function TraceMarkers({
  stops,
  material,
}: {
  stops: readonly TraceStop[]
  material: THREE.ShaderMaterial
}) {
  const geometry = useMemo(() => markerGeometry(stops), [stops])
  useEffect(() => () => geometry?.dispose(), [geometry])
  if (!geometry) return null
  return (
    <mesh
      geometry={geometry}
      material={material}
      renderOrder={MARKER_ORDER}
      raycast={noRaycast}
      frustumCulled={false}
    />
  )
}

/** The rings' instanced quads (null: no stop is placed). */
export function markerGeometry(
  stops: readonly TraceStop[]
): THREE.InstancedBufferGeometry | null {
  const placed = stops.filter((s) => s.at)
  if (!placed.length) return null
  const g = new THREE.InstancedBufferGeometry()
  g.setAttribute(
    "position",
    new THREE.Float32BufferAttribute(
      [-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0],
      3
    )
  )
  g.setIndex([0, 1, 2, 0, 2, 3])
  g.setAttribute(
    "iCenter",
    new THREE.InstancedBufferAttribute(
      new Float32Array(placed.flatMap((s) => s.at!)),
      3
    )
  )
  g.setAttribute(
    "iSize",
    new THREE.InstancedBufferAttribute(
      new Float32Array(
        placed.map((s) => (s.kind === "end" ? END_RING_PX : HOP_RING_PX))
      ),
      1
    )
  )
  g.setAttribute(
    "iKind",
    new THREE.InstancedBufferAttribute(
      new Float32Array(placed.map((s) => (s.kind === "end" ? 0 : 1))),
      1
    )
  )
  g.instanceCount = placed.length
  return g
}

/** A label per end (`device · port`) and a number per hop, hidden while
 * their spot is off screen and kept inside the view while it is on. The
 * labels render in drei's own DOM root, outside the canvas's React tree,
 * so this frame callback - not a hook in them - places them. */
/** Between two labels that would sit on each other (px). */
const LABEL_GAP_PX = 2

function TraceLabels({ stops }: { stops: readonly TraceStop[] }) {
  const placed = useMemo(() => stops.filter((s) => s.at), [stops])
  const refs = useRef<(HTMLDivElement | null)[]>([])
  const last = useRef<string>("")
  const v = useMemo(() => new THREE.Vector3(), [])
  const gl = useThree((s) => s.gl)
  const invalidate = useThree((s) => s.invalidate)
  useFrame(({ camera }) => {
    // Only when the view or the labels changed.
    const key = `${camera.matrixWorld.elements.join(",")}|${camera.projectionMatrix.elements[0]}|${placed.length}`
    if (key === last.current) return
    last.current = key
    const bounds = gl.domElement.getBoundingClientRect()
    const shown: { el: HTMLDivElement; r: DOMRect }[] = []
    placed.forEach((s, i) => {
      const el = refs.current[i]
      if (!el) {
        // Its DOM root has not rendered yet: again next frame.
        last.current = ""
        invalidate()
        return
      }
      v.set(...s.at!).project(camera)
      const on =
        v.z > -1 && v.z < 1 && Math.abs(v.x) <= 1.02 && Math.abs(v.y) <= 1.02
      el.style.visibility = on ? "visible" : "hidden"
      el.style.transform = ""
      if (!on) return
      const r = el.getBoundingClientRect()
      if (!r.width) {
        // Not laid out yet: measure again next frame.
        last.current = ""
        invalidate()
        return
      }
      shown.push({ el, r })
    })
    // Top to bottom: a label over one above it steps down below it, then
    // all come back inside the canvas from any edge they cross.
    shown.sort((a, b) => a.r.top - b.r.top)
    const done: { left: number; right: number; top: number; bottom: number }[] =
      []
    for (const { el, r } of shown) {
      let dy = 0
      for (const o of done)
        if (
          r.left < o.right &&
          r.right > o.left &&
          r.top + dy < o.bottom &&
          r.bottom + dy > o.top
        )
          dy = o.bottom + LABEL_GAP_PX - r.top
      const box = {
        left: r.left,
        right: r.right,
        top: r.top + dy,
        bottom: r.bottom + dy,
      }
      const d = shiftIntoView(box, bounds)
      done.push({
        left: box.left + d.x,
        right: box.right + d.x,
        top: box.top + d.y,
        bottom: box.bottom + d.y,
      })
      if (d.x || dy + d.y)
        el.style.transform = `translate(${d.x}px, ${dy + d.y}px)`
    }
  })
  return (
    <>
      {placed.map((s, i) => (
        <Html
          key={`${s.name}|${i}`}
          position={s.at!}
          zIndexRange={[15, 0]}
          style={{ pointerEvents: "none" }}
        >
          <div
            ref={(el) => {
              refs.current[i] = el
            }}
          >
            {s.kind === "end" ? (
              <div className="ml-3.5 flex max-w-64 -translate-y-1/2 items-center gap-1.5 rounded-md border border-border bg-popover/95 px-1.5 py-0.5 text-[11px] whitespace-nowrap text-popover-foreground shadow-md">
                <span className="font-semibold">{s.name}</span>
                <span className="min-w-0 truncate font-mono">
                  {[s.device, s.port].filter(Boolean).join(" · ")}
                </span>
              </div>
            ) : (
              <div className="num ml-3 -translate-y-1/2 rounded-md border border-border bg-popover/95 px-1 text-[10px] leading-4 font-semibold text-popover-foreground shadow-md">
                {s.name}
              </div>
            )}
          </div>
        </Html>
      ))}
    </>
  )
}

// ── the camera ──────────────────────────────────────────────────────────────

/** Which way the trace's ends face, when they face about one way (a
 * trace in one rack, or between racks facing one aisle): the fit looks at
 * their ports, not at the backs of the racks. */
function endsFacing(chain: TraceChain): Face | null {
  return meanFace(
    chain.stops.filter((s) => s.kind === "end").map((s) => s.face)
  )
}

/** How much room a hop gets round it when the camera steps to it (m). */
const HOP_FRAME_M = 0.3
/** Stepping to a hop looks at its panel from a little above (rad). */
const HOP_ELEVATION = 0.25

/** Answer the cards' Fit and hop steps, and tell them what there is. */
function useTraceNav(
  store: TraceStore | null,
  chain: TraceChain | null,
  selected: string | null
) {
  const camera = useThree((s) => s.camera)
  const controls = useThree((s) => s.controls) as unknown as RigControls | null
  const size = useThree((s) => s.size)
  const at = useRef(-1)
  const hops = useMemo(() => (chain ? traceHops(chain.stops) : []), [chain])
  const drawn = !!chain?.pieces.length
  // A new trace starts before its first hop; a trace whose stretches
  // re-route (cords appearing up close) keeps its place.
  useEffect(() => {
    at.current = -1
  }, [selected])
  useEffect(() => {
    if (!store) return
    if (at.current >= hops.length) at.current = -1
    const report = () =>
      store.report({
        drawn,
        hops: hops.length,
        at: at.current,
        label:
          at.current >= 0 && hops[at.current]
            ? [hops[at.current].device, hops[at.current].port]
                .filter(Boolean)
                .join(" · ")
            : "",
      })
    const fly = (
      min: Vec3,
      max: Vec3,
      margin: number,
      facing: [number, number] | null = null,
      low = true
    ) => {
      if (!controls?.flyTo) return
      const fwd = camera.getWorldDirection(new THREE.Vector3())
      // Keep the operator's angle, within a pleasant range - from in
      // front of the ports where they face one way, a little above for a
      // hop.
      const elev =
        facing && low
          ? HOP_ELEVATION
          : Math.min(0.9, Math.max(0.15, Math.asin(-fwd.y)))
      const heading: Vec3 = facing
        ? [-facing[0], 0, -facing[1]]
        : [fwd.x, fwd.y, fwd.z]
      const dir = viewDirection(heading, elev)
      const persp = camera as THREE.PerspectiveCamera
      const fovY = (persp.fov * Math.PI) / 180
      const to = frameBox(min, max, dir, fovY, size.width / size.height, {
        margin,
        minDist: 0.35,
      })
      controls.flyTo(
        new THREE.Vector3(...to.position),
        new THREE.Vector3(...to.target)
      )
    }
    store.setNav({
      fit: () => {
        const box = chain ? traceBox(chain) : null
        if (!box) return
        at.current = -1
        fly(box.min, box.max, 1.5, chain ? endsFacing(chain) : null, false)
        report()
      },
      step: (dir) => {
        if (!hops.length) return
        const n = hops.length
        at.current =
          at.current < 0 ? (dir > 0 ? 0 : n - 1) : (at.current + dir + n) % n
        const hop = hops[at.current]
        const p = hop.at!
        const m = HOP_FRAME_M
        fly(
          [p[0] - m, p[1] - m, p[2] - m],
          [p[0] + m, p[1] + m, p[2] + m],
          1.1,
          hop.face
        )
        report()
      },
    })
    report()
    return () => store.setNav(null)
  }, [store, chain, hops, drawn, camera, controls, size])
  useEffect(
    () => () => store?.report({ drawn: false, hops: 0, at: -1, label: "" }),
    [store]
  )
}

// ── the cards' controls ─────────────────────────────────────────────────────

/** Fit, and with hops ‹ n/m › to step the camera through them - for a
 * card outside the canvas. Nothing while nothing of the trace is drawn. */
export function TraceControls({
  store,
  className,
}: {
  store: TraceStore | null | undefined
  className?: string
}) {
  const view = useTraceView(store)
  if (!store || !view.drawn) return null
  return (
    <div className={cn("flex items-center gap-1", className)}>
      <Button variant="outline" size="xs" onClick={() => store.fit()}>
        <Scan /> Fit
      </Button>
      {view.hops > 0 && (
        <>
          <Button
            variant="outline"
            size="icon-xs"
            aria-label="Previous hop"
            onClick={() => store.step(-1)}
          >
            <ChevronLeft />
          </Button>
          <span className="num px-0.5 text-[11px] whitespace-nowrap text-muted-foreground">
            {view.at >= 0
              ? `Hop ${view.at + 1}/${view.hops}`
              : `${view.hops} hop${view.hops === 1 ? "" : "s"}`}
          </span>
          <Button
            variant="outline"
            size="icon-xs"
            aria-label="Next hop"
            onClick={() => store.step(1)}
          >
            <ChevronRight />
          </Button>
        </>
      )}
    </div>
  )
}

/** The hop the camera is at, under the controls (nothing at none). */
export function TraceHopLabel({
  store,
}: {
  store: TraceStore | null | undefined
}) {
  const view = useTraceView(store)
  if (!view.label) return null
  return (
    <div className="mt-1 max-w-64 truncate font-mono text-[11px] text-muted-foreground">
      {view.label}
    </div>
  )
}

/** The room's trace card: Fit and the hops, while a trace is drawn. The
 * cable itself is on its panel. */
export function TraceCard({
  store,
  className,
}: {
  store: TraceStore | null | undefined
  className?: string
}) {
  const view = useTraceView(store)
  if (!store || !view.drawn) return null
  return (
    <div
      className={cn(
        "pointer-events-auto absolute z-10 rounded-md border border-border bg-popover/95 px-2 py-1.5 text-xs text-popover-foreground shadow-md",
        className
      )}
    >
      <div className="flex items-center gap-2">
        <span className="font-semibold">Trace</span>
        <TraceControls store={store} />
      </div>
      <TraceHopLabel store={store} />
    </div>
  )
}
