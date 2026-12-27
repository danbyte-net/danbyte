import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Paginated } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { dayIn, useDateFormat } from "@/lib/datetime"
import type {
  Affected,
  Mini,
  MyReport,
  OpenProblems,
  Problem,
  ProblemAccess,
  ProblemAction,
  ProblemDetail,
  ProblemKind,
  ProblemRule,
  ProblemsFor,
  ReportAnswer,
} from "@/lib/problems"
import { onCallKey, useWhen } from "@/components/oncall/use-oncall"

/** Every query about problems starts with this. */
const KEY = "problems"
export const problemKey = (...rest: string[]) => [KEY, ...rest]

export function useRefreshProblems() {
  const qc = useQueryClient()
  return () => {
    // The counts of the on-call page and its badge.
    void qc.invalidateQueries({ queryKey: onCallKey("work") })
    void qc.invalidateQueries({ queryKey: onCallKey("current") })
    return qc.invalidateQueries({ queryKey: [KEY] })
  }
}

/** What one object's page asks: may the user report, and what is known. The
 * page never waits for it, and a refusal only means no button. */
export function useProblemsFor(kind: ProblemKind | null, id: string) {
  return useQuery({
    queryKey: problemKey("for", kind ?? "", id),
    queryFn: () =>
      api<ProblemsFor>(
        `/api/problems/for/?object_type=${kind}&object_id=${id}`
      ),
    enabled: !!kind && !!id,
    staleTime: 60_000,
    retry: false,
  })
}

/** The open problem of one row of a list. The list asks once, for all rows. */
export function useOpenProblem(kind: ProblemKind, id: string) {
  return useQuery({
    queryKey: problemKey("open", kind),
    queryFn: () => api<OpenProblems>(`/api/problems/open/?object_type=${kind}`),
    select: (d) => d.ids[id] ?? null,
    staleTime: 60_000,
    retry: false,
  }).data
}

export function useProblemAccess() {
  return useQuery({
    queryKey: problemKey("access"),
    queryFn: () => api<ProblemAccess>("/api/problems/access/"),
    staleTime: 5 * 60_000,
    retry: false,
  })
}

export function useProblems(params: string, enabled = true, every = 60_000) {
  return useQuery({
    enabled,
    queryKey: problemKey("list", params),
    queryFn: () => api<Paginated<Problem>>(`/api/problems/?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: every,
  })
}

export function useProblem(id: string) {
  return useQuery({
    queryKey: problemKey("one", id),
    queryFn: () => api<ProblemDetail>(`/api/problems/${id}/`),
    refetchInterval: 15_000,
    retry: false,
  })
}

export function useMyReports(params: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: problemKey("mine", params),
    queryFn: () => api<Paginated<MyReport>>(`/api/problems/mine/?${params}`),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  })
}

/** For the count alone. */
const ONE = "page=1&page_size=1"

/** How many the user reported, for a tab. */
export const useMyReportCount = (enabled = true) =>
  useMyReports(ONE, enabled).data?.count || undefined

/** The numbers on the tabs of the page Problems: open problems, own reports,
 * rules, and objects without one. Nothing instead of 0. */
export function useProblemCounts(may: { problems: boolean; rules: boolean }) {
  const open = useProblems(`${ONE}&status=open`, may.problems)
  const mine = useMyReportCount()
  const rules = useProblemRules(undefined, may.rules)
  const uncovered = useQuery({
    queryKey: problemKey("uncovered", ONE),
    queryFn: () => api<Paginated<unknown>>(`/api/problems/uncovered/?${ONE}`),
    enabled: may.rules,
    staleTime: 60_000,
  })
  return {
    problems: open.data?.count || undefined,
    mine,
    rules: rules.data?.results.length || undefined,
    uncovered: uncovered.data?.count || undefined,
  }
}

export function useProblemRules(team?: string, enabled = true) {
  return useQuery({
    enabled,
    queryKey: problemKey("rules", team ?? ""),
    queryFn: () =>
      apiAll<ProblemRule>(`/api/problems/rules/${team ? `?team=${team}` : ""}`),
  })
}

export interface NewReport {
  object_type: ProblemKind
  object_id: string
  text: string
  affected: Affected
  since?: string
  other: boolean
}

export const sendReport = (body: NewReport) =>
  api<ReportAnswer>("/api/problems/reports/", {
    method: "POST",
    body: JSON.stringify(body),
  })

export const joinProblem = (
  id: string,
  body: { text: string; affected: Affected }
) =>
  api<unknown>(`/api/problems/${id}/join/`, {
    method: "POST",
    body: JSON.stringify(body),
  })

const PATHS: Record<ProblemAction, string> = {
  take: "take",
  hand_over: "hand-over",
  ask: "ask",
  note: "note",
  message: "message",
  solve: "solve",
  merge: "merge",
  reopen: "reopen",
  suspect: "suspect",
  not_suspected: "not-suspected",
  at_fault: "at-fault",
  make_set: "make-change-set",
  link_set: "link-change-set",
  unlink_set: "unlink-change-set",
}

/** The problem after it. That is another one after a merge, and `gone` when
 * the reader may not open it any more. */
interface ActionAnswer {
  id?: string
  gone?: boolean
  /** The change set that was made. */
  made?: Mini
}

/** One of the team's actions. The page is asked again afterwards. `quiet`: a
 * form shows what went wrong itself. */
export function useProblemAction(id: string, { quiet = false } = {}) {
  const refresh = useRefreshProblems()
  return useMutation({
    mutationFn: ({
      action,
      body = {},
    }: {
      action: ProblemAction
      body?: Record<string, unknown>
    }) =>
      api<ActionAnswer>(`/api/problems/${id}/${PATHS[action]}/`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: () => refresh(),
    onError: (e) => {
      if (!quiet) apiErrorToast(e)
      // Somebody else was faster: show what holds now.
      void refresh()
    },
  })
}

/** "09:12" today, else "Mon 2026-12-28 08:00". */
export function useMoment() {
  const { settings, today, formatTime } = useDateFormat()
  const when = useWhen()
  return (iso: string) =>
    dayIn(Date.parse(iso), settings.timezone) === today
      ? formatTime(iso)
      : when(iso)
}
