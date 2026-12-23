import { useQuery } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { hostFilterParam } from "@/lib/connect-host"
import type { ConnectHost } from "@/lib/connect-host"

// Logins for the SSH terminal: one's own (monitoring/my_logins_api.py) and
// which one to connect to a machine as (monitoring/terminal_login.py).

export type MyLoginKind = "ssh_password" | "ssh_key"

export interface Named {
  id: string
  name: string
  color: string
}

export interface MyLogin {
  id: string
  name: string
  kind: MyLoginKind
  kind_label: string
  username: string
  port: number | null
  note: string
  secret_set_at: string | null
  last_used_at: string | null
  expires_at: string | null
  /** Why it can't be used now, or "". */
  problem: string
  default_sites: Named[]
  default_roles: Named[]
  default_device_types: Named[]
  default_tags: Named[]
  /** Picked for these alone. */
  default_devices: Named[]
  default_virtual_machines: Named[]
}

export interface MyLogins {
  mode: "on" | "keys" | "off"
  max_age_days: number | null
  show_own: boolean
  store_ready: boolean
  terminal_on: boolean
  logins: MyLogin[]
}

export const MY_LOGINS_URL = "/api/me/logins/"
export const MY_LOGINS_KEY = ["my-logins"]

export const myLoginsQuery = {
  queryKey: MY_LOGINS_KEY,
  queryFn: () => api<MyLogins>(MY_LOGINS_URL),
}

export function useMyLogins(enabled = true) {
  return useQuery({ ...myLoginsQuery, enabled })
}

// ── Connect as ──────────────────────────────────────────────────────────────

export interface LoginChoice {
  /** What the terminal is asked for: "personal:<id>", "device:<id>", … */
  choice: string
  source: "personal" | "device" | "shared"
  name: string
  username: string
  kind: MyLoginKind
  port: number
  problem: string
  /** For one's own: why it goes first here. */
  rule: "" | LoginRule
  /** On the Logins tab, for one's own. */
  last_used_at?: string | null
}

export type LoginRule = "picked" | "tag" | "device_type" | "role" | "site"

export interface LoginChoices {
  logins: LoginChoice[]
  /** The obvious one, "typed" or "". */
  best: string
  why: "" | "last" | "only" | LoginRule
  may_save: boolean
  keys_only: boolean
}

/** A host key the person has to agree to (monitoring/terminal_login.py). */
export interface HostKeyQuestion {
  address: string
  key_type: string
  fingerprint: string
  /** Seen on this machine before, or accepted for it by somebody. */
  seen: boolean
  accepted: boolean
  /** What is another one than last time, for this login. */
  changed: "" | "key" | "address"
  /** Agreeing accepts the key for everybody, not for this login alone. */
  whole: boolean
}

export function useLoginChoices(host: ConnectHost, enabled: boolean) {
  return useQuery({
    queryKey: ["login-choices", host.kind, host.id],
    queryFn: () =>
      api<LoginChoices>(
        `/api/monitoring/terminal-logins/?${hostFilterParam(host)}=${host.id}`
      ),
    enabled,
    // Rights and scopes move; what is offered is asked each time.
    staleTime: 0,
  })
}

/** What Connect offers on a machine, for its Logins tab. */
export interface LoginsHere extends LoginChoices {
  /** Logins of one's own can be used here. */
  own: boolean
  may_connect: boolean
  /** They may change this host, so they may set a shared login on it. */
  may_give: boolean
}

const hereUrl = (host: ConnectHost) =>
  `${MY_LOGINS_URL}here/?${hostFilterParam(host)}=${host.id}`
const hereKey = (host: ConnectHost) => ["logins-here", host.kind, host.id]

export function useLoginsHere(host: ConnectHost) {
  return useQuery({
    queryKey: hereKey(host),
    queryFn: () => api<LoginsHere>(hereUrl(host)),
    staleTime: 0,
  })
}

/** After a login was added, changed, used or picked: every list of them. */
export function refreshLogins(qc: QueryClient) {
  for (const queryKey of [MY_LOGINS_KEY, ["login-choices"], ["logins-here"]])
    void qc.invalidateQueries({ queryKey })
}

/** Have a login of one's own offered first on this machine, or (null) none. */
export async function pickHere(
  qc: QueryClient,
  host: ConnectHost,
  loginId: string | null
) {
  const now = await api<LoginsHere>(hereUrl(host), {
    method: loginId ? "PUT" : "DELETE",
    ...(loginId ? { body: JSON.stringify({ login: loginId }) } : {}),
  })
  qc.setQueryData(hereKey(host), now)
  refreshLogins(qc)
}

/** Whose login it is, for the picker's headings. */
export function whose(l: LoginChoice, host: ConnectHost): string {
  if (l.source === "personal") return "Yours"
  if (l.source === "shared") return "Shared"
  return host.kind === "device" ? "This device" : "This virtual machine"
}
