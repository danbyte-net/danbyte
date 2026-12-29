import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { isOpen } from "@/lib/problems"
import type { MyReport } from "@/lib/problems"
import { useMe } from "@/lib/use-me"
import { useUrlInt, useUrlText } from "@/lib/use-url-state"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { PAGE, Pages } from "@/components/oncall/alert-mails"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import { Chat, ChatBox } from "./chat"
import type { ChatLine } from "./chat"
import { MyStatusBadge, ProblemObjectLink } from "./badges"
import { ReportAnyButton } from "./report-any"
import { useMoment, useMyReports, useRefreshProblems } from "./use-problems"

type Query = ReturnType<typeof useMyReports>

function useMyPage(param: string) {
  const [page, setPage] = useUrlInt(param, 1, { min: 1 })
  const q = useMyReports(
    new URLSearchParams({
      page: String(page),
      page_size: String(PAGE),
    }).toString()
  )
  return { q, page, setPage }
}

/** What the user reported, and what became of it. */
export function MyReports({ tabs }: { tabs: React.ReactNode }) {
  const mine = useMyPage("page")
  return (
    <ListPageShell
      title="Problems"
      tabs={tabs}
      add={<ReportAnyButton />}
      query={mine.q}
    >
      <ReportTable {...mine} />
    </ListPageShell>
  )
}

/** The same on the user's own page. */
export function MyReportsTab() {
  // Activity beside it has `page`.
  const mine = useMyPage("reports_page")
  if (mine.q.isLoading) return <Loading />
  if (mine.q.isError) return <QueryError error={mine.q.error} />
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <ReportAnyButton />
      </div>
      <ReportTable {...mine} />
    </div>
  )
}

function ReportTable({
  q,
  page,
  setPage,
}: {
  q: Query
  page: number
  setPage: (page: number) => void
}) {
  const [report] = useUrlText("report")
  const moment = useMoment()
  const rows = q.data?.results ?? []
  return q.data?.count === 0 ? (
    <EmptyState title="You haven't reported a problem yet.">
      You can also report one on the page of the device, virtual machine,
      application, circuit or site.
    </EmptyState>
  ) : (
    <div className="space-y-2">
      <SimpleTable
        // A link in a mail names the report; it opens with its row.
        key={report}
        data={rows}
        getRowKey={(r) => r.id}
        initialOpen={report || rows.find((r) => r.waiting)?.id || null}
        renderExpanded={(r) => <Talk report={r} />}
        columns={[
          {
            id: "object",
            header: "Object",
            cell: (r) => <ProblemObjectLink object={r.object} />,
          },
          {
            id: "text",
            header: "What is wrong",
            flex: true,
            className: "min-w-48",
            cell: (r) => r.text,
          },
          {
            id: "status",
            header: "Status",
            cell: (r) => (
              <span className="inline-flex gap-1.5">
                <MyStatusBadge status={r.status} />
                {r.waiting && <Badge variant="warning">Message</Badge>}
              </span>
            ),
          },
          { id: "team", header: "Team", cell: (r) => r.team_name },
          {
            id: "created",
            header: "Reported",
            className: "num",
            cell: (r) => moment(r.created_at),
          },
          {
            id: "number",
            header: "Number",
            className: "num",
            cell: (r) => r.number,
          },
        ]}
      />
      <Pages count={q.data?.count ?? 0} page={page} onPage={setPage} />
    </div>
  )
}

/** The talk about one report, under its row. */
function Talk({ report: r }: { report: MyReport }) {
  const { me } = useMe()
  const refresh = useRefreshProblems()
  const act = useMutation({
    mutationFn: ({
      path,
      text,
    }: {
      path: "reply" | "works" | "reopen"
      text?: string
    }) =>
      api<MyReport>(`/api/problems/mine/${r.id}/${path}/`, {
        method: "POST",
        body: JSON.stringify(path === "reply" ? { text } : {}),
      }),
    onSuccess: (_, { path }) => {
      if (path !== "reply")
        toast.success(path === "works" ? "Thank you" : "Reopened")
      return refresh()
    },
    onError: (e) => {
      apiErrorToast(e)
      void refresh()
    },
  })
  const self = {
    id: String(me.id),
    name: me.display_name || me.username || "You",
    avatar: me.avatar,
  }
  // The reporter hears from the team, not from one person in it.
  const team = { id: r.team_name, name: r.team_name }
  const over = !isOpen(r.status)
  const lines: ChatLine[] = [
    { id: r.id, at: r.created_at, who: self, mine: true, text: r.text },
    ...r.talk.map((t) => ({
      id: t.id,
      at: t.at,
      who: t.from === "me" ? self : team,
      mine: t.from === "me",
      text: t.text,
    })),
    ...(over && r.solved_text
      ? [{ id: "solved", at: r.solved_at, who: team, text: r.solved_text }]
      : []),
    ...(over
      ? [
          {
            id: "over",
            at: r.solved_at,
            text: r.status === "not_a_problem" ? "Not a problem" : "Solved",
          },
        ]
      : []),
  ].filter((l) => l.text)
  const works = r.can.works && (
    <Button
      type="button"
      size="sm"
      variant="outline"
      disabled={act.isPending}
      onClick={() => act.mutate({ path: "works" })}
    >
      It works again
    </Button>
  )
  return (
    <div className="max-w-3xl space-y-3 py-1 pl-8 text-[13px] whitespace-normal">
      {r.public_message && !over && (
        <p className="font-medium wrap-anywhere">{r.public_message}</p>
      )}
      <Chat lines={lines} className="max-h-96" />
      {r.can.reply ? (
        <ChatBox
          label={`Write to ${r.team_name}`}
          busy={act.isPending && act.variables.path === "reply"}
          onSend={(text, sent) =>
            act.mutate({ path: "reply", text }, { onSuccess: sent })
          }
        >
          {works}
        </ChatBox>
      ) : (
        works
      )}
      {r.can.reopen && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={act.isPending}
          onClick={() => act.mutate({ path: "reopen" })}
        >
          Reopen
        </Button>
      )}
    </div>
  )
}
