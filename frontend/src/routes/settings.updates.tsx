import { useEffect, useState } from "react"
import { Link, createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { ChevronDown, ChevronRight, Download } from "lucide-react"

import { api } from "@/lib/api"
import type {
  DeploymentSettings,
  SystemInfo,
  SystemUpdates,
  SystemUpgradeStatus,
  UpgradeNote,
  UpgradeNotes,
  UpgradeStep,
} from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { useDateFormat } from "@/lib/datetime"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Field, FormCheckbox, FormFromTo, FormSelect } from "@/components/forms"
import { QueryError } from "@/components/query-error"
import { Loading } from "@/components/loading"
import { Markdown } from "@/components/markdown"
import { ServicesSection } from "@/components/settings/services-section"
import { SiteCertificateCard } from "@/components/settings/site-certificate-card"
import {
  PastHighlightsCard,
  WhatsNewDeploymentCard,
} from "@/components/settings/whats-new-cards"
import { WindowInUtc } from "@/components/settings/window-in-utc"
import { SyncEntries } from "@/components/settings/sync-entries"
import {
  SettingsCard,
  SettingsHeader,
} from "@/components/settings/settings-card"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { apiErrorToast } from "@/lib/api-toast"
import { docsUrl } from "@/lib/docs"

export const Route = createFileRoute("/settings/updates")({
  component: UpdatesSettingsPage,
})

