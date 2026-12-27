import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { isOpen } from "@/lib/problems"
import type { MyReport } from "@/lib/problems"
import { useUrlInt, useUrlText } from "@/lib/use-url-state"
import { EmptyState } from "@/components/empty-state"
import { ListPageShell } from "@/components/list-page-shell"
import { PAGE, Pages } from "@/components/oncall/alert-mails"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { SimpleTable } from "@/components/ui/simple-table"
import { Textarea } from "@/components/ui/textarea"
import { MyStatusBadge, ProblemObjectLink } from "./badges"
import { ReportAnyButton } from "./report-any"
import { useMoment, useMyReports, useRefreshProblems } from "./use-problems"

/** What the user reported, and what became of it. */
export function MyReports({ tabs }: { tabs: React.ReactNode }) {
  const [page, setPage] = useUrlInt("page", 1, { min: 1 })
  const [report] = useUrlText("report")
  const moment = useMoment()
  const q = useMyReports(
    new URLSearchParams({
      page: String(page),
      page_size: String(PAGE),
    }).toString()
  )
  const rows = q.data?.results ?? []
  return (
    <ListPageShell
      title="Problems"
      tabs={tabs}
      count={q.data?.count || undefined}
      add={<ReportAnyButton />}
      query={q}
    >
      {q.data?.count === 0 ? (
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
                    {r.waiting && <Badge variant="warning">Question</Badge>}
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
      )}
    </ListPageShell>
  )
}

/** The talk about one report, under its row. */
function Talk({ report: r }: { report: MyReport }) {
  const moment = useMoment()
  const refresh = useRefreshProblems()
  const [text, setText] = useState("")
  const act = useMutation({
    mutationFn: ({ path }: { path: "reply" | "works" | "reopen" }) =>
      api<MyReport>(`/api/problems/mine/${r.id}/${path}/`, {
        method: "POST",
        body: JSON.stringify(path === "reply" ? { text: text.trim() } : {}),
      }),
    onSuccess: (_, { path }) => {
      if (path === "reply") setText("")
      toast.success(
        path === "reply" ? "Sent" : path === "works" ? "Thank you" : "Reopened"
      )
      void refresh()
    },
    onError: (e) => {
      apiErrorToast(e)
      void refresh()
    },
  })
  return (
    <div className="max-w-3xl space-y-3 pl-8 text-[13px] whitespace-normal">
      {r.public_message && isOpen(r.status) && (
        <p className="font-medium wrap-anywhere">{r.public_message}</p>
      )}
      <Said name="You" at={moment(r.created_at)} text={r.text} />
      {r.talk.map((t) => (
        <Said
          key={t.id}
          name={t.from === "me" ? "You" : t.name || r.team_name}
          at={moment(t.at)}
          text={t.text}
        />
      ))}
      {!isOpen(r.status) && r.solved_text && (
        <Said
          name={r.team_name}
          at={r.solved_at ? moment(r.solved_at) : ""}
          text={r.solved_text}
        />
      )}
      {(r.can.reply || r.can.works || r.can.reopen) && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (text.trim() && !act.isPending) act.mutate({ path: "reply" })
          }}
        >
          {r.can.reply && (
            <Textarea
              aria-label={`Answer to ${r.team_name}`}
              placeholder={`Write to ${r.team_name}…`}
              rows={2}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          )}
          <div className="flex gap-2">
            {r.can.reply && (
              <Button
                type="submit"
                size="sm"
                disabled={!text.trim() || act.isPending}
              >
                Send
              </Button>
            )}
            {r.can.works && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={act.isPending}
                onClick={() => act.mutate({ path: "works" })}
              >
                It works again
              </Button>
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
        </form>
      )}
    </div>
  )
}

function Said({ name, at, text }: { name: string; at: string; text: string }) {
  return (
    <div>
      <p className="text-xs text-muted-foreground">
        {name} <span className="num">{at}</span>
      </p>
      <p className="wrap-anywhere whitespace-pre-line">{text}</p>
    </div>
  )
}
