import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { ChevronDown, ChevronRight } from "lucide-react"

import type {
  DanbyteAdvisory,
  SystemInfo,
  SystemUpdates,
  SystemUpgradeStatus,
  UpgradeNote,
} from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { docsUrl } from "@/lib/docs"
import { outcomeTitle, stepName } from "@/lib/upgrade-status"
import { Badge } from "@/components/ui/badge"
import { CopyButton } from "@/components/kv-card"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { Loading } from "@/components/loading"
import { SeverityBadge } from "@/components/vulnerabilities/badges"
import { Markdown } from "@/components/markdown"
import { FirstRows, FoldRow } from "@/components/settings/fold-row"
import { SettingsCard } from "@/components/settings/settings-card"
import { SyncEntries } from "@/components/settings/sync-entries"

/** Which version runs, whether there is a newer one, and the way to it. */
export function VersionStatus({
  info,
  updates: d,
  busy,
  why,
  onUpgrade,
}: {
  info?: SystemInfo
  updates?: SystemUpdates
  busy: boolean
  why?: string
  onUpgrade: (tag: string) => void
}) {
  const { formatDate, formatDateTime } = useDateFormat()
  const docker = info?.self_upgrade_supported === false
  const newest = d?.releases.find((r) => r.tag === d.newest)
  const known = !!d && !d.disabled && !d.error && !d.checking
  return (
    <section
      aria-label="Version"
      className="rounded-lg border border-border bg-card px-4 py-3"
    >
      <div className="flex min-h-9 items-center gap-4">
        <div className="min-w-0 flex-1 space-y-0.5">
          <p className="flex items-center gap-2 text-sm font-semibold">
            Danbyte {info?.version ?? "…"}
            {newest ? (
              <Badge variant="info">Update available</Badge>
            ) : (
              known &&
              !d.advisories?.length && (
                <Badge variant="success">Up to date</Badge>
              )
            )}
          </p>
          <p className="text-[13px] text-muted-foreground">
            {newest ? (
              <>
                {newest.tag} is the newest release
                {newest.published_at &&
                  `, from ${formatDate(newest.published_at)}`}
                .
              </>
            ) : d?.disabled ? (
              "This server has no internet access. Upgrade with a release bundle."
            ) : d?.error ? (
              <span className="text-destructive">
                Could not reach the release source: {d.error}
              </span>
            ) : known ? (
              d.checked_at ? (
                `Last checked ${formatDateTime(d.checked_at)}.`
              ) : (
                "There is no newer release."
              )
            ) : (
              "Checking for releases…"
            )}
          </p>
        </div>
        {newest && !docker && (
          <UpgradeButton
            primary
            busy={busy}
            why={why}
            onClick={() => onUpgrade(newest.tag)}
          >
            Upgrade to {newest.tag}
          </UpgradeButton>
        )}
      </div>
      {docker && <DockerUpgrade version={newest?.tag} />}
    </section>
  )
}

