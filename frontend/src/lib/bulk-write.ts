// A bulk edit or delete of any size. Up to one call's worth goes in one call;
// a longer selection goes to the server whole, which works it off as a
// background run (api/bulk_runs.py) - so it finishes even when the page is
// left. Where the server can't (no job queue, or a list whose rows another
// server has to let go first) it falls back to consecutive calls.

import { api, ApiError } from "@/lib/api"
import type { BackgroundRun, BackgroundRunDetail } from "@/lib/api"
import {
  BatchFailure,
  batchCount,
  IDS_PER_CALL,
  runBatches,
} from "@/lib/bulk-batches"
import type { BatchProgress } from "@/lib/bulk-batches"
import { followRun } from "@/lib/follow-run"

/** What every bulk endpoint may answer; each uses its own part. */
export interface BulkAnswer {
  updated: number
  deleted: number
  deleted_ids: string[]
  skipped: { id: string; name: string; reason: string }[]
  impact: { label: string; count: number }[]
  dry_run: boolean
}

/**
 * POST `body` with `ids` to a `bulk-update/` or `bulk-delete/`. The answers
 * read like {@link runBatches}'s, and so does a stop part-way: a
 * {@link BatchFailure} holding what went through.
 */
export async function bulkWrite<TAnswer extends object = BulkAnswer>(
  path: string,
  ids: readonly string[],
  body: Record<string, unknown> = {},
  onProgress?: (progress: BatchProgress) => void,
  size = IDS_PER_CALL
): Promise<TAnswer[]> {
  const post = <T>(part: readonly string[], more: object = {}) =>
    api<T>(path, {
      method: "POST",
      body: JSON.stringify({ ids: part, ...body, ...more }),
    })
  if (ids.length <= size) return [await post<TAnswer>(ids)]

  let run: BackgroundRun
  try {
    const out = await post<{ run?: BackgroundRun }>(ids, { background: true })
    // An endpoint that knows no background has done it all in this call.
    if (!out.run) return [out as TAnswer]
    run = out.run
  } catch (e) {
    if (!cannotRun(e)) throw e
    return runBatches(ids, size, (part) => post<TAnswer>(part), onProgress)
  }
  const of = batchCount(ids.length, size)
  const step = (done: number) => Math.min(of, Math.floor(done / size) + 1)
  onProgress?.({ batch: 1, of })
  const now = await followRun(run, (r) =>
    onProgress?.({ batch: step(r.done), of })
  )

  const answer = answerOf(now) as TAnswer
  if (now.state === "done") return [answer]
  const cause = new Error(now.detail || "It was cancelled.")
  if (!now.done) throw cause
  throw new BatchFailure<string, TAnswer>({
    results: [answer],
    done: ids.slice(0, now.done),
    rest: ids.slice(now.done),
    batch: step(now.done),
    of,
    cause,
  })
}

function cannotRun(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false
  const body = e.body as { background?: unknown } | null
  return e.status === 503 || (e.status === 400 && !!body?.background)
}

function answerOf(run: BackgroundRunDetail): BulkAnswer {
  return {
    updated: run.counts.updated ?? 0,
    deleted: run.counts.deleted ?? 0,
    deleted_ids: [],
    skipped: Array.from({ length: run.counts.skipped ?? 0 }, (_, i) => ({
      id: "",
      name: run.issues[i]?.name ?? "",
      reason: run.issues[i]?.error ?? "",
    })),
    impact: [],
    dry_run: false,
  }
}
