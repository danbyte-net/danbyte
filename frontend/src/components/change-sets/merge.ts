import { api } from "@/lib/api"
import type { BackgroundRun, ChangeSet } from "@/lib/api"
import { followRun } from "@/lib/follow-run"

/** Merge a set the way its last review said, or throw why not. A large one
 * merges by itself, also when the page is left; `tell` hears how far it is. */
export async function mergeSet(
  id: string,
  body: Record<string, unknown>,
  tell: (done: number, all: number) => void
): Promise<void> {
  const out = await api<ChangeSet | { run: BackgroundRun }>(
    `/api/change-sets/${id}/merge/`,
    { method: "POST", body: JSON.stringify({ background: true, ...body }) }
  )
  if (!("run" in out)) return
  const all = out.run.total ?? 0
  tell(0, all)
  const run = await followRun(out.run, (r) => tell(r.done, all))
  if (run.state !== "done")
    throw new Error(run.detail || "The merge was cancelled.")
}
