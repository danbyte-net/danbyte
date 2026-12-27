import * as THREE from "three"
import { expect, it } from "vitest"

import { METAL_LINE, lightBareMetal } from "./bare-metal"

// Fails when a new three words the line differently: bare metal would then be
// black again at the Flat quality.
it("gives metal its own colour where there is nothing to mirror", () => {
  expect(THREE.ShaderChunk.lights_physical_fragment).toContain(METAL_LINE)
  lightBareMetal()
  const once = THREE.ShaderChunk.lights_physical_fragment
  expect(once).toContain("#ifdef USE_ENVMAP\n\t" + METAL_LINE)
  lightBareMetal()
  expect(THREE.ShaderChunk.lights_physical_fragment).toBe(once)
})
