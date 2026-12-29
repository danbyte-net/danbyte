import * as THREE from "three"

/**
 * Bare metal without an environment. A metal has no colour of its own light:
 * it shows what it mirrors, so where there is nothing to mirror (the Flat
 * quality, or the moment before the environment is baked) three draws it
 * black. There it takes light as paint of its colour does. With an
 * environment nothing changes.
 *
 * In the shader, once for every material: models share their materials
 * between canvases, so they can't be changed for one of them.
 */
const CHUNK = "lights_physical_fragment"
export const METAL_LINE =
  "material.diffuseContribution = diffuseColor.rgb * ( 1.0 - metalnessFactor );"
const WITHOUT = `#ifdef USE_ENVMAP
	${METAL_LINE}
#else
	material.diffuseContribution = diffuseColor.rgb;
#endif`

export function lightBareMetal(): void {
  const chunk = THREE.ShaderChunk[CHUNK]
  if (!chunk.includes(WITHOUT))
    THREE.ShaderChunk[CHUNK] = chunk.replace(METAL_LINE, WITHOUT)
}