function UpdatesSettingsPage() {
  const { canManageDeployment: canManage, isLoading } = useMe()
  const { formatDate } = useDateFormat()
  const qc = useQueryClient()
  // A container can't upgrade itself; the server refuses and we disable the
  // buttons so it's clear rather than a failed click.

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

  const save = useMutation({
    mutationFn: () =>
      api<DeploymentSettings>("/api/deployment/email/", {
        method: "PUT",
        body: JSON.stringify({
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
        }),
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
  const [upgrading, setUpgrading] = useState(false)
  const status = useQuery({
    queryKey: ["upgrade-status"],
    queryFn: () => api<SystemUpgradeStatus>("/api/system/upgrade/status/"),
    enabled: upgrading,
    // Keep polling through the restart; failed fetches just retry.
    refetchInterval: 2000,
    retry: true,
  })
  // How the last upgrade ended - read once, so an unattended one is visible.
  const lastUpgrade = useQuery({
    queryKey: ["upgrade-status", "last"],
    queryFn: () => api<SystemUpgradeStatus>("/api/system/upgrade/status/"),
    enabled: canManage && !upgrading,
  })
  // Steps the *new* version needs from an operator - shown on success, and
  // the badge/card below carry them until an admin marks them done.
  const notes = useQuery({
    queryKey: ["upgrade-notes"],
    queryFn: () => api<UpgradeNotes>("/api/system/upgrade-notes/"),
    enabled: canManage,
  })
  const notesAfter = useQuery({
    queryKey: ["upgrade-notes", "after-upgrade"],
    queryFn: () => api<UpgradeNotes>("/api/system/upgrade-notes/"),
    enabled: upgrading && status.data?.state === "done",
    retry: true,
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
    onSuccess: () => setUpgrading(true),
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
    onSuccess: () => setUpgrading(true),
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
      setUpgrading(false)
      void qc.invalidateQueries({ queryKey: ["upgrade-status"] })
      toast.success(
        r.had_lock
          ? "The interrupted upgrade is cleared. You can start again."
          : "There is no interrupted upgrade."
      )
    },
    onError: (e: unknown) => apiErrorToast(e, "Couldn’t clear the upgrade"),
  })
  const st = status.data
  const halfWindow = auto && !airgapped && !!winStart.trim() !== !!winEnd.trim()

  if (isLoading) return null
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  if (info.isError) return <QueryError error={info.error} />

  const d = updates.data
  const sys = info.data

  return (
    <div className="max-w-7xl space-y-4">
      {/* Current version - driven by the instant, network-free info endpoint. */}
      <SettingsHeader
        title="Updates"
        badge={
          d?.update_available ? (
            <Badge className="bg-primary text-primary-foreground">
              Update available
            </Badge>
          ) : (
            d &&
            !d.error &&
            !d.checking && <Badge variant="secondary">Up to date</Badge>
          )
        }
      >
        Version <span className="font-mono">v{sys?.version ?? "…"}</span>
        {sys?.commit && (
          <span className="font-mono text-xs"> ({sys.commit})</span>
        )}
        . Release source:{" "}
        <span className="font-mono text-xs">
          {d?.repo_url ?? settings.data?.release_repo_url ?? "…"}
        </span>
        .
      </SettingsHeader>
      <div className="grid gap-3">
        {info.data && info.data.migration_drift?.length > 0 && (
          <div className="mt-3 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-[13px]">
            <p className="font-medium">Danbyte is older than its database</p>
            <p className="mt-1 text-muted-foreground">
              An upgrade changed the database, but Danbyte did not restart. This
              version does not know{" "}
              <span className="num">{info.data.migration_drift.length}</span> of
              the changes. Finish the upgrade and restart the web service and
              the workers. Until then, saving can fail.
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
          <div className="mt-3 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-[13px]">
            <p className="font-medium">The database is older than Danbyte</p>
            <p className="mt-1 text-muted-foreground">
              The database still needs{" "}
              <span className="num">{info.data.pending_migrations.length}</span>{" "}
              {info.data.pending_migrations.length === 1 ? "change" : "changes"}
              , so some pages fail. As the service user, run{" "}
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
        {info.data && info.data.self_upgrade_supported === false && (
          <div className="mt-3 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-[13px]">
            <p className="font-medium">
              Danbyte runs in Docker. Upgrade it on the server.
            </p>
            <p className="mt-1 text-muted-foreground">Run these commands:</p>
            <pre
              tabIndex={0}
              className="mt-2 overflow-x-auto rounded bg-muted/60 p-2 font-mono text-[11px] leading-relaxed"
            >
              {`git -C /opt/danbyte fetch --tags --force
git -C /opt/danbyte checkout <version>
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml stop scheduler workers fastlane ws
docker compose -f docker-compose.prod.yml up -d`}
            </pre>
            <p className="mt-2 text-muted-foreground">
              See{" "}
              <a
                className="link"
                href="/docs/deployment/docker/"
                target="_blank"
                rel="noreferrer"
              >
                Deploying with Docker
              </a>{" "}
              for the full procedure.
            </p>
          </div>
        )}
        {settings.data?.disable_update_check ? (
          <p className="mt-1 text-[13px] text-muted-foreground">
            Update checks are off. Upload a release bundle below to upgrade.
          </p>
        ) : (
          d?.error && (
            <p className="mt-1 text-[13px] text-destructive">
              Could not reach the release source: {d.error}
            </p>
          )
        )}
      </div>

      {/* Two columns: what can change the version on the left, the host it
          runs on - services, the certificate - on the right. */}
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="space-y-4">
          {/* Steps this version still needs from an operator. Hidden once done. */}
          {(notes.data?.pending.length ?? 0) > 0 && (
            <SettingsCard
              title="Steps after the upgrade"
              className="border-amber-500/40"
              layout="plain"
              badge={
                <Badge variant="warning">
                  {notes.data!.pending.length === 1
                    ? "1 step"
                    : `${notes.data!.pending.length} steps`}
                </Badge>
              }
              footer={
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => ackNotes.mutate("all")}
                  disabled={ackNotes.isPending}
                >
                  Mark all done
                </Button>
              }
            >
              <div className="divide-y divide-border">
                {notes.data!.pending.map((n) => (
                  <UpgradeNoteRow
                    key={n.id}
                    note={n}
                    onDone={() => ackNotes.mutate([n.id])}
                    busy={ackNotes.isPending}
                  />
                ))}
              </div>
            </SettingsCard>
          )}
          {(lastUpgrade.data?.stage_api || lastUpgrade.data?.legacy) &&
            (lastUpgrade.data.state === "done" ||
              lastUpgrade.data.state === "failed") && (
              <LastUpgradeCard status={lastUpgrade.data} />
            )}
          {/* Release repo config */}
          <SettingsCard
            title="Release source"
            description="Where Danbyte looks for new versions. Empty uses the official source on GitHub."
            footer={
              <Button
                writes="PUT /api/deployment/email/"
                size="sm"
                variant="outline"
                disabled={save.isPending || halfWindow}
                aria-label={save.isPending ? undefined : "Save Release source"}
                onClick={() => save.mutate()}
              >
                {save.isPending ? "Saving…" : "Save"}
              </Button>
            }
          >
            <Field label="GitHub address">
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

            <div className="space-y-3 border-t border-border pt-3">
              <FormCheckbox
                className="text-[13px] font-medium"
                label="This server has no internet access"
                checked={airgapped}
                onChange={setAirgapped}
              />
              <p className="text-[12px] text-muted-foreground">
                Danbyte then never looks for new versions. Upgrade with a
                release bundle.
              </p>
              <FormCheckbox
                className="text-[13px] font-medium"
                label={'Hide "Update available" in the top bar'}
                checked={hideBadge}
                onChange={setHideBadge}
                disabled={airgapped}
              />
            </div>

            <div className="space-y-3 border-t border-border pt-3">
              <FormCheckbox
                label="Install updates automatically"
                checked={auto}
                disabled={airgapped}
                onChange={setAuto}
                className="items-center gap-2 text-[13px] font-medium"
              />
              <p className="text-[12px] text-muted-foreground">
                Danbyte installs new releases by itself, at the days and times
                you set. Without days and times, a release is installed as soon
                as it is out. Outposts that update themselves follow the same
                times.
                {airgapped && " Not possible without internet access."}
              </p>
              {auto && !airgapped && (
                <div className="space-y-2 pl-6">
                  <FormSelect
                    label="Versions"
                    value={channel}
                    onChange={(v) => setChannel(v as "stable" | "any")}
                    options={[
                      { value: "stable", label: "Stable only" },
                      { value: "any", label: "Also pre-releases" },
                    ]}
                  />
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
          </SettingsCard>
          <WhatsNewDeploymentCard />
          {/* Offline / airgapped: upgrade by uploading a release bundle. */}
          <SettingsCard
            title="Upgrade with a release bundle"
            description="For servers without internet access."
          >
            <p className="text-[13px] text-muted-foreground">
              Upload{" "}
              <code className="font-mono">
                danbyte-&lt;version&gt;-linux-x86_64.tar.gz
              </code>
              . Danbyte makes a backup, installs the release and restarts.
              Danbyte does not check who made the file. Upload only files from
              the release page or your own builds.
            </p>
            <input
              type="file"
              aria-label="Release bundle"
              accept=".tar.gz,.tgz,application/gzip"
              disabled={uploadUpgrade.isPending || upgrading || selfUpgradeOff}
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
          {/* Releases + changelog */}
          <SettingsCard title="Releases" layout="plain">
            {updates.isLoading ? (
              <Loading />
            ) : d?.checking ? (
              <p className="text-sm text-muted-foreground">
                Checking for releases…
              </p>
            ) : !d?.releases.length ? (
              <p className="text-sm text-muted-foreground">
                No releases found.
              </p>
            ) : (
              d.releases.map((r) => (
                <div
                  key={r.tag}
                  className={
                    "rounded-lg border p-3 " +
                    (r.is_current
                      ? "border-primary/50 bg-primary/5"
                      : "border-border")
                  }
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-medium">{r.tag}</span>
                    {r.name !== r.tag && (
                      <span className="text-[13px] text-muted-foreground">
                        {r.name}
                      </span>
                    )}
                    {r.is_current && (
                      <Badge variant="secondary" className="text-[10px]">
                        running
                      </Badge>
                    )}
                    {r.prerelease && (
                      <Badge variant="outline" className="text-[10px]">
                        pre-release
                      </Badge>
                    )}
                    {r.published_at && (
                      <span className="text-[11px] text-muted-foreground">
                        {formatDate(r.published_at)}
                      </span>
                    )}
                    {!r.is_current && (
                      <Button
                        size="sm"
                        variant="outline"
                        className="ml-auto h-7 text-xs"
                        disabled={
                          upgrade.isPending || upgrading || selfUpgradeOff
                        }
                        onClick={() => doUpgrade(r.tag)}
                      >
                        Upgrade to this
                      </Button>
                    )}
                  </div>
                  {r.body && (
                    <div className="mt-2 max-h-72 overflow-auto rounded-md bg-muted/40 p-3">
                      <Markdown
                        source={r.body}
                        issueBase={`${(d.repo_url || "").replace(/\/$/, "")}/issues/`}
                      />
                    </div>
                  )}
                </div>
              ))
            )}
            <p className="text-[11px] text-muted-foreground">
              Danbyte makes a backup, installs the release and restarts. If a
              step fails, the old version and its database are put back.
            </p>
            <div className="flex items-center gap-3 border-t border-border pt-3">
              <Button
                writes="POST /api/system/upgrade/cancel/"
                size="sm"
                variant="outline"
                className="h-7 text-xs"
                disabled={cancelStuck.isPending}
                onClick={() => cancelStuck.mutate()}
              >
                {cancelStuck.isPending
                  ? "Clearing…"
                  : "Clear interrupted upgrade"}
              </Button>
              <p className="text-[11px] text-muted-foreground">
                Only if Danbyte says an upgrade is running and there is none.
                Not possible during an upgrade.
              </p>
            </div>
          </SettingsCard>
          <PastHighlightsCard />
        </div>
        <div className="space-y-4">
          {/* System info - Postgres/Django/etc, loads instantly. */}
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
          {/* Restarting a service is not a switch, so it sits with the rest of
              "this install" rather than on the page that holds the switches. */}
          <ServicesSection />
          {/* The certificate the host serves Danbyte on - the app drops a pair,
              the root path unit applies it (#126). */}
          <SiteCertificateCard />
        </div>
      </div>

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

      {/* Progress - polls through the restart (failed polls just retry). */}
      <Dialog
        open={upgrading}
        onOpenChange={(o) => {
          // Only closable once it's finished.
          if (!o && (st?.state === "done" || st?.state === "failed"))
            setUpgrading(false)
        }}
      >
        <DialogContent size="md">
          <DialogHeader>
            <DialogTitle>Upgrading to {st?.version_to ?? "…"}</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
              <div
                className={
                  "h-full transition-all " +
                  (st?.state === "failed" ? "bg-destructive" : "bg-primary")
                }
                style={{ width: `${st?.pct ?? 3}%` }}
              />
            </div>
            <div className="text-[13px]">
              {st?.state === "done" ? (
                <span className="text-emerald-600 dark:text-emerald-400">
                  Upgraded to {st.version_to}. Reload the page.
                </span>
              ) : st?.state === "failed" ? (
                <div className="space-y-1">
                  <p className="font-medium text-destructive">
                    {outcomeTitle(st)}
                  </p>
                  <p className="text-muted-foreground">
                    Failed at {st.step}: {st.error}
                  </p>
                </div>
              ) : status.isError ? (
                <span className="text-muted-foreground">Danbyte restarts…</span>
              ) : (
                <span className="text-muted-foreground">
                  {st?.step ? `${st.step}…` : "Starting…"}
                </span>
              )}
            </div>
            {st?.steps && st.steps.length > 0 && (
              <UpgradeSteps steps={st.steps} />
            )}
            {st?.state === "failed" && st.error_tail && (
              <details className="text-[12px]">
                <summary className="cursor-pointer text-muted-foreground">
                  Output of the failed step
                </summary>
                <pre
                  tabIndex={0}
                  className="mt-1 max-h-48 overflow-auto rounded-md border border-border bg-muted/40 p-2 font-mono text-[11px] whitespace-pre-wrap"
                >
                  {st.error_tail}
                </pre>
              </details>
            )}
            {st?.state === "done" && (st.warnings?.length ?? 0) > 0 && (
              <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-[13px]">
                <ul className="list-disc pl-5">
                  {st.warnings!.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
            {st?.state === "done" &&
              (notesAfter.data?.pending.length ?? 0) > 0 && (
                <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-[13px]">
                  <div className="font-medium">
                    {notesAfter.data!.pending.length === 1
                      ? "1 step after the upgrade"
                      : `${notesAfter.data!.pending.length} steps after the upgrade`}
                  </div>
                  <ul className="mt-1 list-disc pl-5">
                    {notesAfter.data!.pending.map((n) => (
                      <li key={n.id}>{n.title}</li>
                    ))}
                  </ul>
                  <div className="mt-1 text-muted-foreground">
                    You find them on this page after you reload.
                  </div>
                </div>
              )}
            {st?.state === "done" && (
              <Button size="sm" onClick={() => window.location.reload()}>
                Reload
              </Button>
            )}
            {st?.state === "failed" && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => setUpgrading(false)}
              >
                Close
              </Button>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  )
}

const TRIGGER_LABELS: Record<string, string> = {
  auto: "Automatic update",
  button: "Web app",
  upload: "Release bundle",
  admin: "danbyte-admin",
  installer: "install.sh",
  manual: "Command line",
}

/** One line on how an upgrade ended, from the stage's outcome. */
function outcomeTitle(st: SystemUpgradeStatus): string {
  const o = st.outcome
  if (st.state === "done") return `Now on ${st.version_to}`
  if (!o) return `Upgrade to ${st.version_to ?? "?"} failed`
  switch (o.code) {
    case "unchanged":
      return "Upgrade failed. Nothing was changed."
    case "restored":
      if (o.services === "stopped")
        return "The old version is back, but it does not run"
      return o.database === "restored"
        ? "Upgrade failed. The old version and its database are back."
        : "Upgrade failed. The old version is back. The database was not changed."
    case "restore_failed":
      return "Upgrade failed. Danbyte is stopped."
    default:
      return `Upgrade to ${st.version_to ?? "?"} failed`
  }
}

const STEP_VARIANT: Record<
  UpgradeStep["status"],
  "success" | "destructive" | "secondary" | "outline"
> = {
  ok: "success",
  failed: "destructive",
  running: "secondary",
  skipped: "outline",
}

function UpgradeSteps({ steps }: { steps: UpgradeStep[] }) {
  return (
    <div className="flex flex-wrap gap-1">
      {steps.map((s) => (
        <Badge
          key={s.name}
          variant={STEP_VARIANT[s.status]}
          className="font-mono text-[11px]"
        >
          {s.name}
        </Badge>
      ))}
    </div>
  )
}

function LastUpgradeCard({ status }: { status: SystemUpgradeStatus }) {
  const { formatDateTime } = useDateFormat()
  const failed = status.state === "failed"
  const rows: [string, React.ReactNode][] = [
    [
      "Versions",
      <span className="font-mono text-xs">
        {status.version_from ?? "?"} → {status.version_to ?? "?"}
      </span>,
    ],
    ["Started from", TRIGGER_LABELS[status.trigger ?? ""] ?? "Unknown"],
    [
      "Finished",
      status.finished_at ? formatDateTime(status.finished_at * 1000) : "-",
    ],
  ]
  if (status.outcome?.backup)
    rows.push([
      "Backup",
      <span className="font-mono text-xs">{status.outcome.backup}</span>,
    ])
  return (
    <SettingsCard
      title="Last upgrade"
      layout="plain"
      className={failed ? "border-destructive/40" : undefined}
      badge={
        <Badge variant={failed ? "destructive" : "success"}>
          {failed ? "Failed" : "Done"}
        </Badge>
      }
    >
      <div className="space-y-2 text-[13px]">
        <p className="font-medium">{outcomeTitle(status)}</p>
        {failed && status.error && (
          <p className="text-muted-foreground">
            Failed at {status.step}: {status.error}
          </p>
        )}
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
          {rows.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-muted-foreground">{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        {(status.warnings?.length ?? 0) > 0 && (
          <ul className="list-disc pl-5 text-amber-800 dark:text-amber-300">
            {status.warnings!.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}
      </div>
    </SettingsCard>
  )
}

function UpgradeNoteRow({
  note,
  onDone,
  busy,
}: {
  note: UpgradeNote
  onDone: () => void
  busy: boolean
}) {
  return (
    <div className="space-y-2 py-3 first:pt-0 last:pb-0">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="text-[13px] font-medium">{note.title}</span>
            <Badge variant="secondary" className="font-mono text-[11px]">
              v{note.version}
            </Badge>
          </div>
          <p className="mt-0.5 text-[13px] text-muted-foreground">
            {note.body}
          </p>
        </div>
        <Button size="sm" variant="outline" onClick={onDone} disabled={busy}>
          Done
        </Button>
      </div>
      {note.parts && note.parts.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-[13px]">
          {note.parts.map((p) => (
            <li key={p.id}>{p.title}</li>
          ))}
        </ul>
      )}
      {note.snippet && (
        <pre
          tabIndex={0}
          className="overflow-x-auto rounded-md border border-border bg-muted/40 p-2 font-mono text-xs"
        >
          {note.snippet}
        </pre>
      )}
      {note.parts && note.parts.some((p) => p.snippet) && (
        <ByHand parts={note.parts} />
      )}
      {note.id === "0.22.0-changelog-detail" && <SyncEntries />}
      {note.page && (
        <Link
          to={note.page.split("?")[0]}
          search={Object.fromEntries(
            new URLSearchParams(note.page.split("?")[1])
          )}
          className="link mr-3 text-xs"
        >
          {note.page_label || "Open"}
        </Link>
      )}
      {!!note.links?.length && (
        <ul className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-2">
          {note.links.map((l) => (
            <li key={l.page + l.label} className="truncate">
              <Link
                to={l.page.split("?")[0]}
                search={Object.fromEntries(
                  new URLSearchParams(l.page.split("?")[1])
                )}
                className="link"
              >
                {l.label}
              </Link>
            </li>
          ))}
          {!!note.more && (
            <li className="text-muted-foreground">and {note.more} more</li>
          )}
        </ul>
      )}
      {note.docs && (
        <a
          className="link text-xs"
          href={docsUrl(note.docs)}
          target="_blank"
          rel="noreferrer"
        >
          Docs
        </a>
      )}
    </div>
  )
}

/** Each root step's by-hand form, folded away: the one command above does
 * them all. */
function ByHand({ parts }: { parts: UpgradeNote[] }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-2">
      <Button
        size="sm"
        variant="ghost"
        className="-ml-2 h-7 px-2 text-xs"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        {open ? (
          <ChevronDown className="size-3.5" />
        ) : (
          <ChevronRight className="size-3.5" />
        )}
        Commands for each step
      </Button>
      {open &&
        parts
          .filter((p) => p.snippet)
          .map((p) => (
            <div key={p.id} className="space-y-1">
              <div className="text-xs font-medium">{p.title}</div>
              <p className="text-xs text-muted-foreground">{p.body}</p>
              <pre
                tabIndex={0}
                className="overflow-x-auto rounded-md border border-border bg-muted/40 p-2 font-mono text-xs"
              >
                {p.snippet}
              </pre>
            </div>
          ))}
    </div>
  )
}
