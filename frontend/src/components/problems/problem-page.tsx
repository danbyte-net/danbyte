import { useState } from "react"
import { Link } from "@tanstack/react-router"

import { ApiError } from "@/lib/api"
import { eventText, isOpen, kindOf } from "@/lib/problems"
import type {
  ProblemDetail,
  ProblemEvent,
  ProblemFacts,
  ProblemReport,
} from "@/lib/problems"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { ColorBadge } from "@/components/cells/color-badge"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { EmptyState } from "@/components/empty-state"
import { KvCard, KvTable, dash, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { SeverityBadge } from "@/components/monitoring/severity-badge"
import { OnCallProgressText } from "@/components/oncall/alert-mails"
import { OnCallAvatar } from "@/components/oncall/person"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import {
  AffectedCell,
  ProblemObjectLink,
  ProblemPersonName,
  ProblemStatusBadge,
} from "./badges"
import { useProblemActions } from "./problem-actions"
import { NoteText } from "./part-link"
import { ChangeSetsCard, SetLink } from "./change-sets"
import { SuspectedCard } from "./suspected"
import { Chat, ChatBox } from "./chat"
import type { ChatLine } from "./chat"
import { useMoment, useProblem, useProblemAction } from "./use-problems"

/** One problem, for the team that works on it. */
export function ProblemPage({ id }: { id: string }) {
  const q = useProblem(id)
  if (q.data) return <Body problem={q.data} />
  if (q.isLoading) return <Loading />
  const status = q.error instanceof ApiError ? q.error.status : 0
  return (
    <div className="p-6">
      {status === 403 || status === 404 ? (
        // A reporter who opened the link of a colleague in the team.
        <EmptyState title="You can't open this problem.">
          <Link
            to="/monitoring/problems"
            search={{ tab: "mine" } as never}
            className="link underline"
          >
            My reports
          </Link>
        </EmptyState>
      ) : (
        <QueryError error={q.error} />
      )}
    </div>
  )
}

function Body({ problem: p }: { problem: ProblemDetail }) {
  const { canDo } = useMe()
  const moment = useMoment()
  const [tab, setTab] = useUrlTab<"overview" | "history">("overview")
  const { actions, more, dialog, note, fault, solve } = useProblemActions(p)
  const log = canDo("problem", "view")

  return (
    <DetailShell
      backTo="/monitoring/problems"
      backLabel="Problems"
      title={p.number}
      presence={{ type: "problem", id: p.id }}
      actions={actions}
      more={more || undefined}
      hero={
        <DetailHero
          title={<ProblemObjectLink object={p.object} />}
          badges={
            <>
              <ProblemStatusBadge status={p.status} />
              {isOpen(p.status) && (
                <span className="text-[13px] font-normal">
                  <AffectedCell affected={p.affected} />
                </span>
              )}
              {p.merged_into && (
                <Link
                  to="/monitoring/problems/$id"
                  params={{ id: p.merged_into.id }}
                  className="link num text-[13px] font-normal"
                >
                  of {p.merged_into.number}
                </Link>
              )}
            </>
          }
          subtitle={
            <>
              {p.team && <ColorBadge name={p.team.name} color={p.team.color} />}
              <span>
                Reported <span className="num">{moment(p.created_at)}</span>
                {p.reports > 1 && (
                  <span className="num">, {p.reports} reports</span>
                )}
              </span>
            </>
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        ...(log ? [{ value: "history", label: "Change log" }] : []),
      ]}
      tab={log ? tab : "overview"}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <div className="min-w-0 space-y-6">
            <Talk problem={p} />
            <Timeline problem={p} onNote={p.can.note ? note : undefined} />
          </div>
          <div className="min-w-0 space-y-6">
            <SuspectedCard problem={p} onFault={fault} />
            <ChangeSetsCard problem={p} onSolve={solve} />
            <State problem={p} />
            <Facts problem={p} />
          </div>
        </div>
      </DetailTab>
      {log && (
        <DetailTab value="history">
          <ChangeLogPanel objectType="problems.problem" objectId={p.id} />
        </DetailTab>
      )}
      {dialog}
    </DetailShell>
  )
}

/** What the reporters wrote, and the talk with them. */
function Talk({ problem: p }: { problem: ProblemDetail }) {
  const act = useProblemAction(p.id)
  const [to, setTo] = useState<string | null>(null)
  // After a merge a report can be about another object.
  const elsewhere = (r: ProblemReport) =>
    r.object &&
    (r.object.name !== p.object.name ||
      r.object.object_type !== p.object.object_type)
      ? r.object.name
      : null
  const names = new Map(
    p.reported.map((r) => [
      r.id,
      [r.reporter.name, elsewhere(r)].filter(Boolean).join(", "),
    ])
  )
  const several = p.reported.length > 1
  const lines: ChatLine[] = [
    ...p.reported.map((r) => ({
      id: r.id,
      at: r.created_at,
      who: r.reporter,
      mine: r.mine,
      text: r.text || "I have this too.",
      about: (
        <>
          {elsewhere(r) && <span>{elsewhere(r)}</span>}
          <AffectedCell affected={r.affected} />
          {r.since && (
            <span>
              since <Moment at={r.since} />
            </span>
          )}
          {r.works_at && <Badge variant="success">Works again</Badge>}
        </>
      ),
    })),
    ...p.events
      .filter((e) => TALK.includes(e.kind) && e.text && e.person)
      .map((e) => ({
        id: e.id,
        at: e.at,
        who: e.person ?? undefined,
        mine: e.mine,
        text: e.text,
        about:
          e.kind === "asked" && (several || !e.mine) ? (
            <>
              {!e.mine && <span>Team</span>}
              {several && e.report_id && (
                <span>to {names.get(e.report_id)}</span>
              )}
            </>
          ) : undefined,
      })),
  ].sort((a, b) => Date.parse(a.at) - Date.parse(b.at))
  return (
    <Section title={several ? "Reporters" : "Reporter"}>
      <div className="space-y-3 rounded-lg border border-border p-3">
        <Chat lines={lines} className="max-h-[28rem]" />
        {p.can.ask && (
          <ChatBox
            label={
              several
                ? `Write to ${(to && names.get(to)) || "everybody who reported it"}`
                : `Write to ${p.reported[0]?.reporter.name ?? "the reporter"}`
            }
            busy={act.isPending}
            onSend={(text, sent) =>
              act.mutate(
                { action: "ask", body: { text, ...(to && { report_id: to }) } },
                { onSuccess: sent }
              )
            }
          >
            {several && (
              <Combobox
                aria-label="To"
                className="w-64"
                value={to}
                onChange={setTo}
                options={p.reported.map((r) => ({
                  value: r.id,
                  label: names.get(r.id) ?? r.reporter.name,
                }))}
                noneLabel="Everybody who reported it"
                placeholder="Everybody who reported it"
              />
            )}
          </ChatBox>
        )}
      </div>
    </Section>
  )
}

function Moment({ at }: { at: string }) {
  return <span className="num">{useMoment()(at)}</span>
}

const TALK: readonly ProblemEvent["kind"][] = ["asked", "answered"]
/** Their words are in the talk: only that it happened here. */
const TOLD: readonly ProblemEvent["kind"][] = ["reported", "joined", ...TALK]

function Timeline({
  problem: p,
  onNote,
}: {
  problem: ProblemDetail
  onNote?: () => void
}) {
  const moment = useMoment()
  const rows = [...p.events].reverse()
  return (
    <Section
      title="Timeline"
      actions={
        onNote && (
          <Button size="xs" variant="outline" onClick={onNote}>
            Note for the team
          </Button>
        )
      }
    >
      <ul className="divide-y divide-border rounded-lg border border-border">
        {rows.map((e) => (
          <li key={e.id} className="flex gap-2.5 px-3 py-2 text-[13px]">
            <span className="mt-0.5 w-5 shrink-0">
              {e.person && <OnCallAvatar contact={e.person} size="sm" />}
            </span>
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-x-2">
                <span
                  className={
                    e.person ? undefined : "inline-block first-letter:uppercase"
                  }
                >
                  {e.person && (
                    <span className="font-medium">{e.person.name} </span>
                  )}
                  {eventText(e.kind)}
                </span>
                {e.team_only && <Badge variant="secondary">Team only</Badge>}
                <span className="num ml-auto text-xs text-muted-foreground">
                  {moment(e.at)}
                </span>
              </p>
              {e.text && !TOLD.includes(e.kind) && (
                <p className="mt-0.5 wrap-anywhere whitespace-pre-line">
                  {e.change_set ? (
                    <SetLink set={e.change_set} />
                  ) : e.change_set === null ? (
                    <span className="text-muted-foreground">{e.text}</span>
                  ) : e.team_only ? (
                    <NoteText text={e.text} pieces={e.pieces} parts={p.parts} />
                  ) : (
                    e.text
                  )}
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
    </Section>
  )
}

function State({ problem: p }: { problem: ProblemDetail }) {
  const moment = useMoment()
  const waits =
    p.status === "new" && p.looked_at && p.looked_at !== "now"
      ? p.looked_at
      : null
  const rows: KvRow[] = [
    {
      label: "Taken by",
      value: p.taken_by ? (
        <span className="inline-flex items-center gap-2">
          <ProblemPersonName person={p.taken_by} />
          {p.taken_at && (
            <span className="num text-muted-foreground">
              {moment(p.taken_at)}
            </span>
          )}
        </span>
      ) : (
        dash
      ),
    },
    ...(waits
      ? [
          {
            label: "Team is asked",
            value: <span className="num">{moment(waits)}</span>,
          },
        ]
      : p.oncall && p.status === "new"
        ? [
            {
              label: "On call",
              value: <OnCallProgressText progress={p.oncall} />,
            },
          ]
        : []),
    {
      label: "Message for everybody",
      value: p.public_message ? (
        <p className="wrap-anywhere whitespace-pre-line">{p.public_message}</p>
      ) : (
        dash
      ),
    },
    ...(p.solved_at
      ? [
          {
            label: "Closed",
            value: <span className="num">{moment(p.solved_at)}</span>,
          },
          {
            label: "What it was",
            value: p.solved_text ? (
              <p className="wrap-anywhere whitespace-pre-line">
                {p.solved_text}
              </p>
            ) : (
              dash
            ),
          },
        ]
      : []),
    ...(p.rule ? [{ label: "Rule", value: p.rule.name }] : []),
  ]
  return <KvCard title="Problem" rows={rows} />
}

const CHANGED: Record<string, string | undefined> = {
  create: "Created",
  update: "Changed",
  delete: "Deleted",
}

/** What Danbyte knows about the object. What the reader may not see isn't in
 * the answer, and not on the page. */
function Facts({ problem: p }: { problem: ProblemDetail }) {
  const f: ProblemFacts = p.facts
  const kind = kindOf(p.object.object_type)
  const moment = useMoment()
  const row = (label: string, v: string | undefined, m = false): KvRow[] =>
    v === undefined
      ? []
      : [
          {
            label,
            value: v ? (m ? mono(v) : v) : dash,
            copy: m && v ? v : undefined,
          },
        ]
  const rows: KvRow[] = [
    ...row("Address", f.address, true),
    ...row("Type", f.type),
    ...row("Serial number", f.serial, true),
    ...(f.site
      ? [
          {
            label: "Site",
            value: (
              <Link to="/sites/$id" params={{ id: f.site.id }} className="link">
                {f.site.name}
              </Link>
            ),
          },
        ]
      : []),
    ...(f.rack
      ? [
          {
            label: "Rack",
            value: (
              <Link to="/racks/$id" params={{ id: f.rack.id }} className="link">
                {f.rack.name}
              </Link>
            ),
          },
        ]
      : []),
    ...(f.support
      ? [
          {
            label: "Support",
            value: f.support.contract ? (
              <>
                <Link
                  to="/support-contracts/$id"
                  params={{ id: f.support.contract.id }}
                  className="link"
                >
                  {f.support.contract.name}
                </Link>
                {f.support.contract.number && (
                  <span className="font-mono">
                    {" "}
                    {f.support.contract.number}
                  </span>
                )}
                {f.support.until && (
                  <span className="num text-muted-foreground">
                    {" "}
                    until {f.support.until}
                  </span>
                )}
              </>
            ) : f.support.until ? (
              <span className="num">Until {f.support.until}</span>
            ) : (
              dash
            ),
          },
        ]
      : []),
  ]
  return (
    <>
      <Section
        title={kind.one}
        actions={
          p.object.id && (
            <Button size="xs" variant="outline" asChild>
              <Link to={kind.to} params={{ id: p.object.id }}>
                Open {kind.one.toLowerCase()}
              </Link>
            </Button>
          )
        }
      >
        <div className="overflow-hidden rounded-lg border border-border bg-card">
          <KvTable
            rows={[
              { label: "Name", value: <ProblemObjectLink object={p.object} /> },
              ...rows,
            ]}
          />
        </div>
      </Section>
      {f.alerts && (
        <Section title="Open alerts">
          <SimpleTable
            data={f.alerts}
            getRowKey={(a) => a.id}
            empty="No open alerts."
            columns={[
              {
                id: "severity",
                header: "Severity",
                cell: (a) => <SeverityBadge severity={a.severity} />,
              },
              {
                id: "title",
                header: "Alert",
                flex: true,
                cell: (a) => a.title,
              },
              {
                id: "at",
                header: "Opened",
                className: "num",
                cell: (a) => moment(a.opened_at),
              },
            ]}
          />
        </Section>
      )}
      {!!f.maintenance?.length && (
        <Section title="Planned work">
          <SimpleTable
            data={f.maintenance}
            getRowKey={(m) => m.id}
            columns={[
              { id: "title", header: "Work", flex: true, cell: (m) => m.title },
              {
                id: "until",
                header: "Until",
                className: "num",
                cell: (m) => (m.until ? moment(m.until) : dash),
              },
            ]}
          />
        </Section>
      )}
      {f.changes && (
        <Section title="Changes in the last 7 days">
          <SimpleTable
            data={f.changes}
            getRowKey={(c) => c.id}
            empty="No changes."
            columns={[
              {
                id: "at",
                header: "When",
                className: "num",
                cell: (c) => moment(c.at),
              },
              {
                id: "what",
                header: "Change",
                flex: true,
                cell: (c) => c.summary || (CHANGED[c.action] ?? c.action),
              },
              { id: "who", header: "By", cell: (c) => c.user || dash },
            ]}
          />
        </Section>
      )}
    </>
  )
}
