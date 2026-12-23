import { ApiError } from "@/lib/api"

// Prove it's you (auth_api/prove.py): the server refuses to show a stored
// secret until the person proved it in this browser session, less than five
// minutes ago. `proven` runs a request, and when it is refused for that
// reason asks once and runs it again.

/** The person closed the question: nothing failed. */
export class ProofCancelled extends Error {}

function needsProof(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    err.status === 403 &&
    (err.body as { code?: unknown } | null)?.code === "proof_required"
  )
}

export interface ProofQuestion {
  done: () => void
  cancel: () => void
}

let ask: ((q: ProofQuestion) => void) | null = null
let waiting: Promise<void> | null = null

/** The one dialog (ProveDialogHost) registers itself. */
export function setProofAsker(fn: ((q: ProofQuestion) => void) | null) {
  ask = fn
}

function askForProof(): Promise<void> {
  if (!ask) return Promise.reject(new Error("Reload the page and try again."))
  const show = ask
  // Two requests refused at once share one question.
  waiting ??= new Promise<void>((resolve, reject) =>
    show({ done: resolve, cancel: () => reject(new ProofCancelled()) })
  ).finally(() => {
    waiting = null
  })
  return waiting
}

export async function proven<T>(run: () => Promise<T>): Promise<T> {
  try {
    return await run()
  } catch (err) {
    if (!needsProof(err)) throw err
  }
  await askForProof()
  return run()
}
