import { toast } from "sonner"

import { apiErrorMessage } from "@/lib/api"
import { SaveStopped } from "@/lib/edit-conflict"
import { ProofCancelled } from "@/lib/prove"

// The one error toast for failed api() calls. Lives beside api.ts (not in
// it) because api.ts stays runtime-import-free and sonner is a runtime dep.
export function apiErrorToast(err: unknown, fallback?: string): string {
  // The person ended the save themselves (an edit conflict): nothing failed.
  // Nor when they closed the question who they are.
  if (err instanceof SaveStopped || err instanceof ProofCancelled) return ""
  const msg = apiErrorMessage(err, fallback)
  toast.error(msg)
  return msg
}
