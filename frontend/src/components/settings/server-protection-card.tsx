import { useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { CopyButton, KvTable, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { SettingsCard } from "@/components/settings/settings-card"

/** What `/api/system/server-protection/` answers. */
export type ServerProtection =
  | { state: "docker" }
  | {
      state: "off"
      installed: boolean
      command: string
      put_back_at: string | null
    }
  | {
      state: "on" | "not_kept"
      keep_before: string | null
      checked_at: string | null
      stale: boolean
      parts: {
        title: string
        state: "on" | "differs" | "warning" | "skipped"
        details: string[]
      }[]
      ports: {
        port: number
        protocol: string
        name: string
        anyone: boolean
        from: string[]
      }[]
      bans: { address: string; jail: string; until: string | null }[]
      quiet_outposts: { name: string; last_seen_at: string }[]
    }

type Hardened = Extract<ServerProtection, { state: "on" | "not_kept" }>

const BANS_SHOWN = 5

const WHY: Record<string, string> = {
  sshd: "wrong SSH sign-ins",
  "danbyte-login": "wrong sign-ins to Danbyte",
  "danbyte-probe": "looked for weak spots",
  recidive: "blocked 5 times in a day",
}

const COMMANDS: [string, string][] = [
  ["Add an address", "sudo danbyte-harden allow 10.0.0.7"],
  ["Add it for SSH", "sudo danbyte-harden allow 10.0.0.7 --ssh"],
  ["Remove an address", "sudo danbyte-harden remove 10.0.0.7"],
  ["Unblock an address", "sudo danbyte-harden unban 10.0.0.7"],
  ["Change the answers", "sudo danbyte-harden"],
  ["Take it all away", "sudo danbyte-harden undo"],
]

/** Read only: the app must not be able to open the firewall. */
export function ServerProtectionCard() {
  const { me } = useMe()
  const q = useQuery({
    queryKey: ["server-protection"],
    queryFn: () => api<ServerProtection>("/api/system/server-protection/"),
    enabled: !!me.is_superuser,
    refetchInterval: (query) =>
      query.state.data?.state === "not_kept" ? 10_000 : false,
  })
  if (!me.is_superuser) {
    return (
      <SettingsCard title="Server protection">
        <p className="text-sm text-muted-foreground">
          Only superusers can see this.
        </p>
      </SettingsCard>
    )
  }
  const d = q.data
  if (!d) {
    return (
      <SettingsCard title="Server protection">
        {q.error ? <QueryError error={q.error} /> : <Loading />}
      </SettingsCard>
    )
  }
  if (d.state === "docker") {
    return (
      <SettingsCard title="Server protection">
        <p className="text-sm text-muted-foreground">
          Danbyte runs in Docker. Use the firewall of the server that Docker
          runs on.
        </p>
      </SettingsCard>
    )
  }
  if (d.state === "off") return <NotHardened d={d} />
  return <HardenedCard d={d} />
}

function NotHardened({
  d,
}: {
  d: Extract<ServerProtection, { state: "off" }>
}) {
  const { formatDateTime } = useDateFormat()
  const rows: KvRow[] = [
    ...(d.installed
      ? [
          {
            label: "Run on the server",
            value: mono(d.command),
            copy: d.command,
          },
        ]
      : []),
    ...(d.put_back_at
      ? [
          {
            label: "Last try",
            value: `Put back on ${formatDateTime(d.put_back_at)}`,
          },
        ]
      : []),
  ]
  return (
    <SettingsCard
      title="Server protection"
      badge={<Badge variant="secondary">Not hardened</Badge>}
      layout="flush"
    >
      <p className="border-b border-border px-4 py-3 text-[13px]">
        Hardening closes the server for addresses that aren't on your list,
        blocks those that guess passwords, and installs security updates.
      </p>
      {!d.installed && (
        <div className="grid gap-2 px-4 py-3 text-[13px]">
          <div className="flex items-center justify-between gap-2">
            <span>
              This server doesn't have the command yet. Get it first, then run{" "}
              <code>sudo danbyte-harden</code>.
            </span>
            <CopyButton value={d.command} />
          </div>
          <pre
            tabIndex={0}
            className="overflow-x-auto rounded-md border border-border bg-muted/40 p-2 font-mono text-xs"
          >
            {d.command}
          </pre>
        </div>
      )}
      {rows.length > 0 && <KvTable inset rows={rows} />}
    </SettingsCard>
  )
}

function HardenedCard({ d }: { d: Hardened }) {
  const { formatDateTime } = useDateFormat()
  const [commands, setCommands] = useState(false)
  const differs = d.parts.some((p) => p.state === "differs")
  const more = d.bans.length - BANS_SHOWN

  const rows: KvRow[] = [
    ...d.parts.map((p) => ({
      label: p.title,
      value: (
        <div className="flex items-start gap-2 whitespace-normal">
          <PartState part={p} />
          {p.details.length > 0 && (
            <ul className="min-w-0 space-y-0.5 break-words">
              {p.details.map((t) => (
                <li key={t}>{t}</li>
              ))}
            </ul>
          )}
        </div>
      ),
    })),
    ...(d.ports.length > 0
      ? [
          {
            label: "Open ports",
            value: (
              <ul className="space-y-1 whitespace-normal">
                {d.ports.map((p) => (
                  <li key={`${p.port}/${p.protocol}`}>
                    {mono(`${p.port}/${p.protocol}`)} {p.name}
                    <span className="block text-xs text-muted-foreground">
                      {p.anyone ? "Every address" : p.from.join(", ")}
                    </span>
                  </li>
                ))}
              </ul>
            ),
          },
        ]
      : []),
    ...(d.parts.length > 0
      ? [
          {
            label: "Blocked now",
            value:
              d.bans.length === 0 ? (
                "Nobody"
              ) : (
                <ul className="space-y-1 whitespace-normal">
                  {d.bans.slice(0, BANS_SHOWN).map((b) => (
                    <li key={`${b.jail} ${b.address}`}>
                      {mono(b.address)}
                      <span className="block text-xs text-muted-foreground">
                        {WHY[b.jail] ?? b.jail}
                        {b.until && (
                          <>
                            ,{" "}
                            <span className="whitespace-nowrap">
                              until {formatDateTime(b.until)}
                            </span>
                          </>
                        )}
                      </span>
                    </li>
                  ))}
                  {more > 0 && (
                    <li className="text-xs text-muted-foreground">
                      and {more} more
                    </li>
                  )}
                </ul>
              ),
          },
        ]
      : []),
    {
      label: "Last look",
      value: d.checked_at ? formatDateTime(d.checked_at) : "Never",
    },
    ...(commands
      ? COMMANDS.map(([label, command]) => ({
          label,
          value: mono(command),
          copy: command,
        }))
      : []),
  ]

  return (
    <SettingsCard
      title="Server protection"
      badge={
        d.state === "not_kept" ? (
          <Badge variant="warning">Not kept yet</Badge>
        ) : d.stale ? (
          <Badge variant="warning">No recent look</Badge>
        ) : differs ? (
          <Badge variant="destructive">Needs repair</Badge>
        ) : (
          <Badge variant="success">Hardened</Badge>
        )
      }
      description="The firewall and fail2ban on the server that Danbyte runs on."
      layout="flush"
    >
      {d.state === "not_kept" && (
        <Problem command="sudo danbyte-harden keep">
          {d.keep_before &&
            `All is put back at ${formatDateTime(d.keep_before)}. `}
          To keep it, open a new SSH session and run:
        </Problem>
      )}
      {d.state !== "not_kept" && d.stale && (
        <Problem command="systemctl status danbyte-harden-check.timer">
          The server looks every hour, but not any more. What you see here can
          be old. To see why, run on the server:
        </Problem>
      )}
      {d.state !== "not_kept" && differs && (
        <Problem command="sudo danbyte-harden">
          Something is not as it was set. To repair it, run on the server:
        </Problem>
      )}
      {d.quiet_outposts.map((o) => (
        <Problem key={o.name} command="sudo danbyte-harden allow 10.0.0.7">
          The Outpost {o.name} has been quiet since{" "}
          {formatDateTime(o.last_seen_at)}. If its address isn't on the list,
          add it:
        </Problem>
      ))}
      <KvTable inset rows={rows} />
      <div className="flex border-t border-border px-4 py-3">
        <Button
          size="sm"
          variant="ghost"
          className="ml-auto"
          aria-expanded={commands}
          onClick={() => setCommands(!commands)}
        >
          {commands ? "Hide commands" : "Commands"}
        </Button>
      </div>
    </SettingsCard>
  )
}

function PartState({ part }: { part: Hardened["parts"][number] }) {
  switch (part.state) {
    case "on":
      return <Badge variant="success">ok</Badge>
    case "differs":
      return <Badge variant="destructive">differs</Badge>
    case "skipped":
      return <Badge variant="secondary">left out</Badge>
    case "warning":
      return <Badge variant="warning">look</Badge>
  }
}

function Problem({
  children,
  command,
}: {
  children: React.ReactNode
  command: string
}) {
  return (
    <div className="border-b border-border px-4 py-3 text-[13px]">
      {children}
      <span className="mt-1 flex items-center gap-2">
        {mono(command)}
        <CopyButton value={command} />
      </span>
    </div>
  )
}
