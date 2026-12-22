import { api } from "@/lib/api"
import type { BackgroundRun, BackgroundRunDetail } from "@/lib/api"

const POLL_MS = 1000

/** Wait until a background run is through; `tell` hears of it every second.
 * The run goes on without us when the page is left. */
export async function followRun(
  run: Pick<BackgroundRun, "id">,
  tell?: (now: BackgroundRunDetail) => void
): Promise<BackgroundRunDetail> {
  for (;;) {
    await new Promise((done) => setTimeout(done, POLL_MS))
    const now = await api<BackgroundRunDetail>(
      `/api/background-runs/${run.id}/`
    )
    if (now.state !== "queued" && now.state !== "running") return now
    tell?.(now)
  }
}
