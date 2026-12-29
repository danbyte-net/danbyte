import { settle } from "./cable-settle"
import type { SettleInput } from "./cable-settle"

/** Settles a rack's hanging cords off the page's own thread. */

export interface SettleJob {
  id: number
  input: SettleInput
  /** How long it may take (ms). */
  budget: number
}
export interface SettleAnswer {
  id: number
  points: Float32Array | null
}

const port = self as unknown as {
  onmessage: ((e: MessageEvent<SettleJob>) => void) | null
  postMessage: (a: SettleAnswer, transfer: Transferable[]) => void
}
port.onmessage = ({ data: { id, input, budget } }) => {
  const until = performance.now() + budget
  const points = settle(input, () => performance.now() > until)
  port.postMessage({ id, points }, points ? [points.buffer] : [])
}
