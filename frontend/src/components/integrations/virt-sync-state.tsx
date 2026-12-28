import type { VirtualizationSource } from "@/lib/api"
import { TimeCell } from "@/components/cells/time-ago"

/** What a sync that waits or runs is doing, in a few words. */
export function syncStateText(
  syncing: VirtualizationSource["syncing"]
): string {
  if (!syncing) return ""
  if (syncing.state === "waiting") return "Waiting to start…"
  if (syncing.of) return `Reading ${syncing.done} of ${syncing.of}…`
  return "Reading…"
}

const n = (count: number, one: string, many = `${one}s`) =>
  `${count} ${count === 1 ? one : many}`

/** The result of the last Datalix or Azure sync in one sentence. */
export function syncResult(source: VirtualizationSource): string {
  if (source.kind === "azure") return azureResult(source)
  const c = source.last_sync_counts
  const read = (c.vms ?? 0) + (c.hosts ?? 0)
  if (!source.services_chosen) return "No server is chosen yet."
  const parts = [`${n(read, "server")} read`]
  const added = (c.vms_created ?? 0) + (c.devices_created ?? 0)
  if (added) parts.push(`${added} added`)
  if (source.pending_count) parts.push(`${source.pending_count} to review`)
  const waiting = source.unplaced.reduce((sum, p) => sum + p.count, 0)
  if (waiting) parts.push(`${n(waiting, "waits", "wait")} for a site`)
  return `${parts.join(", ")}.`
}

function azureResult(source: VirtualizationSource): string {
  const c = source.last_sync_counts
  if (!source.services_chosen) return "No subscription is chosen yet."
  const parts = [
    `${n(c.networks ?? 0, "virtual network")} and ${n(c.vms ?? 0, "VM")} read`,
  ]
  if (c.vms_created) parts.push(`${n(c.vms_created, "VM")} added`)
  if (source.pending_count) parts.push(`${source.pending_count} to review`)
  return `${parts.join(", ")}.`
}

/** "2 changes" of the last sync, a link to its log, or "Nothing changed". Nothing
 * for a sync from before this was counted. */
export function SyncChanges({
  source,
  onLog,
}: {
  source: VirtualizationSource
  onLog: () => void
}) {
  const changes = source.last_sync_counts.changes
  if (changes === undefined) return null
  if (!changes) return <span>Nothing changed</span>
  return (
    <button type="button" className="link" onClick={onLog}>
      {n(changes, "change")}
    </button>
  )
}

/** The line under the tabs of a Datalix or Azure source: going on, went wrong, done. */
export function ProviderSyncLine({
  source,
  onLog,
}: {
  source: VirtualizationSource
  onLog: () => void
}) {
  if (source.syncing)
    return (
      <p className="text-sm" role="status">
        {syncStateText(source.syncing)}
      </p>
    )
  if (source.last_sync_status === "failed")
    return (
      <p className="text-sm text-destructive" role="status">
        The last sync failed: {source.last_sync_error}
        {source.resting && (
          <>
            {" "}
            Next try <TimeCell iso={source.resting.until} />.
          </>
        )}
      </p>
    )
  if (!source.last_sync_at) return null
  return (
    <p className="text-sm text-muted-foreground" role="status">
      {syncResult(source)} <SyncChanges source={source} onLog={onLog} />
    </p>
  )
}
