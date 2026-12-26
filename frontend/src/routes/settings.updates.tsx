import { useEffect, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { Download } from "lucide-react"

import { changedOnly } from "@/lib/changed-only"
import { api } from "@/lib/api"
import type {
  DeploymentSettings,
  SystemInfo,
  SystemUpdates,
  UpgradeNotes,
} from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Field, FormCheckbox, FormFromTo, FormSelect } from "@/components/forms"
import { QueryError } from "@/components/query-error"
import { ServicesSection } from "@/components/settings/services-section"
import {
  PastHighlightsCard,
  WhatsNewDeploymentCard,
} from "@/components/settings/whats-new-cards"
import { WindowInUtc } from "@/components/settings/window-in-utc"
import { UpgradeBar, showsUpgrade } from "@/components/upgrade-bar"
import {
  LastUpgradeCard,
  ReleasesCard,
  SecurityCard,
  StepsCard,
  VersionStatus,
} from "@/components/settings/upgrade-cards"
import {
  SettingsCard,
  SettingsGrid,
  SettingsHeader,
} from "@/components/settings/settings-card"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  UPGRADE_STATUS,
  isUpgrading,
  looksStuck,
  useUpgradeStatus,
} from "@/lib/upgrade-status"
import { apiErrorToast } from "@/lib/api-toast"

export const Route = createFileRoute("/settings/updates")({
  component: UpdatesSettingsPage,
})

