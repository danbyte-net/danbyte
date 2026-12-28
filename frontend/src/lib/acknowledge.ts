import { ApiError } from "@/lib/api"
import type { AlertSeverity } from "@/lib/api"
import type { Affected } from "@/lib/problems"

// The acknowledge link of an on-call mail (#245). Not through `api()`: these
// requests carry no session, no CSRF token and no change set, and a refusal
// must not send anybody to the login page.

export interface LinkAlert {
  title: string
  target: string
  severity: AlertSeverity
  opened_at: string
  state: "open" | "acknowledged" | "resolved"
  acknowledged_by: string | null
  acknowledged_at: string | null
}

/** A problem a user reported. */
export interface LinkReport {
  id?: string
  number: string
  object: string
  text: string
  affected: Affected
  reported_at: string
  state: "open" | "acknowledged" | "resolved"
  acknowledged_by: string | null
  acknowledged_at: string | null
}

export interface LinkAnswer {
  contact_name: string
  team_names: string[]
  alerts: LinkAlert[]
  problems?: LinkReport[]
}

/** The question whether to take somebody's turn. */
export interface LinkHandOver {
  id: string
  state: "open" | "accepted" | "declined"
  team_name: string
  asker_name: string
  start: string
  end: string
  note: string
}

export interface LinkHandOvers {
  contact_name: string
  requests: LinkHandOver[]
}

async function ask<T = LinkAnswer>(
  path: string,
  token: string,
  more?: object
): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ token, ...more }),
    credentials: "omit",
    cache: "no-store",
    referrerPolicy: "no-referrer",
  })
  if (!res.ok)
    throw new ApiError(res.status, await res.json().catch(() => null))
  return (await res.json()) as T
}

/** What the link is about. Changes nothing. */
export const lookAtLink = (token: string) =>
  ask("/api/oncall/acknowledge/look/", token)

/** Acknowledges the alerts and takes the problems that are still open. */
export const acknowledgeLink = (token: string) =>
  ask("/api/oncall/acknowledge/", token)

/** The hand-overs the link asks about. Changes nothing. */
export const lookAtHandOver = (token: string) =>
  ask<LinkHandOvers>("/api/oncall/hand-over-link/look/", token)

export const answerHandOver = (token: string, id: string, accept: boolean) =>
  ask<LinkHandOvers>("/api/oncall/hand-over-link/", token, { id, accept })

export type LinkProblem = "ended" | "busy" | "failed"

export const LINK_PROBLEMS: Record<LinkProblem, string> = {
  ended: "This link has ended.",
  busy: "Too many tries. Wait a minute.",
  failed: "Danbyte doesn't answer.",
}

export function linkProblem(err: unknown): LinkProblem {
  const status = err instanceof ApiError ? err.status : 0
  if (status === 404 || status === 400) return "ended"
  return status === 429 ? "busy" : "failed"
}
