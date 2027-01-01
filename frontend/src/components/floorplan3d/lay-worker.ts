import { layFaces } from "./way-lay"
import type { LayFace } from "./way-lay"

/** Lays a rack's cables through its managers off the page's own thread. */
self.onmessage = (e: MessageEvent<LayFace[]>) => {
  self.postMessage([...layFaces(e.data)])
}
