import { useEffect } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { SystemUpgradeStatus } from "@/lib/api"

export const UPGRADE_STATUS = ["upgrade-status"]

/** The steps in words. The names are of scripts/upgrade/stage.sh, its
 * launchers and the upgraders before 0.17. */
const STEPS: Partial<Record<string, string>> = {
  launching: "Starting",
  download: "Downloading",
  preflight: "Checking the server",
  backup: "Making a backup",
  prepare: "Preparing the new version",
  quiesce: "Stopping Danbyte",
  swap: "Installing the new version",
  checkout: "Installing the new version",
  deploy: "Installing the new version",
  deps: "Installing packages",
  check: "Checking the new version",
  snapshot: "Copying the database",
  migrate: "Updating the database",
  static: "Preparing the web pages",
  frontend: "Preparing the web pages",
  verify: "Testing the new version",
  healthcheck: "Testing the new version",
  start: "Restarting",
  restart: "Restarting",
  resume: "Restarting",
  done: "Finishing",
  rollback: "Putting the old version back",
  recover: "Putting the old version back",
}

export const stepName = (step?: string | null) =>
  step ? (STEPS[step] ?? step) : "Starting"

const mb = (bytes: number) => Math.round(bytes / 1e6).toLocaleString()

/** What a running upgrade does now. */
export function stepText(st: UpgradeProgress): string {
  const d = st.step === "download" ? st.download : null
  if (!d?.total) return st.step === "download" ? "Starting" : stepName(st.step)
  const text = `Downloading ${mb(d.done)} of ${mb(d.total)} MB`
  return d.retrying ? `${text}. Connection lost, trying again` : text
}

/** What the status document and the Jobs page both say about an upgrade. */
export interface UpgradeProgress {
  state: string
  active?: boolean
  step?: string | null
  pct?: number | null
  version_to?: string | null
  error?: string | null
  error_tail?: string
  started_at?: number | null
  finished_at?: number | null
  outcome?: SystemUpgradeStatus["outcome"]
  warnings?: string[]
  download?: SystemUpgradeStatus["download"]
  can_cancel?: boolean
  cancelled?: boolean
}

/** A status an older release wrote has no `active`. */
export const isUpgrading = (st?: UpgradeProgress | null) =>
  st?.state === "running" && st.active !== false

/** The status and the lock disagree, or it takes far longer than an upgrade
 * does: it was cut off, and somebody may have to clear it. */
export function looksStuck(st?: UpgradeProgress | null): boolean {
  if (!st || st.can_cancel) return false
  if (st.state !== "running") return st.active === true
  if (st.active === false) return true
  return !!st.started_at && Date.now() / 1000 - st.started_at > 30 * 60
}

/** A failure is news for a day. */
export const failedLately = (st?: UpgradeProgress | null) =>
  st?.state === "failed" &&
  !st.cancelled &&
  (!st.finished_at || Date.now() / 1000 - st.finished_at < 24 * 3600)

/** One line on how an upgrade ended. */
export function outcomeTitle(st: UpgradeProgress): string {
  const to = st.version_to ?? "?"
  if (st.state === "done") return `Upgraded to ${to}`
  if (st.cancelled) return "Download cancelled. Nothing was changed."
  const o = st.outcome
  switch (o?.code) {
    case "unchanged":
      return `Upgrade to ${to} failed. Nothing was changed.`
    case "restored":
      if (o.services === "stopped")
        return "The old version is back, but it does not run."
      return o.database === "restored"
        ? `Upgrade to ${to} failed. The old version and its database are back.`
        : `Upgrade to ${to} failed. The old version is back. The database was not changed.`
    case "restore_failed":
      return `Upgrade to ${to} failed. Danbyte is stopped.`
    default:
      return `Upgrade to ${to} failed`
  }
}

/** The status of the upgrade, whoever started it: asked for every two seconds
 * while one runs, also while Danbyte restarts and does not answer. */
export function useUpgradeStatus(enabled: boolean) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: UPGRADE_STATUS,
    queryFn: () => api<SystemUpgradeStatus>("/api/system/upgrade/status/"),
    enabled,
    retry: false,
    refetchInterval: (query) =>
      isUpgrading(query.state.data) ? 2_000 : 10_000,
  })
  const state = q.data?.state
  useEffect(() => {
    if (state === "done" || state === "failed")
      for (const key of ["upgrade-notes", "system-info", "system-updates"])
        void qc.invalidateQueries({ queryKey: [key] })
  }, [qc, state])
  return { status: q.data, restarting: q.isError && isUpgrading(q.data) }
}