function UpdatesSettingsPage() {
  const { canManageDeployment: canManage, isLoading } = useMe()
  const qc = useQueryClient()
  // Instant, network-free: version + environment. Renders immediately even
  // when the release-repo check below is slow/failing/disabled (airgapped).
  const info = useQuery({
    queryKey: ["system-info"],
    queryFn: () => api<SystemInfo>("/api/system/info/"),
    enabled: canManage,
  })
  const selfUpgradeOff = info.data?.self_upgrade_supported === false
  const updates = useQuery({
    queryKey: ["system-updates"],
    queryFn: () => api<SystemUpdates>("/api/system/updates/"),
    enabled: canManage,
    refetchInterval: (query) => (query.state.data?.checking ? 5_000 : false),
  })
  const settings = useQuery({
    queryKey: ["deployment-email"],
    queryFn: () => api<DeploymentSettings>("/api/deployment/email/"),
    enabled: canManage,
  })

  const [repoUrl, setRepoUrl] = useState("")
  const [token, setToken] = useState("")
  const [airgapped, setAirgapped] = useState(false)
  const [hideBadge, setHideBadge] = useState(false)
  const [auto, setAuto] = useState(false)
  const [channel, setChannel] = useState<"stable" | "any">("stable")
  const [winDays, setWinDays] = useState("")
  const [winStart, setWinStart] = useState("")
  const [winEnd, setWinEnd] = useState("")
  useEffect(() => {
    if (!settings.data) return
    setRepoUrl(settings.data.release_repo_url)
    setAirgapped(settings.data.disable_update_check)
    setHideBadge(settings.data.hide_update_badge)
    setAuto(settings.data.auto_update_enabled)
    setChannel(settings.data.update_channel)
    setWinDays(settings.data.update_window_days)
    setWinStart(settings.data.update_window_start)
    setWinEnd(settings.data.update_window_end)
  }, [settings.data])

  const patch = changedOnly(
    {
      release_repo_url: repoUrl.trim(),
      ...(token.trim() ? { release_repo_token: token.trim() } : {}),
      disable_update_check: airgapped,
      hide_update_badge: hideBadge,
      // Airgapped ⇒ auto-update can't run; force it off so the two flags
      // never disagree.
      auto_update_enabled: airgapped ? false : auto,
      update_channel: channel,
      // Hidden while automatic updates are off, so left as they are.
      ...(auto && !airgapped
        ? {
            update_window_days: winDays.trim(),
            update_window_start: winStart.trim(),
            update_window_end: winEnd.trim(),
          }
        : {}),
    },
    settings.data
  )
  const save = useMutation({
    mutationFn: () =>
      api<DeploymentSettings>("/api/deployment/email/", {
        method: "PUT",
        body: JSON.stringify(patch),
      }),
    onSuccess: () => {
      setToken("")
      void qc.invalidateQueries({ queryKey: ["deployment-email"] })
      void qc.invalidateQueries({ queryKey: ["system-updates"] })
      toast.success("Saved")
    },
    onError: (e: unknown) => apiErrorToast(e, "Could not save"),
  })

  // ─── upgrade ───────────────────────────────────────────────────────────
  // Whoever started it: this page, somebody else, the timer or a terminal.
  const { status: upgradeStatus, restarting } = useUpgradeStatus(canManage)
  const running = isUpgrading(upgradeStatus)
  // Steps the *new* version needs from an operator - shown on success, and
  // the badge/card below carry them until an admin marks them done.
  const notes = useQuery({
    queryKey: ["upgrade-notes"],
    queryFn: () => api<UpgradeNotes>("/api/system/upgrade-notes/"),
    enabled: canManage,
  })
  const ackNotes = useMutation({
    mutationFn: (ids: string[] | "all") =>
      api<UpgradeNotes>("/api/system/upgrade-notes/ack/", {
        method: "POST",
        body: JSON.stringify(ids === "all" ? { all: true } : { ids }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["upgrade-notes"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const upgrade = useMutation({
    mutationFn: (version: string) =>
      api<{ launched: boolean }>("/api/system/upgrade/", {
        method: "POST",
        body: JSON.stringify({ version }),
      }),
    // Pending until the bar shows it, so the buttons stay off in between.
    onSuccess: () => qc.invalidateQueries({ queryKey: UPGRADE_STATUS }),
    onError: (e: unknown) => apiErrorToast(e, "Could not start the upgrade"),
  })
  const [confirmVersion, setConfirmVersion] = useState<string | null>(null)
  const [confirmChecked, setConfirmChecked] = useState(false)
  const doUpgrade = (version: string) => {
    setConfirmChecked(false)
    setConfirmVersion(version)
  }
  // Upload-a-bundle upgrade - for offline/tarball installs that can't git-pull.
  const uploadUpgrade = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData()
      fd.append("bundle", file)
      return api<{ launched: boolean }>("/api/system/upgrade/upload/", {
        method: "POST",
        body: fd,
      })
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: UPGRADE_STATUS }),
    onError: (e: unknown) =>
      apiErrorToast(e, "Could not upload the release bundle"),
  })
  // Clear a STUCK upgrade lock - for when a previous upgrade was interrupted
  // and "An upgrade is already running" blocks new ones. The backend refuses
  // (409) if an upgrade is genuinely still alive, so this is safe to offer.
  const cancelStuck = useMutation({
    mutationFn: () =>
      api<{ cleared: boolean; had_lock: boolean }>(
        "/api/system/upgrade/cancel/",
        { method: "POST" }
      ),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: UPGRADE_STATUS })
      toast.success(
        r.had_lock
          ? "The interrupted upgrade is cleared. You can start again."
          : "There is no interrupted upgrade."
      )
    },
    onError: (e: unknown) => apiErrorToast(e, "Couldn’t clear the upgrade"),
  })
  const whyNot = running
    ? "An upgrade is running."
    : selfUpgradeOff
      ? "Danbyte runs in Docker. Upgrade it on the server."
      : undefined
  const halfWindow = auto && !airgapped && !!winStart.trim() !== !!winEnd.trim()

  if (isLoading) return null
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  // Not while Danbyte restarts: the page then has its data and the bar.
  if (info.isError && !info.data) return <QueryError error={info.error} />

  const sys = info.data
  const pending = notes.data?.pending
  const offline = !!updates.data?.disabled
  const bundle = (
    <SettingsCard
      key="bundle"
      title="Upgrade with a release bundle"
      description="For servers without internet access."
    >
      <p className="text-[13px] text-muted-foreground">
        Upload{" "}
        <code className="font-mono">
          danbyte-&lt;version&gt;-linux-x86_64.tar.gz
        </code>
        . Danbyte makes a backup, installs the release and restarts. Danbyte
        does not check who made the file. Upload only files from the release
        page or your own builds.
      </p>
      <input
        type="file"
        aria-label="Release bundle"
        accept=".tar.gz,.tgz,application/gzip"
        disabled={uploadUpgrade.isPending || running || selfUpgradeOff}
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) uploadUpgrade.mutate(f)
          e.currentTarget.value = ""
        }}
        className="block text-sm file:mr-3 file:rounded-md file:border file:border-border file:bg-muted file:px-3 file:py-1.5 file:text-sm file:font-medium hover:file:bg-muted/70"
      />
      {uploadUpgrade.isPending && (
        <p className="text-[13px] text-muted-foreground">
          Uploading… The upgrade starts by itself.
        </p>
      )}
    </SettingsCard>
  )
  return (
    <div className="space-y-4">
      <SettingsHeader title="Updates" />
      <UpgradeBar status={upgradeStatus} restarting={restarting} />
      {!restarting && looksStuck(upgradeStatus) && (
        <div className="flex items-center gap-3 rounded-lg border border-border bg-card px-4 py-3 text-[13px]">
          <p className="min-w-0 flex-1">
            An upgrade looks interrupted. It is normally finished or rolled back
            by itself within five minutes. If not, clear it.
          </p>
          <Button
            writes="POST /api/system/upgrade/cancel/"
            size="sm"
            variant="outline"
            disabled={cancelStuck.isPending}
            onClick={() => cancelStuck.mutate()}
          >
            {cancelStuck.isPending ? "Clearing…" : "Clear interrupted upgrade"}
          </Button>
        </div>
      )}
      {!running && (
        <VersionStatus
          info={info.data}
          updates={updates.data}
          busy={upgrade.isPending}
          why={whyNot}
          onUpgrade={doUpgrade}
        />
      )}
      {info.data && info.data.migration_drift?.length > 0 && (
        <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-[13px]">
          <p className="font-medium">Danbyte is older than its database</p>
          <p className="mt-1 text-muted-foreground">
            An upgrade changed the database, but Danbyte did not restart. This
            version does not know{" "}
            <span className="num">{info.data.migration_drift.length}</span> of
            the changes. Finish the upgrade and restart the web service and the
            workers. Until then, saving can fail.
          </p>
          <pre
            tabIndex={0}
            className="mt-2 overflow-x-auto rounded bg-muted/60 p-2 font-mono text-[11px] leading-relaxed"
          >
            {info.data.migration_drift.slice(0, 8).join("\n")}
            {info.data.migration_drift.length > 8
              ? `\n… and ${info.data.migration_drift.length - 8} more`
              : ""}
          </pre>
        </div>
      )}
      {info.data && info.data.pending_migrations?.length > 0 && (
        <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-[13px]">
          <p className="font-medium">The database is older than Danbyte</p>
          <p className="mt-1 text-muted-foreground">
            The database still needs{" "}
            <span className="num">{info.data.pending_migrations.length}</span>{" "}
            {info.data.pending_migrations.length === 1 ? "change" : "changes"},
            so some pages fail. As the service user, run{" "}
            <code>manage.py migrate</code> and restart the web service and the
            workers.
          </p>
          <pre
            tabIndex={0}
            className="mt-2 overflow-x-auto rounded bg-muted/60 p-2 font-mono text-[11px] leading-relaxed"
          >
            {info.data.pending_migrations.slice(0, 8).join("\n")}
            {info.data.pending_migrations.length > 8
              ? `\n… and ${info.data.pending_migrations.length - 8} more`
              : ""}
          </pre>
        </div>
      )}

      <SettingsGrid threeFrom={1200}>
        {/* The way to upgrade without internet access, so first there. */}
        {offline && bundle}
        {!!pending?.length && (
          <StepsCard
            notes={pending}
            busy={ackNotes.isPending}
            onDone={(ids) => ackNotes.mutate(ids)}
          />
        )}
        {!!updates.data?.advisories?.length && (
          <SecurityCard
            version={updates.data.current.version}
            advisories={updates.data.advisories}
          />
        )}
        {/* Without internet access there is no list. */}
        {!offline && (
          <ReleasesCard
            updates={updates.data}
            loading={updates.isLoading}
            busy={upgrade.isPending}
            why={whyNot}
            onUpgrade={doUpgrade}
          />
        )}
        <SettingsCard
          title="Release source"
          onSave={halfWindow ? undefined : () => save.mutate()}
          dirty={!!settings.data && Object.keys(patch).length > 0}
          saving={save.isPending}
        >
          <div className="space-y-3">
            <FormSelect
              label="Versions"
              value={channel}
              onChange={(v) => setChannel(v as "stable" | "any")}
              options={[
                { value: "stable", label: "Stable only" },
                { value: "any", label: "Also pre-releases" },
              ]}
            />
            <FormCheckbox
              label="Install updates automatically"
              checked={auto}
              disabled={airgapped}
              onChange={setAuto}
              className="items-center gap-2 text-[13px] font-medium"
            />
            <p className="text-[12px] text-muted-foreground">
              Danbyte installs new releases by itself, at the days and times you
              set. Without days and times, a release is installed as soon as it
              is out. Outposts that update themselves follow the same times.
              {airgapped && " Not possible without internet access."}
            </p>
            {auto && !airgapped && (
              <div className="space-y-2 pl-6">
                <div className="grid grid-cols-3 gap-2">
                  <Field label="Days">
                    <Input
                      value={winDays}
                      onChange={(e) => setWinDays(e.target.value)}
                      placeholder="sun, sat"
                      className="h-8 text-xs"
                    />
                  </Field>
                  <FormFromTo
                    kind="time"
                    overnight
                    fromLabel="From (UTC)"
                    toLabel="To (UTC)"
                    from={winStart}
                    to={winEnd}
                    fromError={
                      winEnd && !winStart ? "Fill in a start too." : undefined
                    }
                    toError={
                      winStart && !winEnd ? "Fill in an end too." : undefined
                    }
                    onChange={(from, to) => {
                      setWinStart(from)
                      setWinEnd(to)
                    }}
                  />
                </div>
                <WindowInUtc from={winStart} to={winEnd} />
              </div>
            )}
          </div>
          <div className="space-y-3 border-t border-border pt-3">
            <FormCheckbox
              className="text-[13px] font-medium"
              label="This server has no internet access"
              checked={airgapped}
              onChange={setAirgapped}
            />
            <p className="text-[12px] text-muted-foreground">
              Danbyte then never looks for new versions. Upgrade with a release
              bundle.
            </p>
            <FormCheckbox
              className="text-[13px] font-medium"
              label={'Hide "Update available" in the top bar'}
              checked={hideBadge}
              onChange={setHideBadge}
              disabled={airgapped}
            />
          </div>
          <div className="grid gap-3 border-t border-border pt-3">
            <Field label="GitHub address" hint="Empty: the official source">
              <Input
                value={repoUrl}
                onChange={(e) => setRepoUrl(e.target.value)}
                placeholder="https://github.com/danbyte-net/danbyte"
                className="font-mono text-xs"
              />
            </Field>
            <Field
              label="GitHub token"
              hint={
                settings.data?.release_repo_token_set
                  ? "Leave empty to keep the saved value"
                  : "Only for a private repository"
              }
            >
              <Input
                type="password"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="github_pat_…"
                className="font-mono text-xs"
              />
            </Field>
          </div>
        </SettingsCard>
        {!offline && bundle}
        <WhatsNewDeploymentCard />
        <ServicesSection />
        {(upgradeStatus?.stage_api || upgradeStatus?.legacy) &&
          (upgradeStatus.state === "done" ||
            upgradeStatus.state === "failed") && (
            <LastUpgradeCard
              status={upgradeStatus}
              inBar={showsUpgrade(upgradeStatus)}
            />
          )}
        <SettingsCard
          title="Versions"
          layout="plain"
          footer={
            sys?.sbom_available && (
              <Button size="sm" variant="outline" asChild>
                <a href="/api/system/sbom/" download>
                  <Download className="size-3.5" /> Download SBOM
                </a>
              </Button>
            )
          }
        >
          <dl className="grid max-w-2xl grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-[13px]">
            {(
              [
                ["Danbyte", sys ? `v${sys.version}` : "…"],
                ["Commit", sys?.commit || (sys ? "no commit" : "…")],
                ["Python", sys?.python || "…"],
                ["Django", sys?.django || "…"],
                ["PostgreSQL", sys?.postgres || "-"],
                ["Redis", sys?.redis || "-"],
                ["Platform", sys?.platform || "…"],
              ] as const
            ).map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="font-mono text-xs">{value}</dd>
              </div>
            ))}
          </dl>
        </SettingsCard>
        <PastHighlightsCard />
      </SettingsGrid>

      {/* Confirm before upgrading. */}
      <Dialog
        open={!!confirmVersion}
        onOpenChange={(o) => !o && setConfirmVersion(null)}
      >
        <DialogContent size="md">
          <DialogHeader>
            <DialogTitle>Upgrade Danbyte to {confirmVersion}?</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 text-[13px]">
            <p>
              Danbyte makes a backup, installs the release and restarts. Danbyte
              is not available for a few minutes.
            </p>
            <p className="text-muted-foreground">
              If a step fails, the old version and its database are put back.
              After a successful upgrade you can only go back by restoring the
              backup.
            </p>
            <FormCheckbox
              className="rounded-md border border-border bg-muted/20 p-2.5 text-[13px]"
              label="I understand that Danbyte restarts."
              checked={confirmChecked}
              onChange={setConfirmChecked}
            />
            <div className="flex justify-end gap-2 pt-1">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setConfirmVersion(null)}
              >
                Cancel
              </Button>
              <Button
                writes="POST /api/system/upgrade/"
                size="sm"
                // Also on isPending: this takes a database backup, migrates and
                // restarts the service, and was re-firable by double-clicking.
                disabled={!confirmChecked || upgrade.isPending}
                onClick={() => {
                  const v = confirmVersion
                  setConfirmVersion(null)
                  if (v) upgrade.mutate(v)
                }}
              >
                Upgrade to {confirmVersion}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  )
}
