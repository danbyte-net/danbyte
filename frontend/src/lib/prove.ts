import { setProofHandler, wantsProof } from "@/lib/api"
import type { ApiError, ProofReason } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"

// Prove it's you (auth_api/prove.py): the server refuses to show a stored
// secret until the person proved it in this browser session, less than five
// minutes ago. `proven` runs a request, and when it is refused for that
// reason asks once and runs it again.

/** The person closed the question: nothing failed. */
export class ProofCancelled extends Error {
  constructor() {
    super("Cancelled")
  }
}

export interface ProofQuestion extends ProofReason {
  /** What to do instead, for who has nothing to prove it with. */
  hint?: string
  done: () => void
  cancel: () => void
}

let ask: ((q: ProofQuestion) => void) | null = null
let waiting: Promise<void> | null = null

/** The one dialog (ProveDialogHost) registers itself. */
export function setProofAsker(fn: ((q: ProofQuestion) => void) | null) {
  ask = fn
  // Every write through lib/api.ts asks by itself; `proven` is for reads.
  setProofHandler(fn ? askForProof : null)
}

export function askForProof(
  why: ProofReason & { hint?: string } = {}
): Promise<void> {
  if (!ask) return Promise.reject(new Error("Reload the page and try again."))
  const show = ask
  // Two requests refused at once share one question.
  waiting ??= new Promise<void>((resolve, reject) =>
    show({
      to: why.to,
      counts: why.counts,
      hint: why.hint,
      done: resolve,
      cancel: () => reject(new ProofCancelled()),
    })
  ).finally(() => {
    waiting = null
  })
  return waiting
}

export async function proven<T>(run: () => Promise<T>): Promise<T> {
  try {
    return await run()
  } catch (err) {
    if (!wantsProof(err)) throw err
    await askForProof((err as ApiError).body as ProofReason)
  }
  return run()
}

/** For a mutation that may ask: closing the question is no error. */
export function toastUnlessCancelled(err: unknown) {
  if (!(err instanceof ProofCancelled)) apiErrorToast(err)
}
