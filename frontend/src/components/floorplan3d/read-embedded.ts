import * as THREE from "three"
import type {
  GLTFLoader,
  GLTFLoaderPlugin,
  GLTFParser,
} from "three/examples/jsm/loaders/GLTFLoader.js"

type ImageDef = {
  uri?: string
  bufferView?: number
  mimeType?: string
  extras?: object
}

/** The parts of three's parser used here; its types leave them out. */
type Internals = {
  json: { buffers?: { uri?: string }[]; images?: ImageDef[] }
  textureLoader: { isImageBitmapLoader?: boolean }
  sourceCache: Record<number, Promise<THREE.Texture> | undefined>
  loadBuffer: (index: number) => Promise<ArrayBuffer>
  loadImageSource: (index: number, loader: unknown) => Promise<THREE.Texture>
}

/**
 * Read what is inside a model file from its own bytes, without a request.
 *
 * three makes a `blob:` address of each texture in a .glb and fetches it, and
 * fetches the `data:` addresses of a self-contained .gltf. The shipped nginx
 * site's Content-Security-Policy has neither in connect-src, so the textures
 * were refused and the model drawn white. An upgrade doesn't touch the nginx
 * site, so the fetch goes instead.
 *
 * In browsers where three uses an <img>, textures load as before.
 */
export function readEmbedded(loader: GLTFLoader): GLTFLoader {
  return loader.register((parser: GLTFParser): GLTFLoaderPlugin => {
    const p = parser as unknown as Internals
    const loadBuffer = p.loadBuffer.bind(parser)
    p.loadBuffer = async (index) => {
      const uri = p.json.buffers?.[index]?.uri
      return uri?.startsWith("data:") ? dataBytes(uri) : loadBuffer(index)
    }
    const loadImageSource = p.loadImageSource.bind(parser)
    p.loadImageSource = (index, imageLoader) => {
      const def = p.json.images?.[index]
      if (
        !def ||
        (def.bufferView === undefined && !def.uri?.startsWith("data:")) ||
        !p.textureLoader.isImageBitmapLoader ||
        p.sourceCache[index]
      )
        return loadImageSource(index, imageLoader)
      // Where three looks first: a second use gets a clone of this one.
      return (p.sourceCache[index] = decode(parser, def))
    }
    return { name: "DANBYTE_read_embedded" }
  })
}

async function decode(
  parser: GLTFParser,
  def: ImageDef
): Promise<THREE.Texture> {
  const uri = def.uri ?? ""
  const type = def.mimeType ?? /^data:([^;,]*)/.exec(uri)?.[1]
  const bytes =
    def.bufferView === undefined
      ? dataBytes(uri)
      : ((await parser.getDependency(
          "bufferView",
          def.bufferView
        )) as ArrayBuffer)
  // The options of three's ImageBitmapLoader.
  const bitmap = await createImageBitmap(new Blob([bytes], { type }), {
    premultiplyAlpha: "none",
    colorSpaceConversion: "none",
  })
  const texture = new THREE.Texture(bitmap)
  texture.needsUpdate = true
  Object.assign(texture.userData, def.extras, { mimeType: type })
  return texture
}

/** The contents of a `data:` address. */
export function dataBytes(uri: string): ArrayBuffer {
  const comma = uri.indexOf(",")
  if (comma < 0) throw new Error("Not a data address.")
  const body = decodeURIComponent(uri.slice(comma + 1))
  const text = /;base64$/i.test(uri.slice(0, comma)) ? atob(body) : body
  return Uint8Array.from(text, (c) => c.charCodeAt(0)).buffer
}