/** Danbyte's own published security problems that the running version has. */
export function SecurityCard({
  version,
  advisories,
}: {
  version: string
  advisories: DanbyteAdvisory[]
}) {
  const n = advisories.length
  return (
    <SettingsCard
      title="Security problems"
      description={`Danbyte ${version} has ${n} known security ${n === 1 ? "problem" : "problems"}.`}
      layout="flush"
    >
      <FirstRows rows={advisories} few={6}>
        {(a) => (
          <div
            key={a.id}
            className="flex items-center gap-3 px-4 py-2.5 text-[13px]"
          >
            <span className="flex w-16 shrink-0">
              <SeverityBadge value={a.severity} />
            </span>
            <span className="min-w-0 flex-1">
              {a.url ? (
                <a
                  className="link"
                  href={a.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {a.title}
                </a>
              ) : (
                a.title
              )}
              <span className="block font-mono text-xs text-muted-foreground">
                {a.cve || a.id}
              </span>
            </span>
            <span className="shrink-0 text-xs whitespace-nowrap text-muted-foreground">
              {a.fixed_in ? `Fixed in ${a.fixed_in}` : "No fix yet"}
            </span>
          </div>
        )}
      </FirstRows>
    </SettingsCard>
  )
}

function DockerUpgrade({ version }: { version?: string }) {
  return (
    <div className="mt-3 space-y-2 border-t border-border pt-3 text-[13px]">
      <p>
        Danbyte runs in Docker. Upgrade it on the server with these commands.{" "}
        <a
          className="link"
          href="/docs/getting-started/docker/#upgrading"
          target="_blank"
          rel="noreferrer"
        >
          Docs
        </a>
      </p>
      <pre
        tabIndex={0}
        className="overflow-x-auto rounded-md bg-muted/40 p-3 font-mono text-xs leading-relaxed"
      >
        {`git -C /opt/danbyte fetch --tags --force
git -C /opt/danbyte checkout ${version ?? "<version>"}
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml stop scheduler workers fastlane ws backend
docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > ~/danbyte-before.dump
docker compose -f docker-compose.prod.yml up -d`}
      </pre>
    </div>
  )
}

/** The releases of the chosen kind, newest first, one line each. */
export function ReleasesCard({
  updates: d,
  loading,
  busy,
  why,
  onUpgrade,
}: {
  updates?: SystemUpdates
  loading: boolean
  busy: boolean
  why?: string
  onUpgrade: (tag: string) => void
}) {
  const { formatDate } = useDateFormat()
  const offers = (r: SystemUpdates["releases"][number]) =>
    !r.is_current && !r.is_older
  const some = d?.releases.some(offers)
  return (
    <SettingsCard title="Releases" layout="flush">
      {loading ? (
        <Loading className="py-6" />
      ) : !d?.releases.length ? (
        <p className="p-4 text-sm text-muted-foreground">
          {d?.checking ? "Checking for releases…" : "No releases found."}
        </p>
      ) : (
        <FirstRows rows={d.releases} few={6}>
          {(r) => (
            <FoldRow
              key={r.tag}
              defaultOpen={r.tag === d.newest}
              label={
                <>
                  <span className="font-mono font-medium">{r.tag}</span>
                  {r.prerelease && <Badge variant="outline">Pre-release</Badge>}
                  {r.is_current && <Badge variant="secondary">Running</Badge>}
                </>
              }
              trailing={
                <>
                  {r.published_at && (
                    <span className="num shrink-0 text-xs text-muted-foreground">
                      {formatDate(r.published_at)}
                    </span>
                  )}
                  {/* The dates stay in line beside a button and without one. */}
                  {some && (
                    <span className="flex w-20 shrink-0 justify-end">
                      {offers(r) && (
                        <UpgradeButton
                          busy={busy}
                          why={why}
                          onClick={() => onUpgrade(r.tag)}
                        >
                          Upgrade
                        </UpgradeButton>
                      )}
                    </span>
                  )}
                </>
              }
            >
              {r.body && (
                <div className="max-h-96 overflow-auto">
                  <Markdown
                    source={r.body}
                    issueBase={`${(d.repo_url || "").replace(/\/$/, "")}/issues/`}
                  />
                </div>
              )}
            </FoldRow>
          )}
        </FirstRows>
      )}
    </SettingsCard>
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

/** Off while an upgrade runs, and says why. */
function UpgradeButton({
  busy,
  why,
  primary,
  onClick,
  children,
}: {
  busy: boolean
  why?: string
  primary?: boolean
  onClick: () => void
  children: React.ReactNode
}) {
  const button = (
    <Button
      size="sm"
      variant={primary ? "default" : "outline"}
      disabled={busy || !!why}
      onClick={onClick}
    >
      {children}
    </Button>
  )
  if (!why) return button
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0} className="inline-flex">
          {button}
        </span>
      </TooltipTrigger>
      <TooltipContent>{why}</TooltipContent>
    </Tooltip>
  )
}

/** How the last upgrade went. `inBar`: the bar at the top says why it failed. */
export function LastUpgradeCard({
  status,
  inBar,
}: {
  status: SystemUpgradeStatus
  inBar: boolean
}) {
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
      badge={
        <Badge
          variant={
            status.cancelled ? "secondary" : failed ? "destructive" : "success"
          }
        >
          {status.cancelled ? "Cancelled" : failed ? "Failed" : "Done"}
        </Badge>
      }
    >
      <div className="space-y-2 text-[13px]">
        {!inBar && <p className="font-medium">{outcomeTitle(status)}</p>}
        {!inBar && failed && !status.cancelled && status.error && (
          <p className="text-muted-foreground">
            {stepName(status.step)}: {status.error}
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
        {!inBar && (status.warnings?.length ?? 0) > 0 && (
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

/** What an upgrade left to do by hand, one line a step. */
export function StepsCard({
  notes,
  busy,
  onDone,
}: {
  notes: UpgradeNote[]
  busy: boolean
  onDone: (ids: string[] | "all") => void
}) {
  return (
    <SettingsCard
      title="Steps after the upgrade"
      layout="flush"
      badge={
        <Badge variant="warning">
          {notes.length === 1 ? "1 step" : `${notes.length} steps`}
        </Badge>
      }
      footer={
        notes.length > 1 && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => onDone("all")}
            disabled={busy}
          >
            Mark all done
          </Button>
        )
      }
    >
      <div className="divide-y divide-border">
        {notes.map((n, i) => (
          <FoldRow
            key={n.id}
            defaultOpen={i === 0}
            label={
              <>
                <span className="min-w-0 font-medium">{n.title}</span>
                <Badge variant="secondary" className="font-mono">
                  v{n.version}
                </Badge>
              </>
            }
            trailing={
              <Button
                size="sm"
                variant="outline"
                onClick={() => onDone([n.id])}
                disabled={busy}
                aria-label={`${n.title}: done`}
              >
                Done
              </Button>
            }
          >
            <UpgradeNoteBody note={n} />
          </FoldRow>
        ))}
      </div>
    </SettingsCard>
  )
}

function UpgradeNoteBody({ note }: { note: UpgradeNote }) {
  return (
    <div className="space-y-2">
      <p className="text-[13px] text-muted-foreground">{note.body}</p>
      {note.parts && note.parts.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-[13px]">
          {note.parts.map((p) => (
            <li key={p.id}>{p.title}</li>
          ))}
        </ul>
      )}
      {note.snippet && <Snippet text={note.snippet} />}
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
              <Snippet text={p.snippet} />
            </div>
          ))}
    </div>
  )
}

function Snippet({ text }: { text: string }) {
  return (
    <div className="flex items-start gap-1 rounded-md bg-muted/40 p-2">
      <pre
        tabIndex={0}
        className="min-w-0 flex-1 overflow-x-auto font-mono text-xs"
      >
        {text}
      </pre>
      <CopyButton value={text} />
    </div>
  )
}
