import type { DiscoveryFinding } from "@/lib/api"
import { ConfirmDialog } from "@/components/confirm-dialog"

/** The shared logins that would start to cover hosts, each once with how many
 * hosts. A login the reader may not see has no name. */
export function loginsOf(rows: DiscoveryFinding[]): [string, number][] {
  const hosts = new Map<string, number>()
  for (const f of rows)
    for (const name of new Set(f.logins ?? []))
      hosts.set(name, (hosts.get(name) ?? 0) + 1)
  return [...hosts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
}

/** Asked before accepting platforms that bring shared logins, for all of them
 * together. */
export function LoginQuestion({
  rows,
  onClose,
  onAccept,
}: {
  /** What is to be accepted; empty when nothing is asked. */
  rows: DiscoveryFinding[]
  onClose: () => void
  onAccept: (rows: DiscoveryFinding[]) => void
}) {
  const mine = rows.filter((f) => f.can_accept)
  const n = mine.length
  return (
    <ConfirmDialog
      open={rows.length > 0}
      onOpenChange={(open) => !open && onClose()}
      title={
        n === 1 ? "Accept 1 finding?" : `Accept ${n.toLocaleString()} findings?`
      }
      description="Danbyte will then sign in to these hosts with shared logins."
      confirmLabel="Accept"
      destructive={false}
      writes="POST /api/discovery/findings/accept/"
      onConfirm={() => {
        onAccept(rows)
        onClose()
      }}
    >
      <ul className="max-h-48 space-y-1 overflow-y-auto text-sm">
        {loginsOf(mine).map(([name, hosts]) => (
          <li key={name} className="flex justify-between gap-4">
            <span className="min-w-0 truncate">
              {name || "A login you may not see"}
            </span>
            <span className="num whitespace-nowrap text-muted-foreground">
              {hosts.toLocaleString()} {hosts === 1 ? "host" : "hosts"}
            </span>
          </li>
        ))}
      </ul>
    </ConfirmDialog>
  )
}
