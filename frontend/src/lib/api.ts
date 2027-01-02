// Thin fetch wrapper for the v2 React frontend.
// Same-origin in production (Django serves the SPA), proxied to :8000 in
// dev via vite.config.ts. Carries Django's CSRF cookie automatically.

// The two runtime imports, themselves without imports; the rest are types,
// erased at compile time.
import { noteHeldEntries } from "@/lib/held-entries"
import { ACTIVE_HEADER, isActive } from "./activity"
import {
  CHANGE_SET_HEADER,
  VIEW_HEADER,
  assertLiveFile,
  changeSetFor,
  noteAnswer,
  noteView,
  viewFor,
} from "./change-set-request"
import type { Lane } from "@/components/floorplan/tray-lanes"
// The faceplate doc types live beside their algorithms in faceplate-layout.ts.
import type { RackMountBlock, RackMountInfo } from "./rack-mount"
import type {
  LookPayload,
  RackFrame,
  RackLookFields,
  RackLookOverrides,
  RailLimits,
  ResolvedRackLook,
} from "./rack-look"
import type { FaceplateDoc } from "@/lib/faceplate-layout"
import type { BuilderOp, Expr, VersionCond } from "@/lib/filter-expr"
import type { ModelPortsDoc } from "@/lib/model-ports"

const CSRF_COOKIE = "csrftoken"

function getCsrf(): string {
  if (typeof document === "undefined") return ""
  const m = document.cookie.match(new RegExp(`${CSRF_COOKIE}=([^;]+)`))
  return m ? decodeURIComponent(m[1]) : ""
}

// A global 401 handler, registered from the router root. When the server
// rejects a request as unauthenticated (session expired server-side), we
// notify the app so it can re-resolve auth (invalidate ["me"]) and the
// layout guard kicks the user to /login - instead of leaving stale chrome.
/** Asks who is there and settles once they proved it, or rejects when they
 * closed the question (lib/prove.ts). */
export interface ProofReason {
  /** What it is for: "accept the host key of sw-core-1". */
  to?: string
  /** How long it counts, in words (Settings → Security). */
  counts?: string
}
let onProof: ((why: ProofReason) => Promise<void>) | null = null
export function setProofHandler(
  fn: ((why: ProofReason) => Promise<void>) | null
) {
  onProof = fn
}

/** Something the server says once with a write that went well. */
export interface Notice {
  text: string
  /** A page of the app to go on to, and what the link is called. */
  page?: string
  label?: string
}
let onNotice: ((n: Notice) => void) | null = null
export function setNoticeHandler(fn: ((n: Notice) => void) | null) {
  onNotice = fn
}

let onUnauthorized: (() => void) | null = null
export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn
}

let onTenantDeleting: (() => void) | null = null
/** The tenant the person is in is being deleted (core/tenant_lock.py). */
export function setTenantDeletingHandler(fn: (() => void) | null) {
  onTenantDeleting = fn
}

export class ApiError extends Error {
  status: number
  body: unknown
  constructor(status: number, body: unknown, message?: string) {
    super(message ?? `API ${status}`)
    this.status = status
    this.body = body
  }
}

/** The server wants to know who is there first (auth_api/prove.py). */
export function wantsProof(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    err.status === 403 &&
    (err.body as { code?: unknown } | null)?.code === "proof_required"
  )
}

// ── Versions of what was read (#579) ───────────────────────────────────
// The server versions every single object with an ETag. It is kept beside the
// parsed body, so whatever a form was filled from can say which version that
// was. Only the object itself carries it: a copy has none.
const versions = new WeakMap<object, string>()
/** Versions this tab's own writes left behind: no news to it. */
const written = new Set<string>()

/** The version `data` was read at, or null when it has none (a list row). */
export function versionOf(data: unknown): string | null {
  return typeof data === "object" && data !== null
    ? (versions.get(data) ?? null)
    : null
}

export function setVersion(data: unknown, version: string | null): void {
  if (typeof data === "object" && data !== null && version)
    // Compression turns the tag into a weak one; it is the same version.
    versions.set(data, version.replace(/^W\//, ""))
}

export function wroteVersion(version: string): boolean {
  return written.has(version)
}

function keepVersion(res: Response, data: unknown, isWrite: boolean): void {
  const tag = (res.headers as Headers | undefined)?.get("ETag")
  if (!tag) return
  setVersion(data, tag)
  if (!isWrite) return
  written.add(tag.replace(/^W\//, ""))
  if (written.size > 50) written.delete(written.values().next().value!)
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await apiStatus<T>(path, init)).data
}

// Like `api`, but also returns the HTTP status. Use when the endpoint encodes
// meaning in the status beyond ok/not-ok - the certificate upload returns 201
// when a new row was authored and 200 when the PEM matched an already-seen
// certificate (dedup by fingerprint), and the UI reports the two differently.
export async function apiStatus<T>(
  path: string,
  init: RequestInit = {},
  asked = false
): Promise<{ data: T; status: number }> {
  const isMutation =
    init.method &&
    !["GET", "HEAD", "OPTIONS"].includes(init.method.toUpperCase())
  const headers = new Headers(init.headers)
  if (!headers.has("Accept")) headers.set("Accept", "application/json")
  if (isMutation) {
    headers.set("X-CSRFToken", getCsrf())
    // Don't force JSON on FormData - the browser must set its own multipart
    // Content-Type (with boundary). Only default JSON for other bodies.
    if (
      init.body &&
      !headers.has("Content-Type") &&
      !(init.body instanceof FormData)
    ) {
      headers.set("Content-Type", "application/json")
    }
  }
  if (isActive()) headers.set(ACTIVE_HEADER, "1")
  // Working in a change set: a write goes there, not live.
  const changeSet = changeSetFor(path, !!isMutation)
  if (changeSet) headers.set(CHANGE_SET_HEADER, changeSet)
  // Pages that show the set's changes as if they were live.
  const view = viewFor(path, !!isMutation)
  if (view) headers.set(VIEW_HEADER, view)
  const res = isMutation
    ? await fetchWithRetry(path, { credentials: "include", ...init, headers })
    : await fetchRead(path, { credentials: "include", ...init, headers })
  noteView((res.headers as Headers | undefined)?.get(VIEW_HEADER))
  // Skip the global handler ONLY for the /api/me/ auth probe - a 401 there is
  // the normal "logged out" signal, not a session that just expired. Match the
  // exact path (query string stripped); `includes("/api/me")` wrongly swallowed
  // 401s from sub-paths like /api/me/prefs/.
  const pathname = path.split("?")[0]
  if (res.status === 401 && pathname !== "/api/me/") {
    onUnauthorized?.()
  }
  if (!res.ok) {
    const err = await apiErrorOf(res, path)
    // Any write may first ask who is there. Asked here, once for all of them,
    // so no form can forget; then it goes on as if nothing happened.
    if (isMutation && !asked && onProof && wantsProof(err)) {
      await onProof((err as ApiError).body as ProofReason)
      return apiStatus<T>(path, init, true)
    }
    if (
      res.status === 409 &&
      (err.body as { code?: unknown } | null)?.code === "tenant_deleting"
    )
      onTenantDeleting?.()
    noteAnswer(res.status, err.body)
    throw err
  }
  if (res.status === 204) return { data: undefined as T, status: res.status }
  const data = (await res.json()) as T
  keepVersion(res, data, !!isMutation)
  noteHeldEntries(data)
  noteAnswer(res.status, data)
  const said = isMutation ? (data as Record<string, unknown> | null) : null
  if (typeof said?.notice === "string" && said.notice)
    onNotice?.({
      text: said.notice,
      page: said.notice_page as string | undefined,
      label: said.notice_label as string | undefined,
    })
  return { data, status: res.status }
}

// Large list pages (#452). The server lets one user have two pages above
// 1,000 rows in flight (API_LARGE_PAGE_THRESHOLD) and answers the next with
// 429 and Retry-After. The web app reads at most 1,000 a request, so it never
// meets that limit; a read above it still queues for one of two slots here.
// Any read answered 429 with a Retry-After is sent again after the wait.
export const LARGE_PAGE_ROWS = 1000
export const LARGE_PAGE_SLOTS = 2
const READ_RETRIES = 5
let largeInFlight = 0
const largeWaiting: (() => void)[] = []

function isLargePage(path: string): boolean {
  const size = Number(new URL(path, "http://x").searchParams.get("page_size"))
  return Number.isFinite(size) && size > LARGE_PAGE_ROWS
}

async function takeLargeSlot(): Promise<void> {
  if (largeInFlight < LARGE_PAGE_SLOTS) {
    largeInFlight++
    return
  }
  // Released slots pass straight to the next waiter; the count stays put.
  await new Promise<void>((resolve) => largeWaiting.push(resolve))
}

function releaseLargeSlot(): void {
  const next = largeWaiting.shift()
  if (next) next()
  else largeInFlight--
}

function retryAfterMs(res: Response): number | null {
  const raw = res.headers.get("Retry-After")
  const s = Number(raw)
  if (raw === null || !Number.isFinite(s)) return null
  return Math.min(Math.max(s, 1), 30) * 1000
}

// Two documents a person may have rendering at once (core/render_slots.py).
// Whoever prints a third waits for one to finish, up to a render's time limit.
const RENDER_RETRIES = 15

async function isRenderBusy(res: Response): Promise<boolean> {
  try {
    const body = (await res.clone().json()) as { code?: unknown }
    return body.code === "render_busy"
  } catch {
    return false
  }
}

/** `fetch`, sent again after the wait when the server is busy: a read always,
 * a write only when all it met was too many renders. */
export async function fetchWithRetry(
  path: string,
  init: RequestInit = {}
): Promise<Response> {
  const write = !["GET", "HEAD"].includes((init.method ?? "GET").toUpperCase())
  for (let attempt = 0; ; attempt++) {
    const res = await fetch(path, init)
    const wait = res.status === 429 ? retryAfterMs(res) : null
    if (wait === null) return res
    const busy = await isRenderBusy(res)
    const most = busy ? RENDER_RETRIES : write ? 0 : READ_RETRIES
    if (attempt >= most) return res
    await new Promise((r) => setTimeout(r, wait))
  }
}

async function fetchRead(path: string, init: RequestInit): Promise<Response> {
  if (!isLargePage(path)) return fetchWithRetry(path, init)
  await takeLargeSlot()
  try {
    return await fetchWithRetry(path, init)
  } finally {
    releaseLargeSlot()
  }
}

// The ApiError a failed response carries. Reads the body ONCE as text, then
// tries to parse JSON from it. Calling both .json() and .text() on the same
// Response throws - the body stream is single-use.
async function apiErrorOf(res: Response, path: string): Promise<ApiError> {
  const raw = await res.text()
  let body: unknown = raw
  try {
    body = JSON.parse(raw)
  } catch {
    /* keep the raw string */
  }
  const detail =
    body && typeof body === "object" && body !== null && "detail" in body
      ? String(body.detail)
      : raw.slice(0, 200)
  return new ApiError(res.status, body, `${path} → ${res.status} ${detail}`)
}

/** A file's own bytes as text, for previewing what an endpoint serves as a
 * download (a script run's CSV, say). `api()` always parses JSON. */
export async function apiText(path: string): Promise<string> {
  assertLiveFile()
  const res = await fetchWithRetry(path, {
    credentials: "include",
    headers: { Accept: "text/plain, */*" },
  })
  if (!res.ok) {
    throw new ApiError(res.status, null, `${path} → ${res.status}`)
  }
  return res.text()
}

// Human-readable message for a failed api() call. Prefers the DRF `detail`
// string, then the first field error ("field: message", unprefixed for
// non_field_errors), then the ApiError message with its "path → status "
// debugging prefix stripped. Use this (or apiErrorToast from lib/api-toast)
// instead of `(err as Error).message` - raw messages leak URLs and status
// codes into the UI.
export function apiErrorMessage(
  err: unknown,
  fallback = "Request failed"
): string {
  if (err instanceof ApiError) {
    const body = err.body
    if (body && typeof body === "object" && !Array.isArray(body)) {
      const rec = body as Record<string, unknown>
      if (typeof rec.detail === "string" && rec.detail) return rec.detail
      for (const [key, val] of Object.entries(rec)) {
        const first = firstErrorText(val)
        if (first)
          return key === "non_field_errors" ? first : `${key}: ${first}`
      }
    }
    const m = /^\S+ → \d+ ([\s\S]+)$/.exec(err.message)
    return m?.[1].trim() || err.message || fallback
  }
  if (err instanceof Error && err.message) return err.message
  return fallback
}

const INDEX_KEY = /^\d+$/

/** True for a dict of per-item errors keyed by the item's index, the shape
 * DRF gives a nested list (`{"1": {"name": ["…"]}}`). */
function isIndexDict(value: unknown): value is Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false
  const keys = Object.keys(value)
  return keys.length > 0 && keys.every((k) => INDEX_KEY.test(k))
}

/**
 * The per-item errors of a list field, by the position each item was sent
 * at, or null when `value` is not a per-item answer. DRF answers a nested
 * list as a dict keyed by index holding the failing items only
 * (`{"1": {...}}`); a hand-built answer (or one from before 0.20) is a list
 * with `{}` for the items that passed. Both read the same here. A list of
 * plain messages is about the list as a whole, not its items: null.
 */
export function itemErrors(value: unknown): unknown[] | null {
  if (Array.isArray(value)) {
    return value.some((v) => v && typeof v === "object") ? value : null
  }
  if (!isIndexDict(value)) return null
  const out: unknown[] = []
  for (const [k, v] of Object.entries(value)) out[Number(k)] = v
  for (let i = 0; i < out.length; i++) if (out[i] === undefined) out[i] = {}
  return out
}

/**
 * The first message in a DRF error value of any shape: a string, a list of
 * messages, a field dict, or per-item errors (either shape), which name the
 * item ("row 2, name: …").
 */
export function firstErrorText(value: unknown): string | null {
  if (typeof value === "string") return value || null
  const items = itemErrors(value)
  if (items) {
    for (let i = 0; i < items.length; i++) {
      const text = firstErrorText(items[i])
      if (text) return `row ${i + 1}, ${text}`
    }
    return null
  }
  if (Array.isArray(value)) {
    for (const v of value) {
      const text = firstErrorText(v)
      if (text) return text
    }
    return null
  }
  if (value && typeof value === "object") {
    for (const [k, v] of Object.entries(value)) {
      const text = firstErrorText(v)
      if (text) return k === "non_field_errors" ? text : `${k}: ${text}`
    }
  }
  return null
}

// ─── Domain types ──────────────────────────────────────────────────────

/** Which rules set a tag on an object, and since when. */
export interface AutomaticTag {
  since: string
  rules: {
    id: string
    name: string
    kind: "tag_rule" | "compliance_rule"
  }[]
}

export interface Tag {
  id: number
  name: string
  slug: string
  color: string
  text_color: string
  /** On an object: set by a rule. null = set by hand. */
  automatic?: AutomaticTag | null
  /** Number of objects tagged. Only present from the Tags management API. */
  usage_count?: number
  /** Site this catalog entry is scoped to - null means tenant-wide (Global).
   * Only present from the Tags management API. */
  owning_site?: { id: string; name: string } | null
  /** Deployment-global (no tenant): every tenant sees it. Only present from
   * the Tags management and picker APIs. */
  is_global?: boolean
  permissions?: ObjectPerms
}

/** Tag names used more than once among the tags this tenant sees. */
export interface TagDuplicates {
  count: number
  results: { name: string; ids: number[] }[]
}

/** POST /api/tags/<id>/merge/ answer. */
export interface TagMergeResult {
  moved: number
  already_tagged: number
  into: Tag
}

export interface TagWritePayload {
  name: string
  color?: string
}

// One object (in the active tenant) that carries a tag.
export interface TagUsageItem {
  type: string
  type_label: string
  id: string
  name: string
  /** Frontend detail path, e.g. /prefixes/<uuid>. */
  url: string
}

export interface TagUsage {
  count: number
  results: TagUsageItem[]
}

// Per-object, constraint-aware permission flags for the current user, emitted
// by the API on objects whose serializer mixes in ObjectPermsSerializerMixin
// (Prefix, Device, IPAddress). Prefer this over the type-level `canDo` map when
// present: it accounts for row-level RBAC constraints `canDo` can't see.
export interface ObjectPerms {
  change: boolean
  delete: boolean
  /** Prefixes only: may a prefix be created inside this one? False for a
   * site-limited creator under shared or another site's space. */
  add_child?: boolean
  /** Only present on types that report extra verbs (scripts). */
  run?: boolean
  trust?: boolean
}

/** The embedded VLAN mini-shape (VLANMiniSerializer) - zone rides along so
 * tables can render the zone chip without a second fetch. */
export interface VLANMini {
  id: string
  vlan_id: number
  name: string
  /** The VLAN's own display colour ("" when unset). */
  color?: string
  zone?: { id: string; name: string; color: string; text_color: string } | null
}

export interface Prefix {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  cidr: string
  /** Built-in discovery never contacts it (#451). Read-only here - set with
   * POST /api/discovery/exempt/. */
  scan_exempt?: boolean
  /** Backs a DHCP scope. */
  dhcp?: boolean
  status: StatusMini | null
  family: 4 | 6 | null
  utilisation_pct: number | null
  /** Small enough to enumerate host-by-host (show-available / next-available). */
  is_enumerable: boolean
  ip_count: number
  child_count: number
  /** DNS records whose address is in the prefix - detail responses only. */
  dns_record_count?: number
  /** Static routes with this prefix as their destination; detail only. */
  static_route_count?: number
  has_descendants: boolean
  site: { id: string; name: string } | null
  location: { id: string; name: string } | null
  /** What the block is for (IT, OT, …): global, or local to its site. */
  role?: PrefixRoleMini | null
  vlan: VLANMini | null
  /** The VLAN documents one VRF and the prefix sits in another. */
  vlan_vrf_mismatch: boolean
  vrf: { id: string; name: string; rd: string; color: string } | null
  gateway: string | null
  description: string
  auto_discover: boolean
  auto_assign_site: boolean
  /** Only the IP ranges inside the prefix are allocatable. */
  allocate_from_ranges: boolean
  /** The allocation ranges' accounting when `allocate_from_ranges` is on;
   * null when the prefix allocates from its whole network. */
  allocation: PrefixAllocation | null
  /** The site's gateway policy may create a gateway in this prefix. */
  auto_gateway: boolean
  monitoring_engine?: { id: string; name: string; is_local: boolean } | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface Paginated<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

// ─── Connect protocols (device "Connect" menu catalog) ──────────────────────

/** A tenant catalog entry for the device "Connect" menu - a launchable
 * protocol whose `url_template` carries `{host}`/`{username}`/`{port}`/`{name}`
 * placeholders substituted client-side, then handed to the OS scheme handler
 * (ssh://, rdp://, …). Managing these is gated on the `connectprotocol` verbs;
 * using the menu on a device is gated on the device `connect` verb. */
export interface ConnectProtocol {
  id: string
  name: string
  /** Launch URL with {host}/{username}/{port}/{name} placeholders. */
  url_template: string
  /** Lucide icon name (kebab-case), or "" for the generic fallback. */
  icon: string
  default_port: number | null
  /** Lower sorts first. */
  weight: number
  enabled: boolean
  description: string
  /** Optional targeting - empty = every device. A device matches when its type
   * is in device_types OR its role is in roles. */
  device_types_detail: { id: string; name: string }[]
  roles_detail: { id: string; name: string }[]
  created_at: string
  updated_at: string
}

export interface ConnectProtocolWritePayload {
  name: string
  url_template: string
  icon?: string
  default_port?: number | null
  weight?: number
  enabled?: boolean
  description?: string
  device_type_ids?: string[]
  role_ids?: string[]
}

// ─── Date & time display settings ────────────────────────────────────────
// Cascade: user pref ("auto" = inherit) → tenant override → deployment
// default. /api/me/ carries the RESOLVED values; the raw editable ones live
// on /api/me/prefs/, /api/tenant-settings/ and /api/deployment/email/.
export type DateFormat =
  "YYYY-MM-DD" | "DD.MM.YYYY" | "DD/MM/YYYY" | "MM/DD/YYYY" | "DD MMM YYYY"
export type TimeStyle = "24h" | "12h"

export interface DateTimeSettings {
  date_format: DateFormat
  time_style: TimeStyle
  /** IANA name, always resolved (never blank): the person's pick, else their
   * computer's, else the install's. */
  timezone: string
  /** The tenant or install shows one zone to everybody. */
  one_timezone?: boolean
}

// ─── Identity + permissions (GET /auth/me/) ─────────────────────────────
// Anonymous callers get { is_authenticated: false, perms: [] }.
/** A person's avatar: a palette key and their picture, if they set one.
 * Rides on every read shape that names a person (`lib/avatar.ts`). */
export interface UserAvatarInfo {
  /** Whose it is: what a name links to. Absent on a hidden person. */
  id?: number
  /** Null on a hidden person. */
  color: string | null
  url: string | null
  /** Somebody whose name the reader may not see: the grey icon. */
  hidden?: boolean
}

/** Whose names people kept to some sites see. */
export type PeopleVisibility = "tenant" | "site"

export interface Me {
  is_authenticated: boolean
  id?: number
  username?: string
  display_name?: string
  avatar?: UserAvatarInfo
  email?: string
  is_staff?: boolean
  is_superuser?: boolean
  perms: string[]
  /** Fine-grained RBAC map: object-type slug → granted actions. */
  permissions: Record<string, string[]>
  /** Whether a name leads to the person's page (`lib/people.ts`). */
  people_pages?: boolean
  can_manage_users?: boolean
  /** Deployment-tier admin (global email/LDAP/updates). Stricter than
   * can_manage_users - a tenant-narrowed grant doesn't qualify. */
  can_manage_deployment?: boolean
  /** The installation has one tenant. Only said to administrators. */
  one_tenant?: boolean
  /** May set/clear is_superuser - superuser, or an UNSCOPED grant carrying
   * the grant_superuser verb on users. */
  can_grant_superuser?: boolean
  can_edit_tenant?: boolean
  deployment_name?: string
  /** Custom browser-tab icon URL (Admin → Identity); null/absent = default. */
  favicon_url?: string | null
  login_logo_url?: string | null
  /** The theme of a browser where none was picked. */
  default_theme?: string
  /** Hide the local username/password form when SSO providers exist (#119).
   * Cosmetic de-emphasis - the API keeps accepting local credentials. */
  hide_local_login?: boolean
  /** Login page: offer "Forgot password?" (reset by email is on and mail
   * can be sent). Anonymous answer only. */
  password_reset_available?: boolean
  /** Where this account's password lives; only "local" can change it here.
   * "none" is a local account with no password yet. */
  password_source?: "local" | "ldap" | "sso" | "none"
  /** Whether to surface per-tenant human-readable numbers (numid) in the UI. */
  human_ids_enabled?: boolean
  /** Faceplates / photo ports draw "marked connected" ports lit like cabled. */
  faceplate_mark_connected_lit?: boolean
  /** Rendered faceplates print the interface prefix before each port group. */
  faceplate_group_labels?: boolean
  /** What every faceplate render prints inside each port marker; "" = nothing. */
  faceplate_port_labels?: PortLabelSource
  /** Text colour of those labels (#rrggbb). */
  faceplate_port_label_color?: string
  /** Whether the in-browser SSH terminal is enabled deployment-wide. */
  /** Whether anything is monitored in the active tenant. */
  monitoring_used?: boolean
  ssh_terminal_enabled?: boolean
  /** Where typed secrets are kept: the store in use ("" when none is set up)
   * and every store's name by kind. */
  secret_store?: { in: string; stores: Record<string, string> }
  /** First-run wizard: true once this tenant has completed or skipped it. */
  onboarding_dismissed?: boolean
  /** First-time setup: true once a deployment admin completed or skipped it. */
  setup_completed?: boolean
  active_tenant?: { id: string; name: string; slug: string } | null
  /** The tenant they are in, while it is being deleted; `active_tenant` is
   * null then. */
  tenant_deleting?: { id: string; name: string } | null
  /** Site-editor delegation: global toggle + sites this user may invite
   * viewers to ("all" for admins/global editors, else a list of site ids). */
  site_delegation_enabled?: boolean
  can_delegate_sites?: "all" | string[]
  /** Enhanced site separation (per-tenant effective): when on, forms filter
   * site pickers to editable_sites and lock single-site users' site fields. */
  site_separation?: boolean
  /** Sites this user may WRITE in - "all" for admins/cross-site editors. */
  editable_sites?: "all" | string[]
  /** Per-site settings: the tenant's allow switch + the sites whose settings
   * this user may manage ("all" | ids; [] hides the section). */
  site_settings_enabled?: boolean
  settings_sites?: "all" | string[]
  /** Second-factor state for the current account (preferences page). */
  mfa?: {
    require_mfa: boolean
    totp_confirmed: boolean
    email_available: boolean
  }
  /** Resolved date/time display settings (user → tenant → deployment). */
  datetime?: DateTimeSettings
  /** The tenant's rack capacity levels, in percent: above `warn` a rack is
   * filling up, above `critical` it is full. */
  capacity_thresholds?: { warn: number; critical: number }
}

// ─── Session login + MFA (POST /api/auth/...) ───────────────────────────────
export type MfaMethod = "totp" | "email"

export interface LoginResult {
  ok?: boolean
  mfa_required?: boolean
  methods?: MfaMethod[]
  /** The account requires a second factor but has none yet: enrol an
   * authenticator (totpSetup → totpConfirm) to finish signing in. */
  enrol_required?: boolean
  email_hint?: string | null
}

export interface TotpSetup {
  secret: string
  otpauth_uri: string
}

export const auth = {
  login: (username: string, password: string) =>
    api<LoginResult>("/api/auth/login/", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  verifyMfa: (method: MfaMethod, code: string) =>
    api<{ ok: boolean }>("/api/auth/mfa/verify/", {
      method: "POST",
      body: JSON.stringify({ method, code }),
    }),
  resendMfa: () =>
    api<{ ok: boolean }>("/api/auth/mfa/resend/", { method: "POST" }),
  logout: () => api<{ ok: boolean }>("/api/auth/logout/", { method: "POST" }),
  setPassword: (uid: string, token: string, password: string) =>
    api<{ ok: boolean; username: string }>("/api/auth/set-password/", {
      method: "POST",
      body: JSON.stringify({ uid, token, password }),
    }),
  /** Session only: an API token can't change a password. */
  changePassword: (current_password: string, new_password: string) =>
    api<{ ok: boolean; sessions_ended: number }>("/api/auth/password/change/", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),
  /** Always the same answer, whether or not the account exists. */
  requestPasswordReset: (identifier: string) =>
    api<{ detail: string }>("/api/auth/password-reset/", {
      method: "POST",
      body: JSON.stringify({ identifier }),
    }),
  confirmPasswordReset: (uid: string, token: string, password: string) =>
    api<{ ok: boolean }>("/api/auth/password-reset/confirm/", {
      method: "POST",
      body: JSON.stringify({ uid, token, password }),
    }),
  totpSetup: () =>
    api<TotpSetup>("/api/auth/mfa/totp/setup/", { method: "POST" }),
  totpConfirm: (code: string) =>
    api<{ ok: boolean }>("/api/auth/mfa/totp/confirm/", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
  totpDisable: () =>
    api<{ ok: boolean }>("/api/auth/mfa/totp/disable/", { method: "POST" }),
}

// ─── RBAC admin (users / groups / object permissions) ───────────────────────

export type RBACAction =
  | "view"
  | "add"
  | "change"
  | "delete"
  | "connect"
  | "reveal"
  | "use"
  | "subscribe"
  | "grant_superuser"
  | "run"
  | "trust"
  | "view_credits"
  | "set_default"
  | "view_config"
  | "view_cost"
  | "provision"
  | "scan"
  | "deploy"
  | "approve"
  | "approve_business"
  | "merge"
  | "merge_unapproved"
  | "override_block"
  | "hand_over_unasked"

export interface RBACUser {
  id: number
  username: string
  email: string
  first_name: string
  last_name: string
  is_active: boolean
  is_superuser: boolean
  is_staff: boolean
  last_login: string | null
  date_joined: string
  groups: { id: number; name: string }[]
  tenants: { id: string; name: string }[]
  auth_source: "local" | "ldap" | "sso"
  require_mfa: boolean
  mfa_active: boolean
  /** Through a permission; a superuser's own flag is `is_superuser`. */
  can_make_superusers?: boolean
  avatar?: UserAvatarInfo
}

export interface RBACUserWritePayload {
  username: string
  email?: string
  first_name?: string
  last_name?: string
  is_active?: boolean
  is_superuser?: boolean
  password?: string
  /** Email the user a set-your-own-password link instead of setting one. */
  send_invite?: boolean
  group_ids?: number[]
  tenant_ids?: string[]
  set_auth_source?: "local" | "ldap" | "sso"
  set_require_mfa?: boolean
  /** One-click site scoping - assembles the ObjectPermission combo server-side. */
  site_role?: SiteRolePayload
}

/** Site-scoped access assembled on user/group create (see assemble_site_role). */
export interface SiteRolePayload {
  role: "editor" | "viewer"
  site_ids: string[]
  /** editor only: no read-all grant → can't see other sites. */
  silo?: boolean
}

/** GET /api/users/<id>/access-summary/ - plain-language read of a user's reach. */
/** `/api/people/<id or @username>/page/`: a person as the reader may see
 * them (docs/features/people-pages.md). What they may not view is null. */
export interface PersonPage {
  id: number
  username: string
  display_name: string
  avatar: UserAvatarInfo | null
  is_you: boolean
  is_active: boolean
  email: string
  contact: { id: string; name: string; title: string; phone: string } | null
  sites: { all: boolean; sites: { id: string; name: string }[] } | null
  hours: PersonHours | null
  last_seen: string | null
  /** False: the install keeps no such times. */
  last_seen_shown: boolean
  work: Partial<
    Record<"task" | "change" | "delivery", { count: number; late: number }>
  >
  change_sets:
    | (Record<ChangeSetState, number> & {
        sent_back: number
        unapproved: number
        approved_by_them: number
      })
    | null
  can_view_access: boolean
}

export interface PersonHours {
  display: string
  /** The zone they are stated in. */
  tz: string
  open: boolean | null
  /** When that next changes; null = never, or unknown. */
  changes_at: string | null
}

export interface PersonAccess {
  summary: UserAccessSummary
  is_superuser: boolean
  groups: { id: number; name: string }[]
  /** Null for an administrator who may not read permissions. */
  grants: PersonGrant[] | null
  tokens: {
    id: string
    name: string
    mode: WriteMode
    secrets_now: boolean
    last_used_at: string | null
    expires_at: string | null
    is_expired: boolean
  }[]
  last_login: string | null
  date_joined: string
  auth_source: "local" | "ldap" | "sso"
  mfa_active: boolean
}

export interface PersonGrant {
  id: string
  name: string
  actions: string[]
  types: string[]
  sites: string[]
  site_limited: boolean
  constrained: boolean
  /** The groups that give it; empty = given to the person. */
  through: string[]
}

export interface UserAccessSummary {
  is_admin: boolean
  edit_scope: "all" | "sites" | "none"
  read_scope: "all" | "sites" | "none"
  editable_sites: { id: string; name: string }[]
}

export interface RBACGroup {
  id: number
  name: string
  description: string
  built_in: boolean
  user_count: number
  permission_count: number
  /** Its members can make superusers. */
  can_make_superusers?: boolean
}

/** Local IT per site (/api/rbac/site-access/, auth_api/site_access.py). */
export type SiteAccessSee = "all" | "own"

export interface SiteAccessState {
  /** The tenant's choice for new sites; null when it did not choose local IT. */
  see: SiteAccessSee | null
  head_office: { id: number; name: string } | null
  sites: {
    id: string
    name: string
    group: { id: number; name: string } | null
  }[]
}

export interface SiteAccessRequest {
  mode?: "one" | "local"
  sites?: string[] | "all"
  see?: SiteAccessSee
  head_office?: boolean
  /** Keep the choice for sites added later. */
  remember?: boolean
  /** Preview only: a site that isn't made yet. */
  new_site?: string
  /** A directory or SSO group to map to each group: keyed by site id or
   * `head_office`. */
  directory?: { source: string; groups: Record<string, string> }
}

/** Where a directory or SSO group comes from (`/api/rbac/site-access/directory/`):
 * `ldap`, `tenant_ldap` or `sso:<provider id>`. */
export interface SiteAccessSource {
  id: string
  kind: "ldap" | "sso"
  name: string
}

export interface SiteAccessMapping {
  /** `ldap:<pk>` or `sso:<pk>`. */
  id: string
  source: string
  source_name: string
  value: string
}

export interface SiteAccessDirectory {
  /** Configured sources the caller may manage; empty when none. */
  sources: SiteAccessSource[]
  groups: {
    id: number
    name: string
    kind: "site" | "head_office"
    site: { id: string; name: string } | null
    mappings: SiteAccessMapping[]
  }[]
}

export interface SiteAccessResult {
  preview: boolean
  groups: {
    action: "create" | "reuse"
    kind: "site" | "head_office"
    site: { id: string; name: string } | null
    group_id: number | null
    name: string
    sees: SiteAccessSee
    edits: boolean
    notes: string[]
    /** With a `directory` request: its group for this row. */
    directory?: {
      value: string
      action: "create" | "reuse" | "taken"
      taken_by: string | null
    } | null
  }[]
  changes: string[]
}

export interface RBACGroupWritePayload {
  name: string
  set_description?: string
  site_role?: SiteRolePayload
  /** A dashboard of the active tenant; null for none. */
  start_dashboard?: string | null
}

export interface ObjectPermission {
  id: string
  name: string
  description: string
  enabled: boolean
  object_types: string[]
  actions: RBACAction[]
  constraints: unknown | null
  tenants: { id: string; name: string }[]
  sites: { id: string; name: string }[]
  groups: { id: number; name: string }[]
  users: { id: number; username: string }[]
  created_at: string
  updated_at: string
}

export interface ObjectPermissionWritePayload {
  name: string
  description?: string
  enabled?: boolean
  object_types: string[]
  actions: RBACAction[]
  constraints?: unknown | null
  group_ids?: number[]
  user_ids?: number[]
  tenant_ids?: string[]
  site_ids?: string[]
}

export interface ObjectTypeMeta {
  slug: string
  label: string
  group: string
  actions: RBACAction[]
}

export interface RBACObjectTypes {
  object_types: ObjectTypeMeta[]
  actions: RBACAction[]
  /** Kinds that no webhook or automation may send out. */
  not_announced?: string[]
}

// ─── Per-table column preferences (/auth/prefs/columns/<table_id>/) ──────
export interface ColumnPrefData {
  /** Column ids in the user's chosen order (manageable columns only). */
  order: string[]
  /** Column ids the user has hidden. */
  hidden: string[]
  /** Column ids pinned to the left edge, in pin order. Absent on layouts
   * saved before pins existed - read as none. */
  pinned?: string[]
  /** Column id → width in whole pixels. A column without one is automatic. */
  widths?: Record<string, number>
}

export interface ColumnPref {
  /** Where the effective layout came from. `tenant_forced` = admin lock,
   * `preset` = a layout preset assigned to you, a group or everyone. */
  source: "user" | "preset" | "default" | "tenant_forced" | "none"
  data: ColumnPrefData | null
  is_forced: boolean
  /** The layout preset that supplies your default for this table - what
   * Reset returns to - even while your own layout wins. */
  preset?: { id: string; name: string } | null
}

/** One row of the bulk summary (GET /api/prefs/columns/) - table_id → this. */
export interface ColumnPrefSummary {
  source: ColumnPref["source"]
  is_forced: boolean
  has_user_row: boolean
  /** An administrator published columns for the tenant. */
  has_tenant_default: boolean
  /** The layout preset that supplies your default for the table. */
  preset?: { id: string; name: string } | null
}

// ─── Space map ─────────────────────────────────────────────────────────

/** `full` - inside (or exactly) a child prefix. `partial` - no child covers
 * it, but smaller children sit inside it. `free` - no child touches it. */
export type SpaceMapCellState = "free" | "partial" | "full"

/** A stretch of a cell, as `[start, end)` fractions of it, and the share of
 * that stretch really in use (1 = solid; less when it spans free gaps). */
export type SpaceMapSpan = [start: number, end: number, share: number]

export interface SpaceMapCell {
  cidr: string
  state: SpaceMapCellState
  /** Any child prefix touches the cell (full or partial). */
  used: boolean
  /** The cell is exactly an existing child prefix. */
  exact: boolean
  dirty: boolean
  ip_count: number
  /** Full: the covering prefixes, most specific first. Partial: the
   * outermost children inside the cell. At most three. */
  overlap_with: string[]
  /** How many prefixes `overlap_with` was cut from. */
  overlap_count: number
  /** Share of the cell's addresses the children take, 0-1. */
  used_fraction: number
  /** Where they sit. */
  used_spans: SpaceMapSpan[]
  /** IP ranges reaching a free or partly used cell (not ones wholly inside
   * a child prefix): how many, up to three labels, and where they sit. */
  range_count: number
  ranges: string[]
  range_spans: SpaceMapSpan[]
  /** Only populated for used cells - UUID of `overlap_with[0]`, so the map
   * can deep-link to its detail page. */
  prefix_id?: string | null
  /** The labelled prefix the cell sits in (or is): the most specific one with
   * a role. Its details are in the map's `labels` when it is among them. */
  label?: string | null
  /** That prefix's role, a key of the map's `roles`. */
  role?: string | null
  /** Under a label: the prefix itself, or a prefix inside it, takes the
   * cell. False: there is room here. */
  taken?: boolean
  /** In a prefix, with nothing in it: a prefix can be made here. */
  room?: boolean
  /** No prefix can go here: held for later, in a subnet that is in use, or
   * taken by a prefix the reader may not view. */
  closed?: "reserved" | "used" | "hidden" | null
  /** An existing prefix without a role: its description. */
  name?: string
  /** In a prefix: where smaller prefixes sit. */
  inner_spans?: SpaceMapSpan[]
  /** The labelled prefixes inside the cell, larger first. */
  role_spans?: SpaceMapRoleSpan[]
}

/** A labelled prefix inside a cell, as `[start, end)` fractions of it. */
export type SpaceMapRoleSpan = [start: number, end: number, role: string]

/** A prefix with a role, as the map names it. */
export interface SpaceMapLabel {
  cidr: string
  /** A key of the map's `roles`. */
  role: string
  description: string
  /** Prefixes inside it the reader may view. */
  prefixes: number
  /** Nothing at all is in it: no prefix, no address. */
  empty: boolean
}

/** The part of a prefix role a map paints with. */
export interface PrefixRoleRef {
  id: string
  name: string
  color: string
}

export interface SpaceMapRow {
  prefixlen: number
  count: number
  free_count: number
  partial_count: number
  /** Cells a prefix can be made in, in a prefix or outside every one. */
  available_count?: number
  dirty_count: number
  /** Cells an IP range reaches. */
  ranged_count: number
  /** Empty for a row past the +8 window - see `runs`. */
  cells: SpaceMapCell[]
  /** A row past the +8 window (`?deeper=`): runs of cells sharing a state,
   * as cell indexes, instead of thousands of cells. */
  runs?: SpaceMapRun[]
  /** What takes the cells of such a row; every other cell is available. */
  filled?: SpaceMapFilled[]
  /** The labelled stretches of such a row. */
  role_runs?: SpaceMapRoleRun[]
}

/** Cells `first`-`last` of a deep row under one role; see
 * `SpaceMapCell.taken`. */
export type SpaceMapRoleRun = [
  first: number,
  last: number,
  role: string,
  taken: boolean,
]

/** Cells `first`-`last` of a deep row that a prefix takes, with its role, or
 * that are closed; see `SpaceMapCell.closed`. */
export type SpaceMapFilled = [
  first: number,
  last: number,
  role: string | null,
  closed: "reserved" | "used" | "hidden" | null,
  /** A prefix of the row's own size; else one sits inside the cell. */
  exact: boolean,
]

/** Cells `first`-`last` of a deep row; `prefix` is the outermost child
 * prefix a used run sits in. */
export type SpaceMapRun = [
  first: number,
  last: number,
  state: SpaceMapCellState,
  dirty: boolean,
  ranged: boolean,
  prefix: string | null,
]

export interface SubnetDetailRow {
  label: string
  value: string
  mono: boolean
  copy: string
}

export interface SpaceMap {
  supported: boolean
  /** The CIDR the map is currently rooted at (the prefix, or a descended cell). */
  root?: string | null
  /** The most specific child prefix holding a zoomed view (null = the map's
   * own prefix) - free blocks on screen belong to it. */
  context?: { id: string; cidr: string; role?: PrefixRoleRef | null } | null
  /** The view's free space is in a Reserved prefix. */
  reserved?: boolean
  /** The roles the map refers to, by id. */
  roles?: Record<string, PrefixRoleRef>
  /** The largest labelled prefixes on the map, by prefix id. */
  labels?: Record<string, SpaceMapLabel>
  /** Labelled prefixes left out of `labels`. */
  labels_more?: number
  /** The prefixes without a role, while there are few enough to name all. */
  plain?: { id: string; cidr: string; description: string }[]
  subnet_details: SubnetDetailRow[] | null
  next_available: string[]
  rows: SpaceMapRow[]
  /** The row `?deeper=` one more would add, or null when the map ends. */
  more?: { prefixlen: number; count: number } | null
}

// ─── Picker shapes ─────────────────────────────────────────────────────

export interface VRFOption {
  id: string
  name: string
  rd: string
  color: string
}

export interface SiteOption {
  id: string
  name: string
}

export interface VLANOption {
  id: string
  vlan_id: number
  name: string
  site?: { id: string; name: string } | null
}

export interface TagOption {
  id: number
  name: string
  slug: string
  color: string
  text_color: string
  /** Deployment-global (no tenant) - marked in pickers. */
  is_global?: boolean
}

// ─── Write payloads ────────────────────────────────────────────────────

export interface PrefixAllocation {
  size: number
  used: number
  free: number
  ranges: { id: string; start_address: string; end_address: string }[]
}

export interface PrefixWritePayload {
  cidr: string
  status_id?: string | null
  role_id?: string | null
  vrf_id?: string | null
  site_id?: string | null
  location_id?: string | null
  vlan_id?: string | null
  gateway?: string | null
  description?: string
  auto_assign_site?: boolean
  allocate_from_ranges?: boolean
  auto_gateway?: boolean
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── IP ranges ─────────────────────────────────────────────────────────

export interface IPRange {
  id: string
  numid: number | null
  start_address: string
  end_address: string
  status: StatusMini | null
  family: number | null
  size: number | null
  /** `"exclusion"` when this range backs a DHCP scope exclusion. */
  dhcp?: "exclusion" | null
  vrf: { id: string; name: string; rd: string; color: string } | null
  prefix: PrefixMini | null
  role: IPRoleMini | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface IPRangeWritePayload {
  start_address: string
  end_address: string
  status_id?: string | null
  vrf_id?: string | null
  prefix_id?: string | null
  role_id?: string | null
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export interface IPRangeAvailable {
  size: number
  used: number
  available: number
  results: string[]
  truncated: boolean
}

// ─── RIRs + aggregates ─────────────────────────────────────────────────────

export interface RIR {
  id: string
  numid: number | null
  name: string
  slug: string
  is_private: boolean
  description: string
  aggregate_count: number
  created_at: string
  updated_at: string
}

export interface RIRWritePayload {
  name: string
  slug?: string
  is_private: boolean
  description?: string
}

export interface RIROption {
  id: string
  name: string
  slug: string
  is_private: boolean
}

export interface Aggregate {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  prefix: string
  family: number | null
  utilisation_pct: number | null
  rir: { id: string; name: string; slug: string; is_private: boolean } | null
  date_added: string | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface AggregateWritePayload {
  prefix: string
  rir_id: string
  date_added?: string | null
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── ASNs ──────────────────────────────────────────────────────────────────

export interface ASN {
  id: string
  numid: number | null
  asn: number
  rir: { id: string; name: string; slug: string; is_private: boolean } | null
  sites: { id: string; name: string }[]
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface ASNWritePayload {
  asn: number
  rir_id?: string | null
  site_ids?: string[]
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── IP addresses ──────────────────────────────────────────────────────

/** Planned equipment on its way: `late` once its expected day has passed. */
export type Arrival = "due" | "late"

export interface StatusMini {
  id: string
  name: string
  /** Behavior key (e.g. "planned" = reserved port); optional because some
   * embedded payloads predate it. */
  slug?: string
  color: string
  text_color: string
  /** The status a new object of its kind gets (its `default_for`); sent
   * where a map draws pills only for the exceptions. */
  is_default?: boolean
}

export interface IPRoleMini {
  id: string
  name: string
  color: string
  text_color: string
  icon: string
  is_gateway: boolean
  is_virtual: boolean
}

export interface DeviceMini {
  id: string
  name: string
}

export interface PrefixMini {
  id: string
  cidr: string
  vrf: { id: string; name: string; rd: string; color: string } | null
  site: { id: string; name: string } | null
  vlan: VLANMini | null
  gateway: string | null
}

export interface IPAddress {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  ip_address: string
  /**
   * DHCP state: `"leased"` = held now (reservation or active lease),
   * `"exclusion"` = inside a scope's exclusion range (static space, never
   * handed out), `"scope"` = inside a pool but not leased, `null` = not DHCP.
   */
  dhcp?: "leased" | "scope" | "exclusion" | null
  prefix: PrefixMini | null
  site: { id: string; name: string } | null
  status: StatusMini | null
  role: IPRoleMini | null
  assigned_device: DeviceMini | null
  assigned_interface: {
    id: string
    name: string
    device: { id: string; name: string }
  } | null
  assigned_vm?: { id: string; name: string; status: string } | null
  assigned_vm_interface?: {
    id: string
    name: string
    vm: { id: string; name: string }
  } | null
  /** L2 edge: the access switch + physical port this IP is reached through
   * (distinct from assigned_interface, which is the IP's own L3 port). */
  switch?: DeviceMini | null
  switch_interface?: {
    id: string
    name: string
    device: { id: string; name: string }
    virtual_chassis: { id: string; name: string } | null
  } | null
  mac_address: string
  dns_name: string
  /** Mask the address carries on its interface when it differs from the
   *  prefix's (a /31 link inside an aggregate); null = the prefix's. */
  mask_length: number | null
  /** address/length as it goes on the interface; null outside a prefix. */
  cidr: string | null
  /** Reachability bucket derived from the address: public/private/cgnat/special. */
  scope: string | null
  last_seen: string | null
  discovered: boolean
  flap_exclude: boolean
  /** Every check parked: nothing runs, nothing counts. Read-only here - set
   * with POST /api/monitoring/ips/<id>/exclude/. */
  monitoring_excluded?: boolean
  /** Built-in discovery never contacts it (#451). Read-only here - set with
   * POST /api/discovery/exempt/. */
  scan_exempt?: boolean
  /** The exempt prefix that covers it (detail only); ids null when the
   * prefix is not visible to the caller. */
  scan_exempt_via?: { id: string | null; cidr: string | null } | null
  /** Availability counts from here (a reset); null = all history counts. */
  availability_since?: string | null
  is_primary_for_device: boolean
  /** This address is its VM's primary IP (#122). */
  is_primary_for_vm?: boolean
  is_secondary_for_device?: boolean
  is_oob_for_device?: boolean
  /** Certificate assignments on the address - detail responses only. */
  certificate_count?: number
  /** Services on the address - detail responses only. */
  service_count?: number
  description: string
  reservation_note: string
  custom_fields: Record<string, unknown>
  tags: Tag[]
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface StatusOption {
  id: string
  name: string
  slug: string
  color: string
  text_color: string
  is_default: boolean
  is_available: boolean
  requires_note: boolean
  weight: number
}

export interface IPRoleOption {
  id: string
  name: string
  slug: string
  color: string
  text_color: string
  icon: string
  is_gateway: boolean
  is_virtual: boolean
  weight: number
}

// ─── IP status / role catalogs (full read+write) ───────────────────────────

// Object types a Status can be made "available to" - mirrors the backend
// api/status_registry.STATUSABLE_MODELS.
export const STATUSABLE_MODELS: { value: string; label: string }[] = [
  { value: "ipaddress", label: "IP addresses" },
  { value: "device", label: "Devices" },
  { value: "prefix", label: "Prefixes" },
  { value: "iprange", label: "IP ranges" },
  { value: "rack", label: "Racks" },
  { value: "cabinet", label: "Cabinets" },
  { value: "cluster", label: "Clusters" },
  { value: "virtualmachine", label: "Virtual machines" },
  { value: "cable", label: "Cables" },
  { value: "circuit", label: "Circuits" },
  { value: "powerfeed", label: "Power feeds" },
  { value: "coolingsource", label: "Cooling sources" },
  { value: "coolingfeed", label: "Cooling feeds" },
  { value: "wirelesslan", label: "Wireless LANs" },
  { value: "tunnel", label: "Tunnels" },
  { value: "location", label: "Locations" },
  { value: "room", label: "Rooms" },
  { value: "inventoryitem", label: "Inventory items" },
  { value: "module", label: "Modules" },
  { value: "maintenanceevent", label: "Maintenance & outage events" },
  { value: "natrule", label: "NAT rules" },
  { value: "applicationflow", label: "Application flows" },
  { value: "l2vpn", label: "L2VPNs" },
  { value: "staticroute", label: "Static routes" },
  { value: "bgpsession", label: "BGP sessions" },
  { value: "routinginstance", label: "Routing instances" },
  { value: "vtep", label: "VTEPs" },
  { value: "vlan", label: "VLANs" },
]

// api/status_registry.MONITORING_STATES - the six states a check can end in.
// A Status may claim one, renaming and recolouring it across the app.
export const MONITORING_STATES: { value: CheckStatus; label: string }[] = [
  { value: "up", label: "Up" },
  { value: "degraded", label: "Degraded" },
  { value: "down", label: "Down" },
  { value: "unknown", label: "Unknown" },
  { value: "stale", label: "Stale" },
  { value: "skipped", label: "Skipped" },
]

export interface Status {
  id: string
  name: string
  slug: string
  color: string
  text_color: string
  description: string
  weight: number
  available_to: string[]
  default_for: string[]
  is_available: boolean
  requires_note: boolean
  suppresses_alerts: boolean
  is_closed: boolean
  /** Planned work, not yet built: a cable in it draws as a planned run on
   * floor plans. */
  is_planned: boolean
  /** A planned status whose devices are not monitored (deliveries). */
  pauses_checks?: boolean
  /** The check state this status speaks for, "" when it is not a monitoring
   * status. See MONITORING_STATES. */
  monitoring_state: string
  usage_count: number
  /** The status page's IPs tab - addresses only. */
  ip_count?: number
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface StatusWritePayload {
  name: string
  color?: string
  description?: string
  weight?: number
  available_to?: string[]
  default_for?: string[]
  is_available?: boolean
  requires_note?: boolean
  suppresses_alerts?: boolean
  is_closed?: boolean
  is_planned?: boolean
  pauses_checks?: boolean
  monitoring_state?: string
}

export interface IPRole {
  id: string
  name: string
  slug: string
  color: string
  text_color: string
  description: string
  weight: number
  is_gateway: boolean
  is_virtual: boolean
  icon: string
  usage_count: number
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface PrefixRoleMini {
  id: string
  name: string
  slug: string
  color: string
  text_color: string
}

/** What a site's address block is for (docs/features/prefix-crud.md#prefix-roles):
 * global to the tenant, or local to one site. */
export interface PrefixRole extends PrefixRoleMini {
  description: string
  weight: number
  usage_count: number
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface PrefixRolePickerRow extends PrefixRoleMini {
  weight: number
  owning_site_id: string | null
}

export interface PrefixRoleWritePayload {
  name: string
  slug?: string
  color?: string
  description?: string
  weight?: number
  owning_site_id?: string | null
}

/** A row of a site's address plan (`/api/prefixes/site-plan/`). */
export interface SitePlanPrefixRow {
  kind: "prefix"
  id: string
  cidr: string
  family: 4 | 6
  prefixlen: number
  vrf: { id: string; name: string } | null
  /** Set only when the prefix is at another site than the plan's. */
  site: { id: string; name: string } | null
  /** The prefix's own site, whichever it is. */
  site_id: string | null
  role: PrefixRoleMini | null
  status: { id: string; name: string; color: string } | null
  vlan: { id: string; vlan_id: number; name: string } | null
  description: string
  /** How full: by the prefixes inside it, else by its addresses. */
  used_pct: number | null
  used_by: "prefixes" | "addresses" | null
  /** The largest free block inside it, e.g. "/20". */
  largest_free: string | null
  /** The built-in Reserved status: held for later, out of every figure. */
  reserved: boolean
  /** Nothing at all is in it: no prefix, no address. */
  empty: boolean
  permissions: { change: boolean; add_child: boolean }
}

/** Space inside a block no prefix takes. `whole`: the block is not split. */
export interface SitePlanGapRow {
  kind: "gap"
  cidr: string
  prefixlen: number
  family: 4 | 6
  whole: boolean
}

/** What is inside a block: 1 directly, 2 inside one of those. */
export type SitePlanChild = (SitePlanPrefixRow | SitePlanGapRow) & {
  depth: 1 | 2
}

export interface SitePlanBlock extends SitePlanPrefixRow {
  children: SitePlanChild[]
  children_more: number
  gaps_more: number
}

/** Blocks that touch, in one VRF. */
export interface SitePlanGroup {
  vrf: { id: string; name: string } | null
  family: 4 | 6
  first: string
  last: string
  /** As prefix lengths: "/19 + /20". */
  size: string
  /** The space nothing takes, the same way. */
  free: string
  /** Block ids, in address order. */
  blocks: string[]
}

/** One family of a site's space, blocks past the listed ones included. */
export interface SitePlanTotal {
  family: 4 | 6
  size: string
  split_pct: number | null
  free: string
  reserved: string
}

export interface SitePlan {
  site: { id: string; name: string }
  groups: SitePlanGroup[]
  totals: SitePlanTotal[]
  /** Each role's share, largest first. */
  roles: { id: string; name: string; color: string; size: string }[]
  blocks: SitePlanBlock[]
  /** Blocks past the ones listed. */
  blocks_more: number
  unlabelled: boolean
}

export interface IPRoleWritePayload {
  name: string
  color?: string
  description?: string
  weight?: number
  is_gateway?: boolean
  is_virtual?: boolean
  icon?: string
}

export interface DeviceOption {
  id: string
  name: string
}

// ─── DCIM: manufacturers / device types / devices ───────────────────────────

export interface Manufacturer {
  id: string
  numid: number | null
  name: string
  slug: string
  url: string
  description: string
  tags: Tag[]
  device_type_count: number
  module_type_count: number
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface ManufacturerWritePayload {
  name: string
  url?: string
  description?: string
  tag_ids?: number[]
}

export interface ManufacturerOption {
  id: string
  name: string
}

export type DeviceStatus =
  "active" | "planned" | "staged" | "offline" | "inventory" | "decommissioning"

// ─── Site map (geographic) ───────────────────────────────────────────────
export interface SiteMapSite {
  id: string
  name: string
  latitude: number | null
  longitude: number | null
  /** Marker color (#rrggbb) or "" for the theme default. */
  color: string
  /** Lucide icon name shown in the pin, or "". */
  icon: string
  region: { id: string; name: string } | null
  device_count: number
  floor_plan_count: number
  /** First few floor plans - popover jump-offs into the drill-down. */
  floor_plans: { id: string; name: string }[]
  /** Worst monitoring status across the site's device IPs, or null. */
  check: string | null
  can_edit: boolean
}

/** The display fields a device contributes to the map - shared by a placed
 * device pin ({@link SiteMapDevice}) and a marker's linked device, so both
 * popovers render the same detail set. */
export interface SiteMapDeviceInfo {
  id: string
  name: string
  site: { id: string; name: string } | null
  role: { name: string; color: string; icon: string } | null
  status: { name: string; color: string } | null
  device_type: string | null
  numid: number | null
  description: string
  serial_number: string
  asset_tag: string
  primary_ip: { id: string; ip_address: string; dns_name: string } | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  /** Front rack-face image of the device type, if uploaded. */
  front_image: string | null
  /** Worst monitoring status across the device's IPs, or null. */
  check: string | null
}

export interface SiteMapDevice extends SiteMapDeviceInfo {
  latitude: number
  longitude: number
  fov: SiteMapFov | null
  /** Role allows a field-of-view cone (cameras). */
  has_fov: boolean
  can_edit: boolean
}

export interface SiteMapFov {
  direction: number | null
  deg: number | null
  distance_m: number | null
  ptz: boolean
}

/** A free-standing marker (tile-type / device-role vocabulary). */
export interface SiteMapMarker {
  id: string
  latitude: number
  longitude: number
  label: string
  description: string
  /** Null with `device_hidden` when the reader may not view the device. */
  device: SiteMapDeviceInfo | null
  device_hidden?: boolean
  type: {
    id: string
    name: string
    color: string
    icon: string
    has_fov: boolean
  } | null
  fov: SiteMapFov | null
}

/** A derived site-to-site connection edge (circuit / tunnel / cable). */
export interface SiteMapConnection {
  id: string
  kind: "circuit" | "tunnel" | "cable"
  name: string
  site_a: { id: string; name: string; latitude: number; longitude: number }
  site_z: { id: string; name: string; latitude: number; longitude: number }
  color: string
  status: { name: string; color: string } | null
  meta: Record<string, unknown>
  /** `?include=capacity` only - see `SiteMapLineCapacity`. A cable edge's
   * links are every link its site pair's cables carry, `a` at `site_a`. */
  capacity?: SiteMapCapacity | null
  links?: SiteMapLink[]
  link_count?: number
  /** A circuit to a provider network (#466): `site_z` is the network's
   * marker (`pn:<id>`, at its placed point), not a site. */
  provider_network?: { id: string; name: string }
}

/** A provider network on the site map (#466): placed at the centroid of
 * the sites it serves (off them), with the circuits that reach it. */
export interface SiteMapProviderNetwork {
  id: string
  name: string
  service_id: string
  /** Its marker's colour (#540): its own, else its provider's; blank is
   * the neutral marker. */
  color?: string
  provider: { id: string; name: string; color?: string }
  latitude: number
  longitude: number
  site_ids: string[]
  circuits: {
    id: string
    cid: string
    site: { id: string; name: string }
    type: string | null
    status: { name: string; color: string } | null
    color: string
    commit_rate_kbps: number | null
  }[]
}

/** `GET /api/site-map/connections/`. */
export interface SiteMapConnections {
  connections: SiteMapConnection[]
  provider_networks?: SiteMapProviderNetwork[]
  /** `?include=dependencies` (#450). */
  dependencies?: SiteMapDependencyLine[]
}

/** One end of a device-to-device dependency line on the site map. */
export interface SiteMapDependencyEnd {
  lat: number
  lng: number
  device_id: string
  device_name: string
  site_id: string | null
}

/** A dependency line on the site map (#450): between two devices with
 * their own coordinates (upstream at `a`), or the dependencies between two
 * placed sites aggregated per medium and kind (upstreams at `site_a`). */
export type SiteMapDependencyLine =
  | {
      id: string
      kind: "devices"
      dependency_kind: DependencyKind
      medium: DependencyMediumRef | null
      redundancy_group: string
      a: SiteMapDependencyEnd
      z: SiteMapDependencyEnd
    }
  | {
      id: string
      kind: "sites"
      dependency_kind: DependencyKind
      medium: DependencyMediumRef | null
      site_a: SiteMapConnection["site_a"]
      site_z: SiteMapConnection["site_z"]
      count: number
      pairs: {
        upstream: { id: string; name: string }
        downstream: { id: string; name: string }
        redundancy_group: string
      }[]
    }

/** Where a site map line's speed comes from (#246): a circuit's `commit`
 * rate, its terminations' `port` / upstream speeds, the `interface`s cabled
 * to it, a tunnel's own figure (`override`), or the lower end speed of a
 * `cable` link. */
export type LinkCapacitySource =
  "commit" | "port" | "interface" | "override" | "cable" | "mixed"

/** One link's speed in kbps; `up_kbps` only when the other direction
 * differs. `label` is the short form: `10G`, `500M`, `100/20M`. */
export interface LinkCapacity {
  kbps: number
  up_kbps: number | null
  source: LinkCapacitySource
  label: string
}

/** A line's speed: its one link's, or its links added up (`2×10G` when they
 * match, else the sum). `count` links have a known speed and `unknown` do
 * not - a cable that carries no link at all counts as one unknown. */
export interface SiteMapCapacity extends LinkCapacity {
  count: number
  unknown: number
}

/** One end of a link on the site map. */
export interface SiteMapLinkEnd {
  site_id: string | null
  /** What the end lands on, when you may view it. */
  device: { id: string; name: string } | null
  /** A tunnel end on a virtual machine. */
  virtual_machine?: { id: string; name: string } | null
  /** `kind`: interface, vm_interface, front_port / rear_port (a splitter),
   * circuit_termination… `speed_kbps` is an interface's parsed speed. */
  port: {
    id: string
    name: string
    kind: string
    speed_kbps: number | null
  } | null
  /** It lands on something you may not view (or, for a circuit end, you may
   * not view cables) - nothing about it is sent. */
  restricted: boolean
  /** A circuit end: the termination's own figures. */
  termination?: {
    id: string
    side: "A" | "Z"
    port_speed_kbps: number | null
    upstream_speed_kbps: number | null
  }
}

/** An end-to-end link behind a site map line: a circuit, a tunnel, or a
 * cable run from port to port through any patch panels. */
export interface SiteMapLink {
  a: SiteMapLinkEnd
  z: SiteMapLinkEnd
  /** Null when no speed is known, or a cable link has an end you may not
   * view. */
  capacity: LinkCapacity | null
  /** The cable carrying it; null for circuits and tunnels. */
  cable_id: string | null
}

/** What `?include=capacity` adds to a site map connection or cable. */
export interface SiteMapLineCapacity {
  capacity: SiteMapCapacity | null
  /** The first 50 links. */
  links: SiteMapLink[]
  link_count: number
}

/** The vector basemap's label language (core DeploymentSettings
 * MAP_LABEL_CHOICES). */
export type MapLabelLanguage =
  "en" | "en_local" | "browser" | "browser_local" | "local"

export interface SiteMapPayload {
  tiles: {
    url: string
    attribution: string
    osm_default: boolean
    satellite: { url: string; attribution: string }
    /** The street basemap kind (#467). `url` above stays the raster
     * fallback for a browser without WebGL. */
    basemap?: "raster" | "vector"
    vector?: { url: string; attribution: string; osm_default: boolean }
    /** The label language for this user (their preference, else the
     * deployment default). */
    labels?: MapLabelLanguage
  }
  sites: SiteMapSite[]
  devices: SiteMapDevice[]
  markers: SiteMapMarker[]
  regions: SiteMapRegion[]
  /** The boxes of the floor plans made from the map the reader may view. */
  plan_footprints?: SiteMapPlanFootprint[]
}

/** A floor plan's box on the Site map (its geo anchor). An aligned floor
 * plan (a building) is one footprint: `id` its ground level, `name` the
 * floor plan's, `levels` every level's name in order. */
export interface SiteMapPlanFootprint {
  id: string
  name: string
  /** The floor plan (stack) it is a floor of. */
  stack: string
  site_id: string | null
  /** [south, west, north, east] in degrees. */
  bbox: [number, number, number, number]
  /** The floors it stands for, lowest first (one for a single floor). */
  levels?: string[]
}

/** GeoJSON Polygon/MultiPolygon geometry - an OSM-sourced region boundary. */
export interface GeoBoundary {
  type: "Polygon" | "MultiPolygon"
  coordinates: unknown[]
}

/** A region with a stored boundary, shaded under the site-map markers. */
export interface SiteMapRegion {
  id: string
  name: string
  color: string
  boundary: GeoBoundary
}

/** One result row from /api/regions/boundary-lookup/ (Nominatim search). */
export interface BoundaryCandidate {
  label: string
  kind: string
  boundary: GeoBoundary
}

/** One result row from /api/sites/geocode/ (Nominatim address search). */
export interface GeocodeCandidate {
  label: string
  kind: string
  latitude: number
  longitude: number
}

/** Derived, most-severe-passed-milestone lifecycle state. "" = no dates. */
export type LifecycleState = "" | "supported" | "eos" | "security_ended" | "eol"

/** A platform's OS lifetime as the bars read it (#436): what was entered
 * wins, field by field; the end-of-life mapping fills the blanks while that
 * feature is on. `effective_source` says where the end came from (else the
 * start): "entered" or a source key ("endoflife_date"). */
export interface EffectiveOsDates {
  effective_release?: string | null
  effective_end?: string | null
  effective_source?: string | null
}

/** The soonest dated end across a device's or VM's lifecycle sources
 * (#436) - the lists' Next end of life column. Coverage carries no start. */
export interface LifecycleNext {
  source: "hardware" | "os" | "coverage" | "software"
  end: string
  start: string | null
}

/** Vendor lifecycle window (LifecycleMixin) - DeviceType + Platform. */
export interface LifecycleInfo {
  /** GA / first-ship date - the start of the lifetime bar. */
  release_date: string | null
  end_of_sale: string | null
  end_of_security_updates: string | null
  /** End of life - the end of the lifetime bar. */
  end_of_support: string | null
  /** Vendor EoL notice URL. */
  lifecycle_url: string
  lifecycle_state: LifecycleState
}

/** A port marker anchored on a device-type photo. x/y/w/h are normalized
 * 0..1 (x,y = the marker's CENTER) so they scale to any render + to 3D. */
export type { ModelPort, ModelPortsDoc } from "@/lib/model-ports"

export interface ImagePortMarker {
  kind: string
  name: string
  x: number
  y: number
  w: number
  h: number
}
export interface ImagePorts {
  front: ImagePortMarker[]
  rear: ImagePortMarker[]
  /** Per side, saved from the editor: the display size and the photo's
   * calibration. */
  view?: { front?: PhotoView; rear?: PhotoView }
}

/** One side's `view`. A `scale` that is present replaces the upload size
 * everywhere the photo is drawn: a fraction of the natural width (1 =
 * pixel-true), null = fit the pane. Without one the photo draws at its
 * upload size. */
export interface PhotoView {
  scale?: number | null
  cal?: PhotoCalibration | null
}

/** How big a photo really is (#277): two guides at fractions of its width
 * with the real distance between them, and the DIN rail's centreline as a
 * fraction of its height (null = not marked). True width = span_mm /
 * (right - left). */
export interface PhotoCalibration {
  left: number
  right: number
  span_mm: number
  rail: number | null
}

/** A calibration with the whole photo's true width, mm (0.1). */
export interface ResolvedPhotoCalibration extends PhotoCalibration {
  photo_mm: number
}

/** Where a type's face images came from: a model pack's Blender renders,
 * a browser render ("generated") or a hand upload. */
export type ImageSourceKind = "pack" | "generated" | "uploaded"

export interface ImagesSource {
  front: ImageSourceKind | null
  rear: ImageSourceKind | null
  iso: ImageSourceKind | null
  /** The pack the `pack` faces came from, and whether they still match. */
  pack: { name: string; version: string; current: boolean; note: string } | null
}

export interface DeviceType extends LifecycleInfo {
  id: string
  numid: number | null
  name: string
  manufacturer: { id: string; name: string } | null
  model: string
  part_number: string
  /** Default OS platform for devices of this type (effective-platform fallback). */
  platform: { id: string; name: string } | null
  u_height: number
  /** Horizontal rack footprint - "half" mounts two side-by-side per U. */
  rack_width: "full" | "half"
  /** Photo size on the topology Diagram; "" inherits. */
  topology_photo_size?: "" | TopologyPhotoSize
  /** Lucide icon name on maps and floor plans; "" uses the role's. */
  icon?: string
  description: string
  /** Absolute URL of the front rack-face image, or null. */
  front_image: string | null
  /** Absolute URL of the rear rack-face image, or null. */
  rear_image: string | null
  /** The ¾ view rendered from the 3D model, or null. */
  iso_image?: string | null
  /** LEDs projected onto the generated faces (api.model_studio). */
  image_leds?: ImageLeds | null
  /** Modules the generated images show: bay name → module type id. */
  model_reference?: Record<string, string> | null
  /** The model has images to (re)generate (detail reads only). */
  images_pending?: boolean
  /** Where each face came from (detail reads only, api.model_studio). */
  images_source?: ImagesSource | null
  /** Download URL of the type's 3D model (binary glTF), or null. */
  model_3d?: string | null
  model_3d_fit?: Model3DFit
  model_3d_up?: Model3DUp
  model_3d_front?: Model3DFront
  /** Ports mapped onto the 3D model (lib/model-ports); null = none. */
  model_ports?: ModelPortsDoc | null
  /** Its far-distance copy's URL, or null. */
  model_3d_far?: string | null
  /** What the model's named anchors hold (detail reads only). */
  model_3d_scan?: ModelScan | null
  /** The model Danbyte generates while the type has none (#544, detail
   * reads only): its URL, the ports it places and its slot count. */
  model_3d_generated?: {
    url: string
    model_ports: ModelPortsDoc | null
    bays?: number
  } | null
  /** The model's views with parts that move (detail reads only). */
  model_3d_views?: ModelView[]
  /** Saved front-panel layout (drag-and-drop builder); null = auto layout. */
  faceplate: FaceplateDoc | null
  /** Port markers anchored on the front/rear photo; null = none placed. */
  image_ports: ImagePorts | null
  /** Occupies both rack faces (hatched on the opposite face in elevations). */
  is_full_depth: boolean
  /** Draw a 3D model generated from its ports and bays while it has none. */
  model_3d_generate?: boolean
  airflow: string
  /** How the hardware is cooled (#434); "" reads as air. */
  cooling_method: string
  /** Heat it gives off (W) where that is not its allocated draw; null
   * counts its draw. */
  heat_output_w: number | null
  weight: string | null
  weight_unit: string
  subdevice_role: string
  exclude_from_utilization: boolean
  /** The body's size in mm, one decimal; null when unknown. A type that
   * mounts on DIN rails needs its width and height. */
  width_mm: number | null
  height_mm: number | null
  depth_mm: number | null
  /** The DIN rail profiles the type mounts on; empty = not DIN-mounted. */
  din_profiles: DinProfile[]
  /** The rail's centreline below the body's top edge, in mm; null = the
   * middle of the body. */
  din_rail_mm: number | null
  /** Rack ears and where they fit (api.rack_mount); null = not recorded. */
  rack_mount?: RackMountBlock | null
  /** A camera's lenses; null = none of its own. */
  camera?: DeviceTypeCamera | null
  /** A UPS's or battery cabinet's figures; null = it is neither. */
  ups?: DeviceTypeUps | null
  /** A PLC module's channels (#570); null = none of its own. */
  io?: StationIo | null
  /** Its own channels, else its model pack's, with the printed summary. */
  io_effective?: (StationIo & { summary: string }) | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  device_count: number
  /** Every component-template kind summed - detail responses only (0 on
   * list, where it isn't rendered). */
  component_count: number
  /** Per-kind template counts, keyed by the Components tab's sub slugs. */
  component_counts?: Record<string, number>
  /** SNMP sensors bound to this type - detail responses only (0 on list). */
  sensor_count: number
  /** Documents attached to the type - detail responses only (0 on list). */
  document_count: number
  owning_site?: { id: string; name: string } | null
  /** A site's local copy: the global type it was copied from. */
  copied_from?: { id: string; name: string } | null
  copied_at?: string | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

/** One difference between a local copy and its origin
 * (`GET /api/{device,module}-types/<id>/copy-diff/`). */
export interface TypeCopyChange {
  key: string
  kind: "field" | "template"
  label: string
  /** Fields: the field name. */
  field?: string
  /** Templates: the template list (`interface_templates`, …) and name. */
  section?: string
  name?: string
  change: "added" | "removed" | "changed"
  before?: unknown
  after?: unknown
  /** A changed template's changed values. */
  attrs?: { field: string; before: unknown; after: unknown }[]
}

export interface TypeCopyConflict {
  key: string
  label: string
  name: string | null
  local: unknown
  origin: unknown
}

export interface TypeCopyDiff {
  origin: { id: string; name: string } | null
  copied_at: string | null
  origin_updated: boolean
  /** What the copy changed since it was made. */
  local: TypeCopyChange[]
  /** What the origin changed since. */
  origin_changes: TypeCopyChange[]
  conflicts: TypeCopyConflict[]
  same_shape: boolean
}

export interface TypeCopyMember {
  id: string
  name: string
  site: { id: string; name: string } | null
  can_change: boolean
}

export interface DeviceTypeWritePayload {
  subdevice_role?: string
  exclude_from_utilization?: boolean
  name: string
  manufacturer_id?: string | null
  model?: string
  part_number?: string
  platform_id?: string | null
  u_height?: number
  rack_width?: "full" | "half"
  topology_photo_size?: "" | TopologyPhotoSize
  icon?: string
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
  faceplate?: FaceplateDoc | null
  image_ports?: ImagePorts | null
  is_full_depth?: boolean
  model_3d_generate?: boolean
  airflow?: string
  cooling_method?: string
  heat_output_w?: number | null
  weight?: string | null
  weight_unit?: string
  width_mm?: number | null
  height_mm?: number | null
  depth_mm?: number | null
  din_profiles?: DinProfile[]
  din_rail_mm?: number | null
  rack_mount?: RackMountBlock | null
  camera?: DeviceTypeCamera | null
  /** A UPS's or battery cabinet's figures; null = it is neither. */
  ups?: DeviceTypeUps | null
  io?: StationIo | null
  release_date?: string | null
  end_of_sale?: string | null
  end_of_security_updates?: string | null
  end_of_support?: string | null
  lifecycle_url?: string
}

/** The compact device type - DeviceTypeMiniSerializer: the `device_type` a
 * device row carries, and the picker shape (?picker=1). */
export interface DeviceTypeMini {
  id: string
  name: string
  manufacturer: string | null
  manufacturer_id: string | null
  /** Lucide icon name; "" uses the role's. */
  icon?: string
  u_height: number
  rack_width: "full" | "half"
  is_full_depth: boolean
  /** Body width and height in mm; what a cabinet drawing sizes it by. */
  width_mm: number | null
  height_mm: number | null
  depth_mm?: number | null
  /** Empty = not DIN-mounted. */
  din_profiles: DinProfile[]
  /** The rail's centreline below the body's top edge; null = the middle. */
  din_rail_mm: number | null
  /** Rack ears and where they fit (api.rack_mount); null = not recorded. */
  rack_mount?: RackMountBlock | null
  front_image: string | null
  rear_image: string | null
  /** The ¾ view rendered from the type's 3D model, or null. */
  iso_image?: string | null
  /** The front photo's calibration, with its true width; null when it has
   * none. A device's own `image_ports` calibration wins over it. */
  front_cal?: ResolvedPhotoCalibration | null
  release_date?: string | null
  end_of_support?: string | null
  lifecycle_state?: LifecycleState
}

/** Picker shape (?picker=1) - DeviceTypeMiniSerializer. */
export type DeviceTypeOption = DeviceTypeMini

export interface ImageAttachment {
  id: string
  image: string
  /** Small generated JPEG; null on uploads from before thumbnails. */
  thumbnail: string | null
  name: string
  sort_order: number
  /** Stored file name, e.g. "rack-front.png". */
  filename: string
  /** Lower-case extension without the dot, e.g. "png". */
  extension: string
  /** Pixel size and byte size, recorded at upload. Null when the file could
   * not be parsed, and on rows uploaded before they were recorded. */
  width: number | null
  height: number | null
  size: number | null
  created_at: string
  updated_at: string
}

// ─── Documents ──────────────────────────────────────────────────────────
// A file upload OR an external link attached to any object (device, rack,
// site, location). Exactly one of `file`/`url` is set per document. Files are
// streamed through the auth-checked `download_url`; the raw storage path is
// never exposed.
export interface DocumentCategory {
  id: string
  name: string
  slug: string
  color: string
}

export type DocumentLinkStatus = "unknown" | "ok" | "broken"

export interface Document {
  id: string
  /** `app.model` label of the owning object, e.g. "api.device". */
  object_type: string
  object_id: string
  name: string
  description: string
  /** Category id, or null when uncategorized. */
  category: string | null
  category_detail: { id: string; name: string; color: string } | null
  /** Set for link documents; null for file documents. */
  url: string | null
  /** Set for file documents; null for link documents. */
  file_name: string | null
  /** Auth-checked stream at /api/documents/<id>/download/ (file docs only). */
  download_url: string | null
  link_status: DocumentLinkStatus
  link_checked_at: string | null
  /** Id of the document this one replaces, or null. */
  supersedes: string | null
  sort_order: number
  created_at: string
  updated_at: string
}

/** A site with its region - what device, rack and VM rows embed. */
export interface SiteRegionMini {
  id: string
  name: string
  region?: { id: string; name: string; slug: string } | null
}

/** How the 3D room sizes a model: fitted to the hardware, or its own size. */
export type Model3DFit = "auto" | "native"
export type Model3DUp = "y" | "z"
export type Model3DFront = "+z" | "-z" | "+x" | "-x"

/** What a model's empty bays show: their cover (`empty:` node), the
 * modelled hole (also the cover node), or nothing. */
export type ModelEmptyMode = "filler" | "hole" | "nothing"

/** One of a device's module bays, for a model that names bays
 * (api.model_3d.effective). */
export interface ModelBay {
  name: string
  /** What the hardware prints on the bay; printed on the installed
   * module's `label:bay` field (else the position, else the name). */
  label?: string
  /** What `{module}` resolves to in the installed module's port names. */
  position: string
  /** A module is installed (whether or not its type has a model). */
  installed: boolean
  /** The installed module type's model, or null. */
  part: { url: string; far_url: string | null } | null
  /** The view that opens the part this bay sits in (`Model3DEffective.views`);
   * absent for a bay that is always reachable. */
  view?: string
  /** The bay whose module is so wide that it covers this one too. */
  covered_by?: string
}

/** A view of a 3D model with parts that move (`model3d: views:` in a pack,
 * api.model_views). */
export interface ModelView {
  id: string
  name: string
  /** Where the camera stands; without it the model's `view:<id>` empty says. */
  camera?:
    "front" | "rear" | "top" | "left" | "right" | "front-high" | "rear-high"
  /** The part it looks at; without it the whole device. */
  look_at?: string
  /** `turn` in degrees about the part's axis, `slide` in mm along it. */
  move?: {
    part: string
    turn?: number
    slide?: number
    hide?: boolean
    step?: number
  }[]
  /** An animation in the model, instead of `move`. */
  play?: string
}

/** What the 3D room draws for a device: its own model, else its type's. */
export interface Model3DEffective {
  url: string
  /** The far-distance copy, or null. */
  far_url?: string | null
  source: "device" | "type"
  fit: Model3DFit
  up: Model3DUp
  front: Model3DFront
  /** Danbyte generated it from the type's components (#544). */
  generated?: boolean
  /** The device's module bays when the model names bays, else empty. */
  bays?: ModelBay[]
  empty_mode?: ModelEmptyMode
  /** Its views with parts that move; absent when it has none. */
  views?: ModelView[]
}

/** What an uploaded model's named anchors hold (api.model_anchors):
 * `summary` like "7 bays, 53 ports, 54 LEDs"; `warnings` the names that
 * match nothing in the type, and the type's bays the model lacks. */
export interface ModelScan {
  summary: string
  counts: {
    bays: number
    empties: number
    ports: number
    leds: number
    port_covers?: number
  }
  warnings: string[]
}

/** LEDs placed on the generated faces, the `image_ports` shape with kind
 * "led" (api.model_studio). */
export interface ImageLed {
  kind: "led"
  name: string
  bay?: string
  source?: string
  x: number
  y: number
  w: number
  h: number
}
export interface ImageLeds {
  front: ImageLed[]
  rear: ImageLed[]
}

/** An LED binding from a model's `leds:` block. */
export type ModelLedBindings = Record<string, { source?: string }>

/** `GET /api/device-types/{id}/studio/`: what the image renderer needs. */
export interface DeviceTypeStudio {
  model: {
    url: string
    fit: Model3DFit
    up: Model3DUp
    front: Model3DFront
    empty_mode: ModelEmptyMode
    /** The type's generated model (#544). */
    generated?: boolean
  } | null
  size_mm: {
    width_mm: number | null
    height_mm: number | null
    depth_mm: number | null
  }
  frame_mm: [number, number | null]
  bays: (ModelBay & {
    module_type: { id: string; name: string } | null
    leds: ModelLedBindings
  })[]
  leds: ModelLedBindings
  ports: Record<string, [string, string]>
  token: string
  pending: boolean
  generated: string[]
  /** Images and the port map made by hand: kept unless confirmed. */
  hand_made: string[]
}

/** `GET /api/devices/{id}/studio/`: the same for one device's own faces. */
export interface DeviceStudio {
  frame_mm: [number, number | null] | null
  size_mm: DeviceTypeStudio["size_mm"]
  leds: ModelLedBindings
  bay_leds: Record<string, ModelLedBindings>
  ports: Record<string, [string, string]>
  own_image_ports: boolean
  /** Port covers its ports in use hide (api.port_covers). */
  covers?: string[]
  bay_covers?: Partial<Record<string, string[]>>
}

export interface Model3DOptions {
  fit?: Model3DFit
  up?: Model3DUp
  front?: Model3DFront
  /** Keep the port mapping on a replaced model ("1"), the new model's
   * upright size as JSON `[w, h, d]` in `ports_bounds`. */
  keep_ports?: "1"
  ports_bounds?: string
}

/** `GET/PUT /api/{device-types|devices}/{id}/model-ports/`. */
export interface ModelPortsState {
  /** The object's own mapping (a device's override), or null. */
  model_ports: ModelPortsDoc | null
  /** What a save names; a stale one answers 409. */
  version: string
  /** A device: the mapping it draws and whose it is - `anchors` when the
   * model's own `port:` nodes place them. */
  effective?: ModelPortsDoc | null
  source?: "anchors" | "own" | "type" | null
}

export function saveModelPorts(
  kind: "device-types" | "devices",
  id: string,
  body: { version: string; model_ports: ModelPortsDoc | null }
): Promise<ModelPortsState> {
  return api<ModelPortsState>(`/api/${kind}/${id}/model-ports/`, {
    method: "PUT",
    body: JSON.stringify(body),
  })
}

/** Who carries an uploaded 3D model. */
export type Model3DOwnerKind =
  "device-types" | "devices" | "module-types" | "accessory-types"

/** Set or replace a 3D model (a .glb); `lod: "far"` sets the far-distance
 * copy. The answer is the object with the upload's `model_scan`. */
export function uploadModel3D<T>(
  kind: Model3DOwnerKind,
  id: string,
  glb: Blob,
  opts: Model3DOptions = {},
  lod: "full" | "far" = "full"
): Promise<T & { model_scan?: ModelScan }> {
  const fd = new FormData()
  fd.append("file", glb, "model.glb")
  for (const [k, v] of Object.entries(opts)) if (v) fd.append(k, v)
  const path = lod === "far" ? "model-far" : "model"
  return api<T & { model_scan?: ModelScan }>(`/api/${kind}/${id}/${path}/`, {
    method: "POST",
    body: fd,
  })
}

/** Remove an object's own 3D model (with its far copy), or only the far
 * copy. */
export function deleteModel3D(
  kind: Model3DOwnerKind,
  id: string,
  lod: "full" | "far" = "full"
): Promise<void> {
  const path = lod === "far" ? "model-far" : "model"
  return api<void>(`/api/${kind}/${id}/${path}/`, { method: "DELETE" })
}

export interface Device {
  /** How it hangs and is aimed on its floor plan; null when it is on none
   * the reader may view. Detail only. */
  floor_pose?: DeviceFloorPose | null
  id: string
  numid: number | null
  name: string
  /** Built-in discovery never contacts it (#451). Read-only here - set with
   * POST /api/discovery/exempt/. */
  scan_exempt?: boolean
  /** Download URL of the device's own 3D model, or null (inherits). */
  model_3d?: string | null
  model_3d_fit?: Model3DFit
  model_3d_up?: Model3DUp
  model_3d_front?: Model3DFront
  /** The model the 3D room draws for it, or null. */
  model_3d_effective?: Model3DEffective | null
  /** Its own port mapping on the model; null inherits the type's. */
  model_ports?: ModelPortsDoc | null
  /** Its own model's far-distance copy, or null. */
  model_3d_far?: string | null
  /** Its own model's anchors (detail reads only). */
  model_3d_scan?: ModelScan | null
  /** PRTG registration: follow policies, always, or never. */
  prtg_sync?: PrtgSync
  /** What PRTG polls instead of the primary address ("" = the primary). */
  prtg_host?: string
  /** On a save that changed the PRTG setting: what the plan made of it. */
  prtg_plan?: PrtgSavePlan | null
  /** Per-device photo-port override; null = inherit the type's layout. */
  image_ports?: DeviceType["image_ports"] | null
  /** Topology card lines for this device; null inherits the view, role
   * or global list, `[]` = name only. */
  topology_card?: string[] | null
  /** Photo size on the topology Diagram; "" inherits. */
  topology_photo_size?: "" | TopologyPhotoSize
  /** What the topology prints its ports by (#541); "" inherits the map. */
  topology_port_name?: "" | TopologyPortName
  /** Its own icon on maps and floor plans; "" uses its type's, then its
   * role's. */
  icon?: string
  device_type: DeviceTypeMini | null
  site: SiteRegionMini | null
  role: {
    id: string
    name: string
    slug: string
    color: string
    icon: string
  } | null
  platform:
    | ({
        id: string
        name: string
        slug: string
        release_date?: string | null
        end_of_support?: string | null
        lifecycle_state?: LifecycleState
        /** The version operators want running (#395); "" = no target. */
        target_version?: string
        /** End-of-life data (#8); null while the feature is off. */
        eol?: EolInfo | null
      } & EffectiveOsDates)
    | null
  /** Read-only: the device's own platform, else its type's default. */
  effective_platform: {
    id: string
    name: string
    target_version?: string
  } | null
  status: StatusMini | null
  serial_number: string
  asset_tag: string
  /** The software version running (#395). */
  software_version?: string
  /** The version it should run; null = no target. Read-only. */
  software_target?: SoftwareTarget | null
  /** Set when an integration filled software_version; read-only. */
  software_version_seen_at?: string | null
  /** Where software_version came from (#451); read-only, "" when blank. */
  software_version_source?: SoftwareVersionSource
  /** Last day of the unit's hardware warranty (#421). */
  warranty_end?: string | null
  /** When it should arrive, while its status is a planned one. */
  expected_on?: string | null
  /** Read-only: on its way (`due`, or `late` past its day), else null. */
  arrival?: Arrival | null
  order_ref?: string
  /** Support & warranty coverage (#421), derived server-side. */
  coverage?: DeviceCoverageBrief
  /** The soonest end across hardware, OS and coverage (#436). */
  lifecycle_next?: LifecycleNext | null
  /** Open vulnerability records (#451): on table rows while the feature
   * is on, else null. */
  vulnerabilities?: HostVulnerabilities | null
  /** Open-match summary (#451): table rows and the detail read. */
  vulnerability_summary?: HostVulnerabilitySummary | null
  /** The day of the newest update on it; null when nobody knows. */
  os_updated_on?: string | null
  /** The locate beacon while it is on (docs/dcim/devices.md → Locate). */
  locate?: { until: string; at: string | null; by: string } | null
  description: string
  // ─── Promoted built-in fields (visibility is admin-controlled) ──────────
  comments: string
  airflow: string
  /** Read-only: the device's own airflow, else its type's default. */
  effective_airflow?: string
  /** How the device is cooled (#434); "" inherits its type's. */
  cooling_method?: string
  /** Read-only: its own cooling method, else its type's, else "air". */
  effective_cooling_method?: string
  /** The body size in mm; null inherits its type's. */
  width_mm?: number | null
  height_mm?: number | null
  depth_mm?: number | null
  /** Read-only: its own size, else its type's, else null. */
  effective_width_mm?: number | null
  effective_height_mm?: number | null
  effective_depth_mm?: number | null
  /** Port labels on this device's faceplate renders: inherit / on / off. */
  port_labels: DevicePortLabels
  latitude: string | null
  longitude: string | null
  location: { id: string; name: string } | null
  /** The room it stands in, inside its location. */
  room?: RoomRef | null
  cluster: { id: string; name: string } | null
  virtual_chassis: {
    id: string
    name: string
    is_master: boolean
    member_count: number
  } | null
  vc_position: number | null
  vc_priority: number | null
  /** The PLC station it is a module of (#570). */
  station?: DeviceStationRef | null
  station_slot?: number | null
  config_template: {
    own: { id: string; name: string } | null
    resolved: { id: string; name: string } | null
  } | null
  /** This device's own config-context data, merged last; null = none. */
  local_context_data?: Record<string, unknown> | null
  primary_ip: { id: string; ip_address: string; dns_name: string } | null
  secondary_ip?: { id: string; ip_address: string; dns_name: string } | null
  oob_ip?: { id: string; ip_address: string; dns_name: string } | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  interface_count: number
  ip_count: number
  hardware_count: number
  console_count: number
  power_count: number
  /** Cooling intakes + outflows (#434); detail only. */
  cooling_count?: number
  /** Its type is a UPS or a battery cabinet (detail only). */
  has_ups?: boolean
  /** Detail payload only; 0 on the list. */
  front_port_count?: number
  rear_port_count?: number
  service_count: number
  /** Installed software rows (#436), list and detail - the Software tab. */
  install_count?: number
  /** Device profiles in order, with their assignment state. */
  device_profiles?: HostDeviceProfile[]
  /** The VM this device runs as (a virtual router); detail only, null
   * when there is none or the caller may not view it. */
  backing_vm?: { id: string; name: string; intended: boolean } | null
  /** Per-tab counts served on the detail payload only. */
  routing_count?: number
  image_count?: number
  /** Certificate assignments plus SSH host keys - the Certificates & keys tab. */
  certificate_count?: number
  contact_count?: number
  document_count?: number
  // ─── Rack placement (DCIM racks) ─────────────────────────────────────
  /** Lowest rack unit the device occupies, or null if unplaced. */
  position: number | null
  /** Mounted face; "" means full-depth (occupies both faces). */
  face: "front" | "rear" | ""
  /** Which half of the U a half-width device sits in; "" for full-width. */
  rack_side: "left" | "right" | ""
  /** Zero-U side mounting: the rail a vertical strip (PDU) bolts to. */
  mount: "side_left" | "side_right" | ""
  /** Bottom of the side-mounted strip above the base plate (mm). */
  mount_offset_mm: number | null
  /** Vertical extent of the strip in U; null draws ~¾ of the rack. */
  mount_span_u: number | null
  /** The rack's 0U channel (a rack pathway row) it sits in, or null. */
  mount_pathway?: string | null
  /** Which of its type's ear positions it is fitted at; "" the default. */
  ear_position?: "front" | "mid" | "rear" | "reversed" | "none" | ""
  /** How it sits on the rails (api.rack_mount), read-only. */
  rack_mount?: RackMountInfo
  /** Read-only, derived from the device type. */
  u_height: number
  /** Read-only, derived from the device type ("full" when untyped). */
  rack_width: "full" | "half"
  rack: {
    id: string
    name: string
    u_height: number
    starting_unit: number
    desc_units: boolean
  } | null
  // ─── Cabinet placement (DIN rails, #277) ─────────────────────────────
  /** The cabinet the device sits in - never a rack as well. */
  cabinet: { id: string; name: string } | null
  /** The cabinet's rail it sits on; null in no cabinet, or in one off any
   * rail. */
  din_rail: { id: string; label: string; profile: DinProfile } | null
  /** From the rail's left end to the device's left edge, in mm; null off a
   * rail. */
  din_offset_mm: number | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface DeviceWritePayload {
  name: string
  prtg_sync?: PrtgSync
  prtg_host?: string
  device_type_id?: string | null
  site_id?: string | null
  role_id?: string | null
  platform_id?: string | null
  status_id?: string | null
  serial_number?: string
  asset_tag?: string
  /** The software version running (#395). */
  software_version?: string
  /** Last day of the hardware warranty (#421). */
  warranty_end?: string | null
  expected_on?: string | null
  order_ref?: string
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
  rack_id?: string | null
  position?: number | null
  face?: "front" | "rear" | ""
  rack_side?: "left" | "right" | ""
  mount?: "side_left" | "side_right" | ""
  mount_offset_mm?: number | null
  mount_span_u?: number | null
  /** A row of the rack's pathways (`/api/rack-pathways/pin/` makes one). */
  mount_pathway_id?: string | null
  /** The same by the 0U channel's key; an inherited one is pinned. "" clears. */
  mount_pathway_key?: string
  ear_position?: "front" | "mid" | "rear" | "reversed" | "none" | ""
  /** A rail sets its cabinet; a rail without an offset takes the first gap
   * from the left the device fits in. */
  cabinet_id?: string | null
  din_rail_id?: string | null
  din_offset_mm?: number | null
  // ─── Promoted built-in fields (visibility is admin-controlled) ──────────
  comments?: string
  airflow?: string
  cooling_method?: string
  width_mm?: number | null
  height_mm?: number | null
  depth_mm?: number | null
  port_labels?: DevicePortLabels
  latitude?: string | null
  longitude?: string | null
  location_id?: string | null
  room_id?: string | null
  cluster_id?: string | null
  virtual_chassis_id?: string | null
  vc_position?: number | null
  vc_priority?: number | null
  station_id?: string | null
  station_slot?: number | null
  config_template_id?: string | null
  local_context_data?: Record<string, unknown> | null
  topology_card?: string[] | null
  topology_photo_size?: "" | TopologyPhotoSize
  /** What the topology prints its ports by (#541); "" inherits the map. */
  topology_port_name?: "" | TopologyPortName
  icon?: string
}

// Admin-controlled visibility for the promoted built-in Device fields.
// Served by GET /api/deployment/device-fields/ (all booleans). When the
// endpoint is unavailable (404 before it lands, or a network error) the form
// and detail page fall back to DEFAULT_DEVICE_FIELD_VISIBILITY below.
export interface DeviceFieldVisibility {
  comments: boolean
  location: boolean
  cluster: boolean
  airflow: boolean
  cooling_method: boolean
  latitude: boolean
  longitude: boolean
}

/** Floor-plan tile popover config - the deployment-default editor's shape
 * (GET/PUT /api/deployment/floorplan-popover/). `available` + `defaults` come
 * from the server so the field vocabulary lives in one place. */
export interface FloorplanPopoverSettings {
  popover_fields: string[]
  tile_overrides: Record<string, string[]>
  available: string[]
  defaults: string[]
  /** Tenant layer only: whether this tenant overrides the deployment default.
   * Its own switch, independent of the UI-policy group. */
  override?: boolean
  /** Tenant layer only: what it inherits when `override` is false. */
  deployment_defaults?: {
    popover_fields: string[]
    tile_overrides: Record<string, string[]>
  }
}

/** The EFFECTIVE config for the active tenant (GET /api/floorplan-popover/) -
 * what the canvas renders from. A tile-type slug absent from `tile_overrides`
 * inherits `fields`. */
export interface FloorplanPopoverConfig {
  fields: string[]
  tile_overrides: Record<string, string[]>
}

export const DEFAULT_DEVICE_FIELD_VISIBILITY: DeviceFieldVisibility = {
  comments: true,
  location: true,
  cluster: false,
  airflow: false,
  cooling_method: false,
  latitude: false,
  longitude: false,
}

// ─── DCIM: device roles ─────────────────────────────────────────────────────

/** What a role or tile type suggests for a new tile. */
export type DefaultMount = "" | "wall" | "ceiling"

export interface DeviceRole {
  id: string
  numid: number | null
  name: string
  slug: string
  color: string
  icon: string
  is_patch_panel: boolean
  has_fov: boolean
  /** How a new tile is mounted; "" on the floor. */
  default_mount?: DefaultMount
  /** Photo size on the topology Diagram; "" inherits. */
  topology_photo_size?: "" | TopologyPhotoSize
  config_template: { id: string; name: string } | null
  description: string
  custom_fields: Record<string, unknown>
  tags: Tag[]
  device_count: number
  vm_count: number
  /** Local to this site under enhanced site separation; null = global. */
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface DeviceRoleWritePayload {
  owning_site_id?: string | null
  is_patch_panel?: boolean
  has_fov?: boolean
  /** How a new tile is mounted; "" on the floor. */
  default_mount?: DefaultMount
  topology_photo_size?: "" | TopologyPhotoSize
  name: string
  slug?: string
  color?: string
  icon?: string
  config_template_id?: string | null
  description?: string
  custom_fields?: Record<string, unknown>
  tag_ids?: number[]
}

export interface DeviceRoleOption {
  id: string
  name: string
  slug: string
  color: string
  /** How a device of the role is mounted on a floor plan; "" on the floor. */
  default_mount?: DefaultMount
  /** Local to this site under enhanced site separation; null = global. */
  owning_site?: { id: string; name: string } | null
}

// ─── DCIM: platforms ────────────────────────────────────────────────────────

export interface PlatformGroup {
  id: string
  numid: number | null
  name: string
  slug: string
  parent: { id: string; name: string; slug: string } | null
  description: string
  platform_count: number
  child_count: number
  created_at: string
  updated_at: string
}

export interface PlatformGroupWritePayload {
  name: string
  slug?: string
  parent_id?: string | null
  description?: string
}

/** Picker shape (?picker=1) - PlatformGroupMiniSerializer. */
export interface PlatformGroupOption {
  id: string
  name: string
  slug: string
}

export interface Platform extends LifecycleInfo, EffectiveOsDates {
  id: string
  numid: number | null
  name: string
  slug: string
  group: { id: string; name: string; slug: string } | null
  manufacturer: { id: string; name: string; slug: string } | null
  config_template: { id: string; name: string } | null
  /** The version operators want running (#395); "" = no target. */
  target_version?: string
  /** Regex that reads the version out of SNMP sysDescr (#451). */
  version_pattern?: string
  /** The OS's SPDX licence expression, for the SBOM; "" = unknown. */
  license?: string
  /** Package URL template for the SBOM ({version}, {os_version}). */
  purl_template?: string
  /** CPE 2.3 template for the SBOM ({version}, {os_version}). */
  cpe_template?: string
  description: string
  tags: Tag[]
  /** End-of-life data (#8); null while the feature is off. */
  eol?: EolInfo | null
  device_count: number
  /** Virtual machines running this platform. */
  vm_count: number
  /** Local to this site under enhanced site separation; null = global. */
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

/** End-of-life status of a platform, from its endoflife.date mapping (#8). */
export type EolStatus = "supported" | "ending" | "eol" | "unknown"
export interface EolInfo {
  status: EolStatus
  source?: string
  product?: string
  cycle?: string
  release_date?: string | null
  support_until?: string | null
  eol_date?: string | null
  lts?: boolean
  latest_version?: string
  synced_at?: string | null
  /** The product or cycle has left the catalog; the facts are the last known. */
  missing?: boolean
}

// ─── Applications and installed software (#436) ────────────────────────

/** `?picker=1` rows; `path` reads "Parent › Child". */
export interface ApplicationMini {
  id: string
  numid?: number | null
  name: string
  slug: string
  path: string
  depth: number
  /** Direct children the reader may view. */
  child_count: number
}

/** One cycle an application's installs run, with its catalog facts. */
export interface ApplicationEolCycle extends EolInfo {
  cycle: string
}

/** An application's end-of-life block; null while the feature is off. */
export interface ApplicationEol {
  source: string | null
  product: string | null
  cycles: ApplicationEolCycle[]
}

/** A cycle on the End of life card: its installs you may view. */
export interface ApplicationEolDetailCycle extends ApplicationEolCycle {
  install_count: number
}

/** GET /api/applications/<id>/eol/ - the End of life card. */
export interface ApplicationEolDetail extends ApplicationEol {
  /** The cycles the installs run, the ones with installs first. */
  cycles: ApplicationEolDetailCycle[]
  /** The product's other catalog cycles, no installs on them. */
  other_cycles: ApplicationEolDetailCycle[]
  /** Installs no cycle took. */
  unmapped_installs: number
  /** Null without a product. */
  in_catalog: boolean | null
  source_label: string | null
  product_label: string | null
  /** The product's page on the source's site, or a custom product's link. */
  product_url: string | null
  /** The product is one of the tenant's own; null without a product. */
  custom?: boolean | null
  /** A custom product's id, for its page. */
  product_id?: string | null
}

/** An ancestor or child on the application's Hierarchy card. */
export interface ApplicationTreeNode {
  id: string
  name: string
  install_count: number
  /** Children only. */
  child_count?: number
  children?: ApplicationTreeNode[]
}

export interface Application extends ApplicationMini {
  parent: { id: string; name: string } | null
  /** Detail only: root first. Empty on the list. */
  ancestors?: ApplicationTreeNode[]
  /** Detail only: three levels deep. Empty on the list. */
  children?: ApplicationTreeNode[]
  manufacturer: { id: string; name: string } | null
  eol_source: string
  eol_product: string
  eol: ApplicationEol | null
  /** SPDX licence expression the installs inherit; "" = unknown. */
  license?: string
  /** Package URL template for the SBOM ({version}, {os_version}). */
  purl_template?: string
  /** CPE 2.3 template for the SBOM ({version}, {os_version}). */
  cpe_template?: string
  /** Package names discovery links to it (#451): `deb:nginx`,
   * `rpm:httpd`, `deb:postgresql-*`; a bare name = every Linux type. */
  package_names?: string[]
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  install_count: number
  child_count: number
  /** Flows the reader may view (#163). */
  flow_count: number
  /** The application's flow requirements. */
  requirement_count?: number
  created_at: string
  updated_at: string
}

export type InstalledSoftwareSource =
  "manual" | "import" | "discovery" | "group"

/** A service a program answers on. */
export interface SoftwareService {
  id: string
  name: string
  protocol: ServiceProtocol
  ports: number[]
  protocol_ports?: Partial<Record<ServiceProtocol, number[]>>
}

export interface InstalledSoftware extends EffectiveOsDates {
  id: string
  numid: number | null
  application: { id: string; name: string; slug: string; path: string }
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  version: string
  /** The end-of-life cycle; derived from the version unless set by hand. */
  cycle: string
  cycle_manual: boolean
  /** What it answers on. */
  services: SoftwareService[]
  /** The first of them, from before there could be several. */
  service: SoftwareService | null
  release_date: string | null
  end_of_support: string | null
  /** End-of-life status of the (application, cycle); null while off. */
  eol: EolInfo | null
  source: InstalledSoftwareSource
  last_seen: string | null
  /** The version discovery's package inventory reads (#451); "" when no
   * linked package is there. Differs from `version` on a person's row. */
  observed_version?: string
  /** `banner`: read from an open port, so a distribution's fixes do not show
   * in the version. `outpost`: what the Outpost on the host says. */
  version_source?: "" | "banner" | "outpost"
  /** The application group that made the install, while it is its. */
  group: { id: string; name: string; slug: string } | null
  /** This install's own SPDX licence expression; "" = the application's. */
  license?: string
  /** The install's licence, else the application's; "" = unknown. */
  effective_license?: string
  /** This install's own package URL / CPE; "" = the application's. */
  purl?: string
  cpe?: string
  /** What the SBOM writes: the install's own, else the application's
   * template filled in; "" = none. */
  effective_purl?: string
  effective_cpe?: string
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

// ─── Application groups (#436) ─────────────────────────────────────────

export interface ApplicationGroupMini {
  id: string
  numid?: number | null
  name: string
  slug: string
}

export interface ApplicationGroupMember {
  id: string
  application: { id: string; name: string; slug: string; path: string }
  version: string
  position: number
}

export interface ApplicationGroup extends ApplicationGroupMini {
  description: string
  members: ApplicationGroupMember[]
  member_count: number
  /** Devices and VMs the reader may view. */
  host_count: number
  install_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface ApplicationGroupAssignment {
  id: string
  group: { id: string; name: string; slug: string }
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  /** The installs the group made here that are still its. */
  install_count: number
  created_at: string
}

/** What an unassign did with the installs the group made. */
export interface ApplicationGroupRelease {
  removed: number
  kept: number
  moved: number
}

// ─── Device profiles ───────────────────────────────────────────────────

export type DeviceProfileState = "ok" | "missing" | "edited" | "pending"

/** A profile as a device or VM lists it. */
export interface HostDeviceProfile {
  id: string
  assignment_id: string
  name: string
  slug: string
  color: string
  state: DeviceProfileState
}

export interface DeviceProfileMini {
  id: string
  numid?: number | null
  name: string
  slug: string
  color: string
  /** Names from the root, " / " between them. */
  path: string
  /** Local to this site under enhanced site separation; null = global. */
  owning_site?: { id: string; name: string } | null
}

export type DeviceProfileSectionKind =
  "application_group" | "tag" | "custom_field" | "platform"

export interface DeviceProfileEffectiveItem {
  label: string
  /** The profile in the chain the item comes from. */
  from: string
  inherited: boolean
  /** Custom fields: the value. */
  value?: unknown
}

export interface DeviceProfile extends DeviceProfileMini {
  description: string
  parent: { id: string; name: string; slug: string; color: string } | null
  applies_to_devices: boolean
  applies_to_vms: boolean
  platform: { id: string; name: string; slug: string } | null
  runbook_url: string
  notes: string
  application_groups: { id: string; name: string; slug: string }[]
  add_tags: Tag[]
  cf_values: Record<string, unknown>
  tags: Tag[]
  custom_fields: Record<string, unknown>
  /** Devices and VMs the reader may view. */
  assignment_count: number
  child_count: number
  permissions?: ObjectPerms
  /** Detail only: the sections with the parents applied. */
  effective: Record<
    DeviceProfileSectionKind,
    DeviceProfileEffectiveItem[]
  > | null
  created_at: string
  updated_at: string
}

export interface DeviceProfileAssignment {
  id: string
  profile: { id: string; name: string; slug: string; color: string }
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  position: number
  state: DeviceProfileState
  missing_count: number
  edited_count: number
  reconciled_at: string | null
  created_by: string | null
  created_at: string
}

/** What an unassign did with the rows the profile wrote. */
export interface DeviceProfileRelease {
  removed: number
  kept: number
  moved: number
}

export interface DeviceProfilePreviewItem {
  key: string
  label: string
  from: string
  value?: unknown
  reason?: string
}

export interface DeviceProfilePreview {
  profile: { id: string; name: string; slug: string }
  object: { id: string; name: string }
  already_assigned: boolean
  /** Why the profile cannot go on this object at all, or "". */
  refused: string
  sections: {
    kind: DeviceProfileSectionKind
    label: string
    create: DeviceProfilePreviewItem[]
    change: DeviceProfilePreviewItem[]
    present: DeviceProfilePreviewItem[]
    skip: DeviceProfilePreviewItem[]
  }[]
  missing_permissions: { type: string; action: string; label: string }[]
}

export type DeviceProfileBulkOutcome =
  "assigned" | "unassigned" | "unchanged" | "denied" | "refused" | "failed"

/** One object of an inline bulk run; `detail` says why it was skipped. */
export interface DeviceProfileBulkItem {
  id: string
  /** Blank when the caller may not view the object. */
  name: string
  outcome: DeviceProfileBulkOutcome
  detail?: string
}

export type DeviceProfileBulkResult =
  | {
      results: DeviceProfileBulkItem[]
      counts: Partial<Record<DeviceProfileBulkOutcome, number>>
    }
  | { job_id: string; count: number }

/** `POST /api/devices/bulk-create/`: the devices one name range made. */
export interface DeviceBulkCreateResult {
  count: number
  results: { id: string; name: string }[]
}

// ─── Application flows (#163) ──────────────────────────────────────────

export type FlowProtocol = "tcp" | "udp" | "tcp-udp" | "icmp" | "any"
export type FlowDirection = "one-way" | "both"
export type FlowEndKind = "ip" | "range" | "prefix" | "any"
export type FlowSide = "source" | "destination"

/** One end of a flow, ready to show: the address, range or prefix (or
 * "Any"), with the device or VM an address is assigned to. An end the
 * caller may not view (another site's, #453) keeps its kind and comes back
 * `hidden`, with no id, device or VM. */
export interface FlowEnd {
  kind: FlowEndKind
  id: string | null
  label: string
  device: { id: string; name: string } | null
  vm: { id: string; name: string } | null
  hidden?: boolean
}

export interface FlowIpRef {
  id: string
  ip_address: string
  dns_name: string
}

export interface FlowRangeRef {
  id: string
  start_address: string
  end_address: string
  label: string
}

export interface ApplicationFlow {
  id: string
  numid: number | null
  application: { id: string; name: string; slug: string; path: string }
  name: string
  description: string
  source: FlowEnd
  destination: FlowEnd
  source_ip: FlowIpRef | null
  source_range: FlowRangeRef | null
  source_prefix: { id: string; cidr: string } | null
  source_any: boolean
  destination_ip: FlowIpRef | null
  destination_range: FlowRangeRef | null
  destination_prefix: { id: string; cidr: string } | null
  destination_any: boolean
  protocol: FlowProtocol
  protocol_display: string
  /** "443", "80, 443", "8000-8100"; blank = every port. */
  ports: string
  direction: FlowDirection
  direction_display: string
  status: StatusMini | null
  service: { id: string; name: string } | null
  /** The requirement that made the row; null on a hand-made flow. */
  requirement: { id: string; name: string } | null
  generated: boolean
  /** Fields edited on a generated row; its requirement leaves them. */
  overridden_fields: FlowOverride[]
  /** The installs behind a generated row's host ends (null when hidden). */
  source_install: FlowInstallRef | null
  destination_install: FlowInstallRef | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export type FlowOverride =
  "protocol" | "ports" | "direction" | "status" | "service"

export interface FlowInstallRef {
  id: string
  application: string
  version: string
  host: { kind: "device" | "vm"; id: string; name: string }
}

// ─── Application flow requirements ─────────────────────────────────────

export type RequirementEndKind =
  "self" | "app" | "ip" | "range" | "prefix" | "any"
export type RequirementAddress = "primary" | "service" | "role" | "all"
export type RequirementFamily = "any" | "ipv4" | "ipv6"
export type RequirementPairing = "all" | "same_site"
export type RequirementState =
  "pending" | "resolved" | "partial" | "unresolved" | "idle"

/** One end of a requirement, ready to show. A fixed end the caller may not
 * view comes back `hidden` (#453). */
export interface RequirementEnd {
  kind: RequirementEndKind
  id: string | null
  label: string
  application: { id: string; name: string } | null
  address: RequirementAddress | null
  address_role: { id: string; name: string; color: string } | null
  hidden: boolean
}

/** An excluded pair. Restore goes by `id`; `binding_key` is null when it
 * names an address or host you may not view (#453). */
export interface FlowRequirementExclusion {
  id: string
  label: string
  binding_key: string | null
  created_at: string
}

/** A requirement on one host (`?device=` / `?vm=`): its flows there and
 * why it is missing some. */
export interface FlowRequirementHost {
  flows: number
  reason: string
  state: RequirementState
}

export interface FlowRequirement {
  id: string
  application: { id: string; name: string; slug: string }
  name: string
  description: string
  source: RequirementEnd
  destination: RequirementEnd
  source_kind: RequirementEndKind
  destination_kind: RequirementEndKind
  source_address: RequirementAddress | ""
  destination_address: RequirementAddress | ""
  family: RequirementFamily
  pairing: RequirementPairing
  protocol: FlowProtocol
  protocol_display: string
  ports: string
  direction: FlowDirection
  direction_display: string
  status: StatusMini | null
  state: RequirementState
  state_detail: string
  generated_count: number
  gap_count: number
  resolved_at: string | null
  exclusions: FlowRequirementExclusion[]
  host: FlowRequirementHost | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface FlowRequirementGap {
  side: FlowSide
  host: { kind: "device" | "vm"; id: string; name: string }
  reason: string
}

export interface FlowRequirementGaps {
  state: RequirementState
  detail: string
  gaps: FlowRequirementGap[]
  /** Hosts without an address the caller may not view - counted only. */
  hidden: number
}

export interface FlowRequirementPreview {
  pairs: number
  hosts: number
  state: RequirementState
  detail: string
  warn: boolean
  refused: boolean
  warn_at: number
  max: number
  gaps: FlowRequirementGap[]
  hidden: number
}

export interface EolSettings {
  enabled: boolean
  warning_days: number
  /** The fields below come back for deployment admins only. */
  can_manage?: boolean
  sources?: string[]
  source_urls?: Record<string, string>
  available_sources?: {
    key: string
    label: string
    default_url: string
    homepage: string
  }[]
  last_refresh_at?: string | null
  last_refresh_status?: "" | "queued" | "running" | "ok" | "failed"
  last_refresh_error?: string
  last_refresh_via?: "" | "online" | "import"
  products?: number
  mappings?: number
}
export interface EolProductRow {
  source: string
  name: string
  label: string
  category: string
  /** One of the tenant's own products (`source` "custom"). */
  custom?: boolean
}
export interface EolRelease {
  name: string
  label: string
  release_date: string | null
  support_until: string | null
  eol_date: string | null
  /** End of extended support, where the product sells it. */
  extended_until?: string | null
  eol: boolean | null
  lts: boolean
  latest: string
  /** A custom product's cycles carry their status; a write ignores it. */
  status?: EolStatus
}

/** A tenant's own end-of-life product (`/api/eol/custom-products/`). */
export interface EolCustomProduct {
  id: string
  source: "custom"
  /** The key applications and mappings name it by; fixed once made. */
  name: string
  label: string
  link: string
  notes: string
  releases: EolRelease[]
  cycle_count: number
  application_count: number
  platform_count: number
  created_at: string
  updated_at: string
}
export interface EolSuggestion {
  source: string
  name: string
  label: string
  score: number
  cycle: string
  /** Certain enough to use without looking (for a platform with its cycle).
   * At most one is. */
  clear: boolean
}

export interface PlatformWritePayload {
  owning_site_id?: string | null
  name: string
  slug?: string
  group_id?: string | null
  manufacturer_id?: string | null
  config_template_id?: string | null
  /** The version operators want running (#395). */
  target_version?: string
  version_pattern?: string
  license?: string
  purl_template?: string
  cpe_template?: string
  description?: string
  release_date?: string | null
  end_of_sale?: string | null
  end_of_security_updates?: string | null
  end_of_support?: string | null
  lifecycle_url?: string
  tag_ids?: number[]
}

export interface PlatformOption {
  id: string
  name: string
  slug: string
  /** Local to this site under enhanced site separation; null = global. */
  owning_site?: { id: string; name: string } | null
}

// ─── DCIM: rack roles / racks ───────────────────────────────────────────────

export interface RackRole {
  id: string
  numid: number | null
  name: string
  slug: string
  color: string
  description: string
  rack_count: number
  created_at: string
  updated_at: string
}

export interface RackRoleWritePayload {
  name: string
  slug?: string
  color?: string
  description?: string
}

export interface RackRoleOption {
  id: string
  name: string
  /** The picker serialises it and the form renders it as a ColorBadge. */
  color?: string | null
}

export type RackStatus =
  "active" | "planned" | "reserved" | "available" | "deprecated"

export type RackWidth = 10 | 19 | 21 | 23

export type RackMount = "side_left" | "side_right"

/** Factory-fitted 0U gear on a rack model - typically vertical PDU strips. */
export interface RackTypeAccessory {
  id: string
  device_type: {
    id: string
    name: string
    manufacturer: string | null
    u_height: number
  }
  label: string
  mount: RackMount
  /** Channel it bolts into; "" = unspecified, shown on both elevations. */
  face: "" | "front" | "rear"
  mount_offset_mm: number | null
  mount_span_u: number | null
  order: number
  created_at: string
  updated_at: string
}

export type RackPathwayKind = "vertical" | "horizontal" | "entry" | "channel"
export type RackPathwaySubkind =
  | "finger"
  | "d-ring"
  | "channel"
  | "lacing"
  | "brush"
  | "open"
  | "gland"
  | "sealed"
export type RackPathwayWayOut = "auto" | "left" | "right" | "rear"
export type RackPathwayLid = "auto" | "on" | "off"
export type RackPathwaySource = "kit" | "default" | "type" | "manual"

/** The fields a pathway row sets (`/api/rack-pathways/`); on an overlay
 * (`key` set) a blank or null one inherits. */
export interface RackPathwayFields {
  kind: RackPathwayKind | ""
  subkind: RackPathwaySubkind | ""
  side: "left" | "right" | ""
  face: "front" | "rear" | "full" | ""
  surface: "top" | "bottom" | "side" | ""
  u_from: number | null
  u_to: number | null
  offset_mm: number | null
  depth_mm: number | null
  x_mm: number | null
  y_mm: number | null
  inner_w_mm: number | null
  inner_d_mm: number | null
  fill_limit_pct: number | null
  /** Where the cables of a horizontal manager leave it; blank is auto. */
  way_out: RackPathwayWayOut | ""
  /** A manager's lid; blank is auto: off while the 3D views show cables. */
  lid: RackPathwayLid | ""
  name: string
  description: string
}

/** A rack's or rack type's row: an overlay of an inherited pathway or one
 * of its own. */
export interface RackPathwayRow extends RackPathwayFields {
  id: string
  rack_id: string | null
  rack_type_id: string | null
  key: string
  accessory_type_id: string | null
  device_id: string | null
  hidden: boolean | null
  created_at: string
  updated_at: string
}

/** One merged pathway (`/api/rack-pathways/resolved/`). */
export interface ResolvedPathway extends RackPathwayFields {
  key: string
  /** This level's row, when there is one. */
  id: string | null
  source: RackPathwaySource
  kind: RackPathwayKind
  label: string
  hidden: boolean
  /** A kit's optional pathway, hidden until shown. */
  addon: boolean
  /** A horizontal manager whose brush lets cables through to the rear. */
  through?: boolean
  /** A manager whose model has a lid. */
  has_lid?: boolean
  /** A row for a pathway its rack no longer inherits. */
  orphan: boolean
  /** The fields this level's or the type's rows changed. */
  overridden: string[]
  fill_limit_pct: number
  accessory_type: { id: string; name: string } | null
  device: { id: string; name: string } | null
  /** A horizontal manager's part, its faces' pictures (from its pack). */
  images?: { front: string | null; rear: string | null }
  /** A 0U channel: the side-mounted devices in it. */
  devices?: { id: string; name: string }[]
  /** A rack's: the cables with a recorded way through it. */
  cables?: number
  /** And how full they make it, in percent of its fill limit; null for a
   * 0U channel. */
  full_pct?: number | null
}

export interface ResolvedPathways {
  frame: RackFrame
  kit: { id: string; name: string } | null
  units: [number, number]
  fill_limit_pct: number
  items: ResolvedPathway[]
}

export interface RackTypeAccessoryWritePayload {
  rack_type_id: string
  device_type_id: string
  label: string
  mount: RackMount
  mount_offset_mm?: number | null
  mount_span_u?: number | null
  order?: number
}

/** Picker shape (?picker=1) - carries the dims so the rack form can
 * pre-fill client-side; the rack stays the source of truth. */
export interface RackTypeOption extends RackLookFields {
  id: string
  name: string
  manufacturer: { id: string; name: string } | null
  width: RackWidth
  u_height: number
  starting_unit: number
  desc_units: boolean
  outer_width_mm: number | null
  outer_depth_mm: number | null
  max_weight: string | null
  max_weight_unit: string
  /** The power budget (W) a rack of this model starts with; null = none. */
  max_power_w: number | null
  /** What the model's cooling takes (#434); "" = not recorded. */
  cooling_capability: string
  /** Heat (W) the model's cooling removes; null = not recorded. */
  cooling_capacity_w: number | null
  /** How far its posts can be moved (mm). */
  rail_limits: RailLimits
}

export interface RackType extends RackTypeOption {
  numid: number | null
  description: string
  accessories: RackTypeAccessory[]
  rack_count: number
  tags: Tag[]
  created_at: string
  updated_at: string
}

export interface RackTypeWritePayload extends LookPayload {
  rail_limits?: RailLimits
  name: string
  manufacturer_id?: string | null
  width?: RackWidth
  u_height?: number
  starting_unit?: number
  desc_units?: boolean
  outer_width_mm?: number | null
  outer_depth_mm?: number | null
  max_weight?: string | null
  max_weight_unit?: string
  max_power_w?: number | null
  cooling_capability?: string
  cooling_capacity_w?: number | null
  description?: string
  tag_ids?: number[]
}

/** Where a rack's power supply figure comes from: its primary feeds, or -
 * with none - the rated draw of its PDUs' inlets (both strips of an A/B
 * pair). Null: no supply figure (`available_w` 0). */
export type RackPowerSupply = "feed" | "pdu_rating" | "budget" | null

/** A rack's power roll-up (api.capacity.rack_power). */
export interface RackPower {
  available_w: number
  /** Demand: allocated draw where recorded, beside the nameplate sum. */
  allocated_w: number
  maximum_w: number
  /** Always sent; optional so older fixtures still type. */
  supply?: RackPowerSupply
  /** With `supply: "budget"`: what the feeds or PDUs would give (0 when
   * neither is known). `available_w` is then the budget. */
  supplied_w?: number
}

/** A rack's heat load against its cooling (api.capacity.rack_cooling,
 * #434). Heat is each device's type heat output where set, else its power
 * draw - allocated, beside the nameplate sum - PDUs aside, as for power. */
export interface RackCooling {
  /** The rack's cooling capacity (W); 0 without one. */
  available_w: number
  heat_allocated_w: number
  heat_maximum_w: number
  /** `budget`: the rack's own capacity; null: none recorded. */
  supply: "budget" | null
  /** Devices whose cooling method the rack's capability does not take. */
  mismatched: number
}

export interface Rack extends Partial<RackLookOverrides> {
  id: string
  numid: number | null
  name: string
  facility_id: string
  /** The Look it is drawn with: its own, else its type's (api.rack_look). */
  look?: ResolvedRackLook
  site: SiteRegionMini
  role: {
    id: string
    name: string
    slug: string
    color: string
    icon: string
  } | null
  rack_type: RackTypeOption | null
  status: StatusMini | null
  location: { id: string; name: string } | null
  room?: RoomRef | null
  width: RackWidth
  max_weight: string | null
  max_weight_unit: string
  /** Power budget in watts; null = measure against the feeds. */
  max_power_w?: number | null
  /** What the rack's cooling takes (#434); "" = not recorded, no check. */
  cooling_capability?: string
  /** Heat (W) the rack's cooling removes; null = not recorded. */
  cooling_capacity_w?: number | null
  /** Sum of racked devices' type weights, normalised to kg. */
  total_weight_kg: number
  max_weight_kg: number | null
  /** Supply from primary feeds (else the PDUs' rating) vs the racked
   * devices' power-port draws. */
  power: RackPower
  /** Heat load vs the rack's cooling capacity (#434). */
  cooling?: RackCooling
  /** Capacity less the allocated heat (W); null without a capacity. */
  cooling_free_w?: number | null
  /** `?include=ports` only, else null (#247): the counted interfaces of
   * devices that are not patch panels. */
  ports?: PortCountRow | null
  /** `?include=ports` only, else null: front ports, and every counted port
   * of a patch-panel device. `ports` + `panel_ports` = the rack's counted
   * ports (`RackPortState.rack.ports`). */
  panel_ports?: PortCountRow | null
  u_height: number
  starting_unit: number
  desc_units: boolean
  /** Cabinet outer width (mm); null = derived from rail width + frame. */
  outer_width_mm: number | null
  /** Cabinet outer depth (mm); null = render default 1000. */
  outer_depth_mm: number | null
  description: string
  device_count: number
  document_count: number
  used_units: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface RackWritePayload extends LookPayload {
  location_id?: string | null
  room_id?: string | null
  max_weight?: string | null
  max_weight_unit?: string
  max_power_w?: number | null
  cooling_capability?: string
  cooling_capacity_w?: number | null
  site_id: string
  role_id?: string | null
  rack_type_id?: string | null
  /** Create-only: stamp the type's accessories as side-mounted devices. */
  create_accessories?: boolean
  name: string
  facility_id?: string
  status_id?: string | null
  width?: RackWidth
  u_height?: number
  starting_unit?: number
  desc_units?: boolean
  outer_width_mm?: number | null
  outer_depth_mm?: number | null
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

/** POST /api/racks/{id}/sync-from-type/ - dry-run unless `apply`. */
export interface RackSyncResponse {
  applied: boolean
  diff: {
    /** Dimensions that drifted from the model. */
    dims?: Record<string, { rack: unknown; type: unknown }>
    accessories?: {
      /** Labels on the type with no strip on this rack. */
      add: string[]
      /** Strips that exist but no longer match their accessory. */
      update: {
        name: string
        label: string
        changes: Record<string, { device: unknown; type: unknown }>
      }[]
      /** Stamped-looking strips the type no longer defines - never deleted. */
      extra: string[]
    }
  }
  result?: { dims: string[]; accessories: string[]; updated: string[] }
}

/** POST /api/racks/{id}/move/ - `?dry_run=1` reports and writes nothing. */
export interface RackMoveResult {
  rack: { id: string; name: string }
  from_site: { id: string; name: string }
  to_site: { id: string; name: string }
  to_location: { id: string; name: string } | null
  devices: {
    id: string
    name: string
    position: number | null
    face: string
    mount: string
    /** False for a child device that goes along in a parent's bay. */
    racked: boolean
  }[]
  cleared: { floor_plan_tiles: number }
  blockers: { code: string; message: string }[]
  can_move: boolean
  moved: boolean
}

/** Picker shape (?picker=1) - RackMiniSerializer, includes unit geometry. */
export interface RackOption {
  id: string
  name: string
  u_height: number
  starting_unit: number
  desc_units: boolean
}

// ─── DCIM: cabinets (DIN-rail enclosures, #277) ─────────────────────────────

export interface CabinetRole {
  id: string
  numid: number | null
  name: string
  slug: string
  color: string
  description: string
  cabinet_count: number
  created_at: string
  updated_at: string
}

export interface CabinetRoleWritePayload {
  name: string
  slug?: string
  color?: string
  description?: string
}

/** Picker shape (?picker=1) - the role's colour renders as its ColorBadge. */
export interface CabinetRoleOption {
  id: string
  numid: number | null
  name: string
  slug: string
  color: string
}

/** A cabinet's sizes in whole millimetres: the mounting plate the rails sit
 * on (inner, required) and the box around it (outer, optional). */
export interface CabinetSizes {
  inner_width_mm: number
  inner_height_mm: number
  outer_width_mm: number | null
  outer_height_mm: number | null
  outer_depth_mm: number | null
}

/** Picker shape (?picker=1) - carries the sizes so the cabinet form can
 * pre-fill client-side; the cabinet stays the source of truth. */
export interface CabinetTypeOption extends CabinetSizes {
  id: string
  numid: number | null
  name: string
  manufacturer: { id: string; name: string } | null
}

/** A DIN rail profile. It sets the band the rail takes on the plate: 35, 15
 * or 32 mm (`lib/din-geometry.ts`). */
export type DinProfile = "ts35" | "ts15" | "g32" | "s7-1500" | "s7-300"

/** A DIN rail on a cabinet's mounting plate (`rails`), or one a cabinet type
 * gives each new cabinet (`rail_templates`). Placed by its left end and its
 * centreline, from the plate's top-left corner; millimetres, one decimal. */
export interface DinRail {
  id: string
  label: string
  profile: DinProfile
  x_mm: number
  y_mm: number
  length_mm: number
}

/** A rail in a write, which sends the whole set: an item with the id of one
 * of the parent's rails updates it, one without is a new rail, and rails
 * left out are removed. */
export type DinRailWrite = Omit<DinRail, "id"> & { id?: string }

/** A wiring duct on a cabinet's plate (`ducts`), or one a cabinet type gives
 * each new cabinet (`duct_templates`). Placed by its top-left corner, from
 * the plate's; its length runs along `orientation`, its width across it. */
export interface CabinetDuct {
  id: string
  label: string
  orientation: "horizontal" | "vertical"
  x_mm: number
  y_mm: number
  length_mm: number
  width_mm: number
  /** How far it stands out from the plate. */
  depth_mm: number
  /** Slots in the side walls; off for solid walls. */
  slotted: boolean
  lid: boolean
}

export type CabinetHoleSide = "top" | "bottom" | "left" | "right" | "rear"

/** A cable hole in a side of a cabinet (`holes`), or one its type gives each
 * new cabinet (`hole_templates`). Placed by its middle on the outside of the
 * box: along the side from the left (from the top on the left and right), and
 * across it from the back (from the top at the rear). */
export interface CabinetHole {
  id: string
  label: string
  side: CabinetHoleSide
  shape: "round" | "rectangular"
  along_mm: number
  across_mm: number
  /** Along the side; a round hole's diameter. */
  width_mm: number
  /** Across the side; null on a round hole. */
  height_mm: number | null
}

/** An end of a cable in a cabinet: `inside` on a device in it. One on a
 * device the reader may not view is only `hidden`. */
export interface CabinetCableEnd {
  end: "A" | "B"
  inside: boolean
  device: string | null
  device_name: string
  port: string
  hidden?: true
}

/** `GET /api/cabinets/{id}/cables/` - the cables at a cabinet's devices. */
export interface CabinetCablesPayload {
  cables: {
    id: string
    label: string
    type: string
    color: string
    outer_diameter_mm: number | null
    min_bend_mm: number | null
    ends: CabinetCableEnd[]
  }[]
  hidden_count: number
  /** Where the ports are on the 3D models, by device. */
  model_ports: Record<string, ModelPortsDoc>
}

/** A row in a write: one with an id of the parent's changes it, one without
 * is new. */
type PartWrite<T extends { id: string }> = Omit<T, "id"> & { id?: string }
export type CabinetDuctWrite = PartWrite<CabinetDuct>
export type CabinetHoleWrite = PartWrite<CabinetHole>

/** The field a parent keeps its rails in. */
export type DinRailKey = "rails" | "rail_templates"

/** What is fixed in a cabinet, under the names a cabinet and a cabinet type
 * keep it: each one sent replaces that whole set. */
export interface PlateWrite {
  rails?: DinRailWrite[]
  ducts?: CabinetDuctWrite[]
  holes?: CabinetHoleWrite[]
  rail_templates?: DinRailWrite[]
  duct_templates?: CabinetDuctWrite[]
  hole_templates?: CabinetHoleWrite[]
}

/** Write the rails, wiring ducts and cable holes of a cabinet or a cabinet
 * type. Errors come back per row, by its position in the set:
 * `{rails: {"1": {y_mm: ["Overlaps rail C."]}}}`. */
export function savePlate<T>(endpoint: string, body: PlateWrite): Promise<T> {
  return api<T>(endpoint, { method: "PATCH", body: JSON.stringify(body) })
}

export interface CabinetType extends CabinetTypeOption {
  rail_templates: DinRail[]
  duct_templates: CabinetDuct[]
  hole_templates: CabinetHole[]
  description: string
  cabinet_count: number
  tags: Tag[]
  created_at: string
  updated_at: string
}

export interface CabinetTypeWritePayload {
  name: string
  manufacturer_id?: string | null
  inner_width_mm?: number
  inner_height_mm?: number
  outer_width_mm?: number | null
  outer_height_mm?: number | null
  outer_depth_mm?: number | null
  rail_templates?: DinRailWrite[]
  duct_templates?: CabinetDuctWrite[]
  hole_templates?: CabinetHoleWrite[]
  description?: string
  tag_ids?: number[]
}

/** Picker shape (?picker=1) - CabinetMiniSerializer. */
export interface CabinetOption extends CabinetSizes {
  id: string
  numid: number | null
  name: string
  site: { id: string; name: string }
}

export interface Cabinet extends CabinetSizes {
  id: string
  numid: number | null
  name: string
  facility_id: string
  site: SiteRegionMini
  location: { id: string; name: string } | null
  room?: RoomRef | null
  role: CabinetRoleOption | null
  cabinet_type: CabinetTypeOption | null
  status: StatusMini | null
  /** Sorted by centreline, then left end, then label. */
  rails: DinRail[]
  ducts: CabinetDuct[]
  holes: CabinetHole[]
  description: string
  document_count: number
  /** Devices in the cabinet, on its rails or off them. */
  device_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

/** What a rail, duct or hole would change, field by field. */
export type CabinetSyncChanges = Record<
  string,
  {
    cabinet: number | string | boolean | null
    type: number | string | boolean | null
  }
>

/** How one set differs from the type's, by label: `add` are the type's the
 * cabinet lacks, `update` those with the same label that differ, `blocked`
 * what the devices in the cabinet would not survive (a sync skips them, with
 * the reason), and `extra` the cabinet's own, which a sync leaves alone. */
export interface CabinetSyncPart {
  add: string[]
  update: { label: string; changes: CabinetSyncChanges }[]
  blocked: { label: string; changes: CabinetSyncChanges; reason: string }[]
  extra: string[]
}

/** How a cabinet differs from its type. Empty when it matches. */
export interface CabinetSyncDiff {
  sizes?: Partial<
    Record<keyof CabinetSizes, { cabinet: number | null; type: number | null }>
  >
  rails?: CabinetSyncPart
  ducts?: CabinetSyncPart
  holes?: CabinetSyncPart
}

export interface CabinetSyncResponse {
  applied: boolean
  /** After an apply: what still differs (extras, and any part left out). */
  diff: CabinetSyncDiff
}

/** Compare a cabinet with its type, or with `apply` copy the type's sizes and
 * add or move the rails, ducts and holes its templates name. The four parts
 * (all on by default) narrow what applies. A result that would not fit the plate is
 * refused as a whole with a 400 `detail`. */
export function syncCabinetFromType(
  id: string,
  body: {
    apply?: boolean
    sizes?: boolean
    rails?: boolean
    ducts?: boolean
    holes?: boolean
  } = {}
): Promise<CabinetSyncResponse> {
  return api<CabinetSyncResponse>(`/api/cabinets/${id}/sync-from-type/`, {
    method: "POST",
    body: JSON.stringify(body),
  })
}

export interface CabinetWritePayload {
  name: string
  facility_id?: string
  site_id: string
  location_id?: string | null
  room_id?: string | null
  role_id?: string | null
  cabinet_type_id?: string | null
  status_id?: string | null
  /** Left out on a create with a type, the server copies the type's plate. */
  inner_width_mm?: number
  inner_height_mm?: number
  outer_width_mm?: number | null
  outer_height_mm?: number | null
  outer_depth_mm?: number | null
  /** Left out on a create with a type, the cabinet takes the type's rails. */
  rails?: DinRailWrite[]
  /** And its wiring ducts and cable holes. */
  ducts?: CabinetDuctWrite[]
  holes?: CabinetHoleWrite[]
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

/** Picker shape (?picker=1) - CabinetMiniSerializer. */
export interface CabinetOption extends CabinetSizes {
  id: string
  numid: number | null
  name: string
  site: { id: string; name: string }
}

// ─── DCIM: interfaces / cables ──────────────────────────────────────────────

export type TerminationKind =
  | "interface"
  | "front_port"
  | "rear_port"
  | "console_port"
  | "console_server_port"
  | "power_port"
  | "power_outlet"
  | "power_feed"
  | "aux_port"
  | "circuit_termination"

/** A cable's endpoint: a port and which device it's on. For a circuit end the
 * "device" is the circuit and the "name" is its side (#118). */
export interface Termination {
  kind: TerminationKind
  id: string
  name: string
  device: { id: string; name: string }
}

/** Lightweight cable a port is on (or null). */
/** A radiating element on a device (#111) - L1 inventory, never cabled
 * itself (the coax terminates on an RF aux port). */
export interface Antenna {
  id: string
  device: { id: string; name: string }
  name: string
  antenna_type: string
  /** Peak gain in dBi; numeric so a coverage calculator can consume it. */
  gain_dbi: string | null
  /** Band slugs; multi-band is several entries. */
  bands: string[]
  polarization: string
  connector: string
  direct_mount: boolean
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

/** What a faceplate prints inside a port marker; "" prints nothing. */
export type PortLabelSource =
  "" | "interface" | "cable" | "peer_device" | "peer_port"
/** A device's say over the deployment's port-label setting. */
export type DevicePortLabels = "" | "on" | "off"

export interface CableMini {
  id: string
  label: string
  type: string
  color: string
  status: StatusMini | null
}

/**
 * A photo-port marker resolved to the device's real component
 * (GET /api/devices/{id}/face-ports/) - lets the 3D room view turn a clicked
 * marker into a cable termination. `id`/`kind` are null when the marker's
 * template name doesn't match any component on the device.
 */
export interface FacePort {
  /** The raw template name saved on the marker ("Ethernet{position}/1"). */
  marker: string
  /** The rendered component name ("Ethernet1/1"). */
  name: string
  kind: TerminationKind | null
  id: string | null
  connected: boolean
  /** Real-world name when it differs from the template name ("X1-P1"). */
  label?: string
  /** What the marker may print instead of the label: the cable's label or
   * the far end of the cable. `label_hidden` = the port opted out. */
  cable_label?: string
  peer?: { device: string; port: string; port_label: string } | null
  label_hidden?: boolean
  /** This port's own label colour, "" = the deployment's. */
  label_color?: string
  /** free | connected | reserved | marked (mark_connected, no cable). */
  cable_state?: string
  /** The hold on a port without a cable: its note and who has it. */
  reservation?: PortReservationMini | null
  cable_id: string | null
  /** Interface admin state - feeds the shared portState colouring. */
  enabled: boolean
  /** Interface speed string ("25G"); "" for non-interface kinds. */
  speed: string
  /** Media type slug ("qsfp28"/"100gbase-x-qsfp28") - speed-tier fallback. */
  type: string
  /** Hardware markers (inventory items): lifecycle status; null for ports. */
  status: StatusMini | null
  /** Module-bay markers: the module seated in the bay, or null when the bay is
   * empty (an empty bay still resolves - `id` is set, this is not). */
  module: InstalledModuleMini | null
  /** One line naming what SNMP saw differently, or null when they agree. The
   * fields above stay the source of truth - this is drawn beside them. */
  drift: string | null
  /** A port mapped onto the 3D model (`FacePorts.model`): its 0..1 spot and
   * outward normal in the model's upright box. */
  p?: [number, number, number]
  n?: [number, number, number]
  /** The opening's exact size where the model's `port:` anchor names it
   * (export spec size extras): width and height as shares of the upright
   * box's longest edge, `u` its width axis, `r` its corner radius. */
  s?: [number, number]
  u?: [number, number, number]
  r?: number
  /** The opening's corners when it is no rectangle: x, y, x, y, … in shares
   * of its width and height. */
  o?: number[]
  /** The part of the model it sits in, when that part can move. */
  part?: string
  /** A mapped interface's untagged VLAN. */
  vlan?: { vlan_id: number; name: string } | null
}

/** The module occupying a bay, as carried by a bay's resolution - enough to
 * name it without a second request. */
export interface InstalledModuleMini {
  id: string
  module_type: { id: string; name: string }
  /** Its lifecycle and health; drives its status LEDs. */
  status: StatusMini | null
  serial_number: string
  installed_on?: string | null
  replace_by?: string | null
}

export interface FacePorts {
  front: FacePort[]
  rear: FacePort[]
  /** The ports mapped onto its 3D model. Optional for older payloads. */
  model?: FacePort[]
}

/** Counted ports under the shared rule - the Port utilization card's
 * headline row. Used = connected + reserved. */
export interface PortCountRow {
  total: number
  connected: number
  reserved: number
  free: number
  /** Undocumented subset of connected (mark_connected, no cable row). */
  marked: number
}

/** One physical interface in a rack's port state: what the drawn faceplate
 * colours and hovers a port by, its cable reduced to state, id, label and
 * type. `rackPortInterfaces` (lib/rack-port-state) makes `Interface`s of
 * them. */
export interface RackPortInterface {
  id: string
  name: string
  label: string
  type: string
  type_display: string
  speed: string
  enabled: boolean
  mode: string
  mark_connected: boolean
  cable_state: "free" | "connected" | "reserved" | "marked"
  reservation?: PortReservationMini | null
  cable_id: string | null
  cable_label: string
  cable_type: string
  /** The far end; null when uncabled or its device is not viewable. */
  peer: { device: string; port: string; port_label: string } | null
  hide_label: boolean
  label_color: string
  vlan: VLANMini | null
  tagged_vlan_count: number
  lag: { id: string; name: string } | null
  ip_addresses: { id: string; ip_address: string }[]
  description: string
  mac_address: string
  mtu: number | null
  tags: Tag[]
}

/** An installed module as the drawn faceplate composes it into its device -
 * the fields of `/api/modules/` it reads. */
export interface RackPortModule {
  id: string
  module_bay: { id: string; name: string; position: string }
  module_type_faceplate: FaceplateDoc | null
  module_interfaces: { name: string; type: string; template?: string }[]
}

/** One device in a rack's port state. */
export interface RackPortDevice {
  ports: PortCountRow
  /** Its photo-port markers resolved, as `/face-ports/` gives them (drift
   * always null). */
  face: FacePorts
  interfaces: RackPortInterface[]
  modules: RackPortModule[]
  /** By slot kind (`console-port`, `power-port`…): the components of the
   * kinds its saved faceplate layout places, and only those. */
  components: Record<string, { id: string; name: string; type: string }[]>
  /** Whether SNMP may have seen its ports - polled with interfaces, or a
   * stack member: the page asks for live port state only for these. */
  observed: boolean
}

/** `GET /api/racks/{id}/port-state/` (#248): every port in the rack. The
 * rack's figures count every device in it; `devices` lists the ones the
 * caller may view. */
export interface RackPortState {
  rack: {
    id: string
    u_height: number
    u_used: number
    u_free: number
    power: RackPower
    ports: PortCountRow
    count_virtual: boolean
  }
  devices: Record<string, RackPortDevice>
}

/** A user-defined SNMP health sensor (GET/POST /api/monitoring/snmp-sensors/). */
export interface SnmpSensor {
  id: string
  name: string
  slug: string
  description: string
  device_type: string | null
  device_type_name: string | null
  oid: string
  walk: boolean
  item_kind: InventoryItemKind
  name_template: string
  /** Raw SNMP value → status slug, e.g. {"3":"active","4":"failed"}. */
  value_map: Record<string, string>
  /** Status slug for covered parts the agent never reports (empty bays); ""
   * leaves them alone. */
  absent_status: string
  /** "drift" = observe only and list the difference (default); "auto" = write
   * the reading straight into the part's status. */
  apply_mode: "drift" | "auto"
  enabled: boolean
  created_at: string
  updated_at: string
}

/** One column of a walked OID subtree - an attribute of the table, held across
 * every component in it. `distinct` is capped server-side, so a column of
 * serial numbers reports a sample rather than hundreds of values. */
export interface OidWalkColumn {
  /** Sub-identifier after the base, e.g. "6" in 1.3.6…11.2.1.6. */
  column: string
  /** The full OID of this column - what a sensor would poll. */
  oid: string
  distinct: string[]
  values_seen: number
  /** How many rows actually carry a value here. */
  filled: number
}

export interface OidWalkRow {
  /** The row's index within the table - one physical component. */
  index: string
  values: Record<string, string>
}

/** One direct child of a browsed OID - a branch to descend into, or a column
 * when its parent turns out to be a table entry. */
export interface OidWalkChild {
  /** The sub-identifier, e.g. "51" under 1.3.6.1.4.1.2.3. */
  sub: string
  oid: string
  /** First value found beneath it, as a hint at what lives there. */
  sample: string
  /** Levels between this child and its first value; 1 means table column. */
  depth_below: number
}

/** A step of OID exploration. `is_table` decides how to read it: a table entry
 * comes back transposed into rows/columns, a branch as `children` to browse. */
export interface OidWalkResult {
  base: string
  walk: boolean
  is_table: boolean
  children: OidWalkChild[]
  columns: OidWalkColumn[]
  rows: OidWalkRow[]
  count: number
  /** Hit the server's varbind cap - the subtree is larger than shown. */
  truncated: boolean
  error: string
}

/** Choice option for the interface/cable type dropdowns (GET /api/dcim/choices/). */
export interface DcimChoice {
  value: string
  label: string
  /** Sub-category heading, e.g. "10 Gigabit Ethernet" - drives optgroups. */
  group?: string
}
export interface DcimChoices {
  interface_duplex: DcimChoice[]
  interface_modes: DcimChoice[]
  lag_protocols: DcimChoice[]
  lacp_modes: DcimChoice[]
  lacp_rates: DcimChoice[]
  lag_modes: DcimChoice[]
  lag_hash_policies: DcimChoice[]
  poe_modes: DcimChoice[]
  poe_types: DcimChoice[]
  interface_types: DcimChoice[]
  /** The interface types that take a transceiver record. */
  pluggable_interface_types: string[]
  transceiver_connectors: DcimChoice[]
  cable_types: DcimChoice[]
  front_port_types: DcimChoice[]
  console_port_types: DcimChoice[]
  power_port_types: DcimChoice[]
  power_outlet_types: DcimChoice[]
  aux_port_types: DcimChoice[]
  antenna_types: DcimChoice[]
  antenna_bands: DcimChoice[]
  antenna_polarizations: DcimChoice[]
  rf_connector_types: DcimChoice[]
  feed_legs: DcimChoice[]
  /** Chassis airflow directions - a device type's default and a device's
   * own. */
  airflow: DcimChoice[]
  /** How hardware is cooled (#434): air, liquid, hybrid, immersion. */
  cooling_method: DcimChoice[]
  /** What a rack's cooling takes (#434): air, hybrid, liquid, immersion. */
  cooling_capability: DcimChoice[]
  /** Cooling source kinds (#434): chiller, CRAC, in-row… */
  cooling_source_types: DcimChoice[]
  /** What a cooling source moves heat with (#434). */
  cooling_fluids: DcimChoice[]
  /** Cooling feed kinds (#434): primary, redundant. */
  cooling_feed_types: DcimChoice[]
  cooling_connectors: DcimChoice[]
  /** Connector value → fibre count, to pre-fill FrontPort.positions. */
  connector_fibers: Record<string, number>
  common_speeds: string[]
}

/** A direct hold on one uncabled port (auto-released when a cable lands). */
export interface PortReservationMini {
  id: string
  claimed_by: string
  note: string
  created_at: string
}

/** /api/port-reservations/ list row. */
export interface PortReservation {
  id: string
  port: {
    kind: string
    id: string
    name: string
    device: { id: string; name: string }
  }
  site: { id: string; name: string } | null
  claimed_by: string
  note: string
  created_at: string
  updated_at: string
}

/** A parent / LAG / bridge relation. `device` names the owner - on a
 * virtual chassis the aggregate may live on another member (#145). */
export interface RelatedInterface {
  id: string
  name: string
  device: { id: string; name: string }
  /** Set on a `lag` relation: the bundle's protocol, so a member can say
   * "Member of Po1 · LACP active" without another request. */
  lag_protocol?: LagProtocol
  lacp_mode?: LacpMode
}

/** `GET /api/interfaces/{id}/lag/` - an aggregate's members plus what only
 * makes sense across them. A non-aggregate answers with no members. */
export interface InterfaceLagSummary {
  count: number
  results: Interface[]
  /** Sum of the members' parseable speeds. */
  capacity_mbps: number | null
  capacity: string
  unparsed_speeds: number
  min_links: number | null
  /** Fewer members than min links. */
  degraded: boolean
  /** Far-end aggregates the members' direct cables land on. */
  peers: {
    id: string
    name: string
    device: { id: string; name: string }
    members: number
  }[]
  /** Members whose far end is uncabled, a panel, or in no bundle. */
  unpaired: string[]
  /** More than one peer - an MLAG / vPC pair, informational. */
  mixed_peers: boolean
}

export type LagProtocol = "" | "lacp" | "pagp"
export type LacpMode = "" | "active" | "passive"
export type LacpRate = "" | "slow" | "fast"

export interface Interface {
  id: string
  device: { id: string; name: string }
  name: string
  /** Real-world name ("X1-P1") when the name stays template-generic. */
  label?: string
  /** What the SNMP agent calls this port, when linked (see drift "Link to…"). */
  snmp_name: string
  /** Excluded from SNMP drift - never compared, never flagged stale. */
  snmp_ignore: boolean
  /** Uplink: Always. With `never_uplink` this is the form's Automatic /
   * Always / Never - both false is Automatic, both true is refused (#284). */
  is_uplink?: boolean
  /** Uplink: Never - beats every automatic uplink rule. */
  never_uplink?: boolean
  /** `evpn mh uplink`: fabric-facing on an EVPN multihomed leaf. */
  evpn_mh_uplink?: boolean
  /** Media type slug (e.g. 10gbase-x-sfpp), or "" if unset. */
  type: string
  type_display: string
  speed: string
  mtu: number | null
  enabled: boolean
  /** Lifecycle status (Active / Disabled / Planned / Not present /
   * Decommissioning). Null reads as Active; distinct from `enabled`,
   * the device-reported admin flag. */
  status: StatusMini | null
  mgmt_only: boolean
  mark_connected: boolean
  /** A data port the switch stacks over (docs/dcim/virtual-chassis.md). */
  stack_port?: boolean
  combo_group: string
  custom_fields: Record<string, unknown>
  duplex: string
  poe_mode: string
  poe_type: string
  wwn: string
  mac_address: string
  /** First-class MAC objects this interface bears (primary flagged). */
  mac_addresses: {
    id: string
    mac_address: string
    is_primary: boolean
    /** Resolved vendor name (OUI table or override); null when unknown. */
    vendor: string | null
  }[]
  description: string
  /** 802.1Q mode: "" | "access" | "tagged" | "tagged-all". */
  mode: string
  mode_display: string
  /** Untagged / access (native) VLAN. */
  vlan: VLANMini | null
  /** Tagged VLANs carried on a trunk (mode = tagged). */
  tagged_vlans: VLANMini[]
  /** The VRF this interface routes in (null = Global). */
  vrf: { id: string; name: string } | null
  tags: Tag[]
  cable: CableMini | null
  cable_count: number
  /** The far end of the cable - device and port names, and the far port's
   * printed label - or null. */
  link_peer: {
    device: string
    port: string
    port_label: string
    hidden?: boolean
  } | null
  /** Leave this port's marker blank on faceplate renders. */
  hide_label: boolean
  /** This port's own label colour (#rrggbb), "" = the deployment's. */
  label_color: string
  reservation: PortReservationMini | null
  ip_addresses: { id: string; ip_address: string }[]
  /** VPN tunnel ends this interface terminates (the "in a tunnel" chip). */
  tunnel_terminations: {
    id: string
    role: TunnelTerminationRole
    role_display: string
    tunnel: { id: string; name: string }
  }[]
  /** The transceiver recorded in the port, when the reader may view it. */
  transceiver?: InterfaceTransceiver | null
  /** Virtual / logical interface (sub-interface, LAG, loopback, tunnel). */
  virtual: boolean
  /** The interface this one nests under (sub-interface parent), if any. */
  parent: RelatedInterface | null
  /** Number of interfaces nested under this one. */
  child_count: number
  /** The LAG/aggregate interface this one is a member of, if any. */
  lag: RelatedInterface | null
  /** Number of member interfaces (set when this interface IS a LAG). */
  lag_member_count: number
  /** The bridge interface this one belongs to, if any. */
  bridge: RelatedInterface | null
  /** Bundle settings - meaningful when `type === "lag"`. Blank protocol =
   * static aggregate; LACP mode/rate only under LACP. */
  lag_protocol: LagProtocol
  lag_protocol_display: string
  lacp_mode: LacpMode
  lacp_rate: LacpRate
  lag_min_links: number | null
  /** Linux bond settings (aggregate only): bond-mode, hash policy, miimon.
   * `802.3ad` mode means LACP. */
  lag_mode: string
  lag_mode_display: string
  lag_hash_policy: string
  lag_hash_policy_display: string
  lag_miimon: number | null
  /** MACsec (802.1AE, keyed by MKA). The cipher, keychain and replay
   * window are blank unless enabled. The keychain carries no key. */
  macsec_enabled: boolean
  macsec_cipher: MacsecCipher
  macsec_cipher_display: string
  macsec_keychain: { id: string; name: string; algorithm: string } | null
  macsec_replay_window: number | null
  created_at: string
  updated_at: string
}

export type MacsecCipher =
  "" | "gcm-aes-128" | "gcm-aes-256" | "gcm-aes-xpn-128" | "gcm-aes-xpn-256"

export interface InterfaceWritePayload {
  status_id?: string | null
  /** Discovery link - the agent's name for this port ("" unlinks). */
  snmp_name?: string
  snmp_ignore?: boolean
  is_uplink?: boolean
  never_uplink?: boolean
  evpn_mh_uplink?: boolean
  mgmt_only?: boolean
  mark_connected?: boolean
  stack_port?: boolean
  hide_label?: boolean
  label_color?: string
  combo_group?: string
  duplex?: string
  poe_mode?: string
  poe_type?: string
  wwn?: string
  device_id?: string
  name: string
  label?: string
  type?: string
  speed?: string
  mtu?: number | null
  enabled?: boolean
  mac_address?: string
  description?: string
  mode?: string
  vlan_id?: string | null
  tagged_vlan_ids?: string[]
  vrf_id?: string | null
  tag_ids?: number[]
  virtual?: boolean
  parent_id?: string | null
  lag_id?: string | null
  bridge_id?: string | null
  lag_protocol?: LagProtocol
  lacp_mode?: LacpMode
  lacp_rate?: LacpRate
  lag_min_links?: number | null
  lag_mode?: string
  lag_hash_policy?: string
  lag_miimon?: number | null
  macsec_enabled?: boolean
  macsec_cipher?: MacsecCipher
  macsec_keychain_id?: string | null
  macsec_replay_window?: number | null
}

// ─── Patch-panel ports ──────────────────────────────────────────────────────

export interface RearPort {
  id: string
  device: { id: string; name: string }
  /** The installed module (a patch-panel insert) that made it; null for the
   * device's own. */
  module_id?: string | null
  name: string
  label?: string
  positions: number
  is_splitter?: boolean
  mark_connected?: boolean
  type: string
  description: string
  tags: Tag[]
  cable: CableMini | null
  reservation: PortReservationMini | null
  front_port_count: number
  created_at: string
  updated_at: string
}

export interface RearPortWritePayload {
  device_id: string
  name: string
  label?: string
  positions?: number
  is_splitter?: boolean
  mark_connected?: boolean
  type?: string
  description?: string
  tag_ids?: number[]
}

export interface FrontPort {
  id: string
  device: { id: string; name: string }
  /** The installed module (a patch-panel insert) that made it; null for the
   * device's own. */
  module_id?: string | null
  name: string
  label?: string
  rear_port: {
    id: string
    name: string
    device: { id: string; name: string }
    positions: number
  }
  rear_port_position: number
  mark_connected: boolean
  positions: number
  type: string
  description: string
  tags: Tag[]
  cable: CableMini | null
  reservation: PortReservationMini | null
  created_at: string
  updated_at: string
}

export interface FrontPortWritePayload {
  device_id: string
  name: string
  label?: string
  rear_port_id: string
  rear_port_position?: number
  mark_connected?: boolean
  positions?: number
  type?: string
  description?: string
  tag_ids?: number[]
}

// ─── Console + device power components ──────────────────────────────────────
export interface ConsolePort {
  id: string
  device: { id: string; name: string }
  name: string
  type: string
  type_display: string
  speed: number | null
  description: string
  tags: Tag[]
  cable: CableMini | null
  reservation: PortReservationMini | null
  created_at: string
  updated_at: string
}

export interface ConsolePortWritePayload {
  device_id: string
  name: string
  type?: string
  speed?: number | null
  description?: string
  tag_ids?: number[]
}

export type ConsoleServerPort = ConsolePort
export type ConsoleServerPortWritePayload = ConsolePortWritePayload

export interface PowerPort {
  id: string
  device: { id: string; name: string }
  name: string
  type: string
  type_display: string
  maximum_draw: number | null
  allocated_draw: number | null
  description: string
  outlet_count: number
  tags: Tag[]
  cable: CableMini | null
  reservation: PortReservationMini | null
  created_at: string
  updated_at: string
}

export interface PowerPortWritePayload {
  device_id: string
  name: string
  type?: string
  maximum_draw?: number | null
  allocated_draw?: number | null
  description?: string
  tag_ids?: number[]
}

export interface PowerOutlet {
  id: string
  device: { id: string; name: string }
  name: string
  type: string
  type_display: string
  power_port: { id: string; name: string } | null
  feed_leg: "" | "A" | "B" | "C"
  description: string
  tags: Tag[]
  cable: CableMini | null
  reservation: PortReservationMini | null
  created_at: string
  updated_at: string
}

export interface PowerOutletWritePayload {
  device_id: string
  name: string
  type?: string
  power_port_id?: string | null
  feed_leg?: "" | "A" | "B" | "C"
  description?: string
  tag_ids?: number[]
}

// ─── Cooling intakes and outflows (#434) ────────────────────────────────────
// Hoses are references, not cables: an intake names the feed - or the other
// device's outflow (a CDU) - it takes coolant from.

export interface CoolingDeviceRef {
  id: string
  name: string
  device: { id: string; name: string }
  hidden?: undefined
}

interface CoolingComponentBase {
  id: string
  device: { id: string; name: string }
  name: string
  label: string
  connector: string
  connector_display: string
  diameter_mm: number | null
  /** Decimal string, null when not recorded. */
  max_flow_lpm: string | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface CoolingIntake extends CoolingComponentBase {
  cooling_feed: {
    id: string
    name: string
    /** null when the caller may not view the source (#453). */
    source: { id: string; name: string } | null
  } | null
  outflow: CoolingDeviceRef | null
  /** Connected to a feed or outflow the caller may not view (another
   * site's, #453): `cooling_feed` and `outflow` read null. */
  upstream_hidden?: boolean
}

/** An intake an outflow serves that the caller may not view (#453). */
export interface CoolingHiddenRef {
  id: null
  name: null
  device: null
  hidden: true
}

export interface CoolingOutflow extends CoolingComponentBase {
  intake: { id: string; name: string } | null
  /** The intakes on other devices this outflow feeds. */
  served: (CoolingDeviceRef | CoolingHiddenRef)[]
}

export interface CoolingComponentWritePayload {
  device_id: string
  name: string
  label?: string
  connector?: string
  diameter_mm?: number | null
  max_flow_lpm?: string | null
  description?: string
  cooling_feed_id?: string | null
  outflow_id?: string | null
  intake_id?: string | null
}

/** One hop of a cooling path, upstream first; a hop the caller may not
 * view comes back `{kind, hidden: true}`. */
export type CoolingHop =
  | {
      kind: "source" | "feed"
      id: string
      name: string
      hidden?: undefined
    }
  | {
      kind: "device"
      id: string
      name: string
      intake: { id: string; name: string } | null
      outflow: { id: string; name: string } | null
      hidden?: undefined
    }
  | { kind: "source" | "feed" | "device"; hidden: true }

export type CoolingPathStatus = "fed" | "open" | "loop" | "truncated"

export interface CoolingPath {
  intake: { id: string; name: string }
  status: CoolingPathStatus
  hops: CoolingHop[]
}

/** `GET /api/devices/<id>/cooling-path/`. */
export interface DeviceCoolingPath {
  device: { id: string; name: string }
  max_depth: number
  paths: CoolingPath[]
}

// ─── Device-type component templates ────────────────────────────────────────
// Materialised onto every new device of the type.
// ─── Modules (pluggable line cards) ─────────────────────────────────────────

export interface ModuleTypeOption {
  id: string
  name: string
  part_number: string
}

export interface ModuleType {
  id: string
  numid: number | null
  name: string
  manufacturer: { id: string; name: string } | null
  part_number: string
  faceplate: FaceplateDoc | null
  /** How the module is cooled (#434); "" = not recorded. */
  cooling_method?: string
  /** How many bays it fills, counting its own. */
  bay_width?: number
  /** A UPS's power or battery module; null = neither. */
  ups?: ModuleTypeUps | null
  /** Its 3D model's download URL, posed at a chassis' `bay:` anchor. */
  model_3d?: string | null
  model_3d_fit?: Model3DFit
  model_3d_up?: Model3DUp
  model_3d_front?: Model3DFront
  model_3d_far?: string | null
  model_3d_scan?: ModelScan | null
  /** The model Danbyte generates while it has none (#544), at its own
   * size (detail reads only). */
  model_3d_generated?: { url: string } | null
  description: string
  custom_fields: Record<string, unknown>
  tags: Tag[]
  interface_template_count: number
  module_count: number
  /** Detail only (0 in lists). */
  document_count?: number
  /** Local to this site under enhanced site separation; null = global
   * (#559). */
  owning_site?: { id: string; name: string } | null
  copied_from?: { id: string; name: string } | null
  copied_at?: string | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface ModuleTypeWritePayload {
  name: string
  manufacturer_id?: string | null
  part_number?: string
  bay_width?: number
  ups?: ModuleTypeUps | null
  cooling_method?: string
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export interface ModuleInterfaceTemplate {
  id: string
  name: string
  type: string
  enabled: boolean
  mgmt_only: boolean
  description: string
  created_at: string
  updated_at: string
}

/** A module type's power inlet (a PSU's) - stamped onto the host device as
 * a power port when the module is installed. */
export interface ModulePowerPortTemplate {
  id: string
  name: string
  type: string
  maximum_draw: number | null
  allocated_draw: number | null
  description: string
  created_at: string
  updated_at: string
}

/** A module type's rear port - a patch-panel insert's trunk side (#544),
 * stamped onto the host device as a rear port when the module is installed. */
export interface ModuleRearPortTemplate {
  id: string
  name: string
  type: string
  positions: number
  is_splitter: boolean
  description: string
  created_at: string
  updated_at: string
}

/** A module type's front port, mapped onto one of the same module type's
 * rear port templates (#544). */
export interface ModuleFrontPortTemplate {
  id: string
  name: string
  type: string
  rear_port_template: { id: string; name: string }
  rear_port_position: number
  positions: number
  description: string
  created_at: string
  updated_at: string
}

/** Hardware kind of an inventory item - what the part IS. */
export type InventoryItemKind =
  | "other"
  | "disk"
  | "cpu"
  | "ram"
  | "psu"
  | "fan"
  | "gpu"
  | "controller"
  | "transceiver"
  | "module"

/** Storage media/protocol for kind=disk ("" for non-disks). */
export type InventoryMedia = "" | "nvme" | "ssd" | "hdd" | "tape"

// Mirror api/models.py INVENTORY_ITEM_KINDS / INVENTORY_MEDIA_TYPES - one
// list for the device pane and the device-type template dialog.
export const INVENTORY_KIND_OPTIONS: {
  value: InventoryItemKind
  label: string
}[] = [
  { value: "other", label: "Other" },
  { value: "disk", label: "Disk" },
  { value: "cpu", label: "CPU" },
  { value: "ram", label: "RAM" },
  { value: "psu", label: "PSU" },
  { value: "fan", label: "Fan" },
  { value: "gpu", label: "GPU" },
  { value: "controller", label: "Controller" },
  { value: "transceiver", label: "Transceiver" },
  { value: "module", label: "Module" },
]

export const INVENTORY_MEDIA_OPTIONS: {
  value: InventoryMedia
  label: string
}[] = [
  { value: "nvme", label: "NVMe" },
  { value: "ssd", label: "SSD (SATA/SAS)" },
  { value: "hdd", label: "HDD" },
  { value: "tape", label: "Tape" },
]

/**
 * What "speed" means for a part depends on what the part is: a spindle rate
 * for an HDD, a bus width for an NVMe drive, a memory grade for a DIMM. These
 * are the common industry values per kind, offered as a dropdown - the field
 * stays free text so any vendor's wording still fits.
 */
const INVENTORY_SPEEDS_BY_KIND: Partial<Record<InventoryItemKind, string[]>> = {
  cpu: [
    "1.8 GHz",
    "2.0 GHz",
    "2.1 GHz",
    "2.2 GHz",
    "2.3 GHz",
    "2.4 GHz",
    "2.5 GHz",
    "2.6 GHz",
    "2.7 GHz",
    "2.8 GHz",
    "2.9 GHz",
    "3.0 GHz",
    "3.1 GHz",
    "3.2 GHz",
    "3.3 GHz",
    "3.4 GHz",
    "3.5 GHz",
    "3.6 GHz",
    "3.7 GHz",
    "3.8 GHz",
    "4.0 GHz",
    "4.2 GHz",
    "4.5 GHz",
    "5.0 GHz",
  ],
  ram: [
    "DDR3-1600",
    "DDR4-2133",
    "DDR4-2400",
    "DDR4-2666",
    "DDR4-2933",
    "DDR4-3200",
    "DDR5-4800",
    "DDR5-5600",
    "DDR5-6400",
  ],
  fan: ["3000 RPM", "6000 RPM", "9000 RPM", "12000 RPM"],
  transceiver: ["1G", "10G", "25G", "40G", "100G", "200G", "400G"],
  controller: ["PCIe 3.0 x8", "PCIe 4.0 x8", "PCIe 5.0 x8", "SAS 12Gb/s"],
  gpu: ["PCIe 3.0 x16", "PCIe 4.0 x16", "PCIe 5.0 x16"],
}

/** Disks are split further: a spinning disk has RPM, a flash disk has a bus. */
const INVENTORY_SPEEDS_BY_MEDIA: Record<
  Exclude<InventoryMedia, "">,
  string[]
> = {
  hdd: ["5400 RPM", "7200 RPM", "10K RPM", "15K RPM"],
  ssd: ["SATA 6Gb/s", "SAS 12Gb/s", "SAS 24Gb/s"],
  nvme: ["PCIe 3.0 x4", "PCIe 4.0 x4", "PCIe 5.0 x4", "PCIe 5.0 x8"],
  tape: ["LTO-6", "LTO-7", "LTO-8", "LTO-9"],
}

/** Speed values to offer for a part. Falls back to every known value when the
 * kind/media isn't pinned down yet - as in bulk edit across mixed rows. */
export function inventorySpeedSuggestions(
  kind?: InventoryItemKind | null,
  media?: InventoryMedia | null
): string[] {
  if (kind === "disk") {
    if (media) return INVENTORY_SPEEDS_BY_MEDIA[media]
    return Object.values(INVENTORY_SPEEDS_BY_MEDIA).flat()
  }
  if (kind && INVENTORY_SPEEDS_BY_KIND[kind])
    return INVENTORY_SPEEDS_BY_KIND[kind]!
  return [
    ...Object.values(INVENTORY_SPEEDS_BY_MEDIA).flat(),
    ...Object.values(INVENTORY_SPEEDS_BY_KIND).flat(),
  ]
}

/** Storage units (decimal, per the storage industry: 1 TB = 10¹² B).
 * Capacity is STORED in bytes - unit-agnostic from KB floppies to PB
 * arrays; these drive the UI pickers + display. */
export const STORAGE_UNITS = [
  { value: "KB", factor: 1e3 },
  { value: "MB", factor: 1e6 },
  { value: "GB", factor: 1e9 },
  { value: "TB", factor: 1e12 },
  { value: "PB", factor: 1e15 },
] as const

export type StorageUnit = (typeof STORAGE_UNITS)[number]["value"]

/** Bytes → "1.92 TB" (largest unit ≥ 1, trailing zeros trimmed). */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || bytes <= 0) return ""
  let best: (typeof STORAGE_UNITS)[number] = STORAGE_UNITS[0]
  for (const u of STORAGE_UNITS) if (bytes >= u.factor) best = u
  const v = bytes / best.factor
  const s = v >= 100 ? v.toFixed(0) : v.toFixed(2).replace(/\.?0+$/, "")
  return `${s} ${best.value}`
}

/** Bytes → the {value, unit} pair that shows it most naturally in a form. */
export function bytesToUnit(bytes: number | null): {
  value: string
  unit: StorageUnit
} {
  if (bytes == null || bytes <= 0) return { value: "", unit: "GB" }
  let best: (typeof STORAGE_UNITS)[number] = STORAGE_UNITS[0]
  for (const u of STORAGE_UNITS) if (bytes >= u.factor) best = u
  const v = bytes / best.factor
  return {
    value: String(Number(v.toFixed(3))),
    unit: best.value,
  }
}

/** {value, unit} → bytes (null when blank/invalid). */
export function unitToBytes(value: string, unit: StorageUnit): number | null {
  const n = Number(value)
  if (value.trim() === "" || !Number.isFinite(n) || n < 0) return null
  const factor = STORAGE_UNITS.find((u) => u.value === unit)?.factor ?? 1e9
  return Math.round(n * factor)
}

/** Where an inventory item is (docs/dcim/stock.md): seated in a port, loose
 * on a device, or in stock at a site and location. */
export type InventoryHome = "port" | "device" | "stock"

export interface InventoryItemRow {
  id: string
  /** Null for a part in stock. */
  device: { id: string; name: string } | null
  /** The stock place's location (a part on a device has none). */
  location?: { id: string; name: string } | null
  home?: InventoryHome
  /** What a module kept in inventory is. */
  module_type?: { id: string; name: string; part_number: string } | null
  parent: { id: string; name: string } | null
  name: string
  manufacturer: { id: string; name: string } | null
  part_id: string
  serial_number: string
  asset_tag: string
  expected_on?: string | null
  arrival?: Arrival | null
  order_ref?: string
  description: string
  kind: InventoryItemKind
  media: InventoryMedia
  capacity_bytes: number | null
  speed: string
  /** Where it sits - "Socket 1", "DIMM A1", "Bay 3". */
  slot: string
  /** CPU cores (kind=cpu). */
  cores: number | null
  status: StatusMini | null
  /** A transceiver's port (docs/dcim/inventory.md → Transceivers);
   * `cabled` when a cable ends on it or it is marked connected (null where
   * the list did not work it out). */
  interface: { id: string; name: string; cabled?: boolean | null } | null
  standard: string
  wavelength_nm: number | null
  reach_m: number | null
  connector: TransceiverConnector | ""
  /** The 3D part drawn in its port, set by hand. */
  accessory_type: { id: string; vendor: string; name: string } | null
  /** A transceiver's part on the Pluggables page: set by hand, else the one
   * whose part numbers list its part ID. */
  pluggable?: { id: string; vendor: string; name: string } | null
  /** The device's site, else the stock site. */
  site?: { id: string; name: string } | null
  tags: Tag[]
}

/** One row of the Inventory page (docs/dcim/stock.md) - `/api/inventory/`:
 * an inventory item or an installed module, with where it is. */
export interface InventoryEntryRow {
  id: string
  source: "item" | "module"
  home: "port" | "bay" | "device" | "stock"
  name: string
  kind: InventoryItemKind
  part_id: string
  serial_number: string
  asset_tag: string
  expected_on: string | null
  arrival: Arrival | null
  order_ref: string
  description: string
  status: StatusMini | null
  manufacturer: { id: string; name: string } | null
  site: { id: string; name: string } | null
  location: { id: string; name: string } | null
  device: { id: string; name: string } | null
  interface: { id: string; name: string } | null
  module_bay: { id: string; name: string } | null
  module_type: { id: string; name: string } | null
  created_at: string | null
  updated_at: string | null
}

/** `/api/inventory/counts/`: how many of a part there are in one place. */
export interface InventoryCountRow {
  id: string
  part: string
  kind: InventoryItemKind
  manufacturer: { id: string; name: string } | null
  site: { id: string; name: string } | null
  location: { id: string; name: string } | null
  count: number
}

/** A pluggable part (docs/dcim/pluggables.md): a transceiver, plug or
 * cord a model pack brings - `/api/accessory-types/`. */
export type AccessoryKind =
  "plug" | "transceiver" | "cord" | "blanking" | "cable-manager" | "shelf"

export const ACCESSORY_KIND_LABEL: Record<AccessoryKind, string> = {
  transceiver: "Transceiver",
  plug: "Plug",
  cord: "Cord",
  blanking: "Blanking panel",
  "cable-manager": "Cable manager",
  shelf: "Shelf",
}

/** A kind's label; an unknown one as it is. */
export function accessoryKindLabel(kind: string): string {
  return (
    (ACCESSORY_KIND_LABEL as Record<string, string | undefined>)[kind] ?? kind
  )
}

/** How a cord's run is drawn (the pack's `cable:` block). Sizes in mm. */
export interface AccessoryCable {
  profile: "zipcord" | "round" | "ribbon"
  jacket_mm: number
  /** Centre to centre: a zip cord's or ribbon's. */
  pitch_mm: number | null
  min_bend_mm: number | null
  /** A ribbon's jackets side by side (2-8); absent on the others. */
  count?: number
  /** Per part number: where one length needs a wider bend than
   * `min_bend_mm`. Absent when none. */
  min_bend_by_part?: Record<string, number>
}

/** A field a hand edit marks; a pack re-import keeps it. */
export type AccessoryHandField =
  | "fits"
  | "parts"
  | "standard"
  | "wavelength_nm"
  | "reach_m"
  | "cable"
  | "model"

export interface AccessoryType {
  id: string
  vendor: string
  name: string
  kind: AccessoryKind
  connector: string
  /** The port types it plugs into. */
  fits: string[]
  /** The vendor part numbers it stands for. */
  parts: string[]
  standard: string
  wavelength_nm: number | null
  reach_m: number | null
  cable: AccessoryCable | null
  /** A rack part's height; null for a 0U (vertical) cable manager. */
  u_height?: number | null
  /** A cable manager's inner channel, from its model. */
  pathway?: {
    kind: string
    inner_w_mm: number | null
    inner_d_mm: number | null
    passes?: { kind: string }[]
    has_lid?: boolean
  } | null
  model_url: string | null
  /** A rack part's front, as the rack elevation draws it. */
  front_image?: string | null
  pack_import: {
    pack: { name: string; version: string }
    file?: string
    triangles?: number
  } | null
  hand_edited: AccessoryHandField[]
  /** Ports and spare records that show it. */
  in_use: number | null
  /** Detail only: per part number, the records whose part ID it matches. */
  part_records?: Record<string, number>
  /** Detail only, a transceiver: the cord that plugs into it. */
  cord?: {
    id: string
    name: string
    connector: string
    model_url: string | null
    cable: AccessoryCable | null
  } | null
  /** After a model upload: what the check found. */
  model_notes?: string[]
  created_at: string
  updated_at: string
}

/** A cable manager in a rack, or in every rack of a type
 * (`/api/cable-managers/`). */
export interface CableManagerRow {
  id: string
  /** Its key among its rack's pathways. */
  key: string
  name: string
  rack: { id: string; name: string } | null
  rack_type: { id: string; name: string } | null
  site: { id: string; name: string } | null
  kind: "horizontal" | "vertical"
  subkind: RackPathwaySubkind | ""
  side: string
  face: string
  u_from: number | null
  u_to: number | null
  accessory_type: { id: string; name: string } | null
  cables: number | null
  full_pct: number | null
}

/** One place a part shows (`/api/accessory-types/<id>/usage/`). */
export interface AccessoryUsageRow {
  device: { id: string; name: string } | null
  site: { id: string; name: string } | null
  /** Null for a spare record (no port). */
  port: { kind: string; id: string; name: string; type: string } | null
  role: "transceiver" | "cord" | "plug"
  /** set: a record set to it by hand; part: a record whose part ID it
   * lists; fallback: the part a port takes without one. */
  source: "set" | "part" | "fallback"
  cabled: boolean
  cable_type: string
  item: {
    id: string
    name: string
    part_id: string
    serial_number: string
    standard: string
  } | null
}

/** A part in a port, for the interface page's thumbnail. */
export interface PortPart {
  /** Null for a reader who may not view module types. */
  id: string | null
  vendor: string
  name: string
  kind: string
  connector: string
  url: string
  cable?: AccessoryCable | null
}

/** `/api/interfaces/<id>/parts/`. */
export interface PortParts {
  port_type: string
  cabled: boolean
  color: string | null
  cable_type: string
  transceiver_part: PortPart | null
  cord_part: PortPart | null
}

export type TransceiverConnector =
  "lc" | "sc" | "mpo-12" | "mpo-16" | "rj45" | "dac" | "aoc" | "other"

export const TRANSCEIVER_CONNECTOR_OPTIONS: {
  value: TransceiverConnector
  label: string
}[] = [
  { value: "lc", label: "LC" },
  { value: "sc", label: "SC" },
  { value: "mpo-12", label: "MPO-12" },
  { value: "mpo-16", label: "MPO-16" },
  { value: "rj45", label: "RJ45" },
  { value: "dac", label: "DAC" },
  { value: "aoc", label: "AOC" },
  { value: "other", label: "Other" },
]

/** Standards the transceiver form suggests; any text is allowed. */
export const TRANSCEIVER_STANDARDS = [
  "1000BASE-SX",
  "1000BASE-LX",
  "1000BASE-T",
  "10GBASE-SR",
  "10GBASE-LR",
  "10GBASE-ER",
  "10GBASE-CU",
  "25GBASE-SR",
  "25GBASE-LR",
  "40GBASE-SR4",
  "40GBASE-LR4",
  "100GBASE-SR4",
  "100GBASE-LR4",
  "100GBASE-CWDM4",
  "400GBASE-DR4",
]

/** The transceiver an interface holds, as the interface row names it. */
export interface InterfaceTransceiver {
  id: string
  name: string
  part_id: string
  serial_number: string
  standard: string
}

export interface DeviceBayRow {
  id: string
  device: { id: string; name: string }
  name: string
  installed_device: { id: string; name: string } | null
  description: string
  tags: Tag[]
}

export interface ModuleBayRow {
  id: string
  device: { id: string; name: string }
  name: string
  label?: string
  position: string
  /** Bays that only count together, such as a battery string. */
  group?: string
  description: string
  /** Installed module, or null when the bay is empty. */
  module: InstalledModuleMini | null
  /** The wide module in another bay that fills this one too. */
  covered_by?: { module_id: string; bay: string; module_type: string } | null
  /** Part numbers of the module types that fit, from the type's bay
   * template - offered first on install. */
  suggested_modules?: string[]
  /** The module type only the device's own interfaces explain. */
  suggested_type?: { id: string; name: string } | null
  /** The chassis' manufacturer: its module types come first when the bay
   * suggests none. */
  chassis_manufacturer?: { id: string; name: string } | null
  tags: Tag[]
}

export interface ModuleWritePayload {
  device_id: string
  module_bay_id: string
  module_type_id: string
  status_id?: string | null
  serial_number?: string
  installed_on?: string | null
  replace_by?: string | null
  description?: string
  /** Take over same-named components the device already has. */
  adopt_components?: boolean
}

export interface ComponentTemplateBase {
  id: string
  name: string
  type: string
  description: string
  created_at: string
  updated_at: string
}

export interface InterfaceTemplate extends ComponentTemplateBase {
  enabled: boolean
  mgmt_only: boolean
  combo_group: string
  /** Copied to each device's interface as its Stack port mark. */
  stack_port?: boolean
}

export type ConsolePortTemplate = ComponentTemplateBase
export type ConsoleServerPortTemplate = ComponentTemplateBase

export interface PowerPortTemplate extends ComponentTemplateBase {
  maximum_draw: number | null
  allocated_draw: number | null
}

export interface PowerOutletTemplate extends ComponentTemplateBase {
  power_port_template: { id: string; name: string } | null
  feed_leg: "" | "A" | "B" | "C"
}

export interface CoolingIntakeTemplate extends Omit<
  ComponentTemplateBase,
  "type"
> {
  connector: string
  connector_display: string
  diameter_mm: number | null
  max_flow_lpm: string | null
}

export interface CoolingOutflowTemplate extends CoolingIntakeTemplate {
  intake_template: { id: string; name: string } | null
}

export interface RearPortTemplate extends ComponentTemplateBase {
  positions: number
  is_splitter?: boolean
}

export interface FrontPortTemplate extends ComponentTemplateBase {
  rear_port_template: { id: string; name: string }
  rear_port_position: number
}

export interface ComponentTemplateWritePayload {
  /** The owner: a device type, or a module type (its rear/front ports). */
  device_type_id?: string
  module_type_id?: string
  name: string
  type?: string
  description?: string
  // Per-kind extras (enabled/mgmt_only, draws, positions, rear-port link…)
  [key: string]: unknown
}

// ─── Cables (N-ary terminations: 1:1, breakout 1:N, M:N) ────────────────────

export type CableStatus = "connected" | "planned" | "decommissioning"

/** One "Sold in" row of a cable type. */
export interface CableTypePart {
  id: string
  part_number: string
  length: string | null
  length_unit: string
  color: string
  /** "blue" for a hex. */
  color_name: string
}

/** A lane of a tray type: components/floorplan/tray-lanes.ts has its parts. */
export interface TrayType {
  id: string
  numid: number | null
  name: string
  kind: string
  color: string
  level: TrayLevel
  level_display: string
  width_mm: number | null
  side_height_mm: number | null
  capacity: number | null
  /** From left to right; none when the type says nothing about them. */
  lanes: Lane[]
  /** What a new tray gets: of its site, or of every site without its own. */
  is_default: boolean
  description: string
  tray_count: number
  owning_site?: { id: string; name: string } | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export type TrayTypeWritePayload = Partial<
  Pick<
    TrayType,
    | "kind"
    | "color"
    | "level"
    | "width_mm"
    | "side_height_mm"
    | "capacity"
    | "lanes"
    | "is_default"
    | "description"
    | "custom_fields"
  >
> & { name: string; owning_site_id?: string | null; tag_ids?: number[] }

/** What of a tray a type gives; `cables`: some put in a lane by hand lose it. */
export type TrayTypeField =
  | "kind"
  | "color"
  | "level"
  | "width_mm"
  | "side_height_mm"
  | "capacity"
  | "lanes"
  | "cables"

/** `POST tray-types/<id>/apply/`. */
export interface TrayTypeUse {
  trays: {
    id: string
    name: string
    floor_plan: { id: string; name: string } | null
    /** What differs from the type. */
    changes: TrayTypeField[]
    /** What of that was changed on the tray since it got the type. */
    by_hand: TrayTypeField[]
    may_change: boolean
  }[]
  changed: number
  hidden_tray_count: number
}

export interface CableType {
  id: string
  numid: number | null
  name: string
  manufacturer: { id: string; name: string } | null
  /** The cable's `type`: cat6a, mmf-om4. */
  medium: string
  medium_display: string
  outer_diameter_mm: number | null
  min_bend_mm: number | null
  fiber_count: number | null
  profile: "" | "round" | "zipcord" | "ribbon"
  count: number | null
  pitch_mm: number | null
  description: string
  parts: CableTypePart[]
  cable_count: number
  owning_site?: { id: string; name: string } | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface CableTypeWritePayload {
  name: string
  manufacturer_id?: string | null
  medium: string
  outer_diameter_mm?: number | null
  min_bend_mm?: number | null
  fiber_count?: number | null
  profile?: CableType["profile"]
  count?: number | null
  pitch_mm?: number | null
  description?: string
  parts?: (Omit<CableTypePart, "id" | "color_name"> & { id?: string })[]
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

/** One row of `/api/cable-types/search/`: a type in a length and color it is
 * sold in, or the type itself. */
export interface CableTypeChoice {
  id: string
  cable_type: { id: string; name: string }
  label: string
  manufacturer: string
  part_number: string
  medium: string
  color: string
  length: string | null
  length_unit: string
  fiber_count: number | null
  /** One of the last used. */
  recent: boolean
}

/** Where a cable's size is from; null while it is not known. */
export interface CableSize {
  value: number | null
  source: "cable" | "type" | "cord" | null
}

export interface Cable {
  id: string
  numid: number | null
  label: string
  cable_type?: { id: string; name: string; medium: string } | null
  outer_diameter_mm?: number | null
  min_bend_mm?: number | null
  /** The sizes in use (detail only). */
  sizes?: { outer_diameter_mm: CableSize; min_bend_mm: CableSize } | null
  /** Its medium. With a cable type set it is the type's. */
  type: string
  type_display: string
  status: StatusMini | null
  length: string | null
  length_unit: string
  /** "" a person entered the length; "computed" a floor-plan route did. */
  length_source?: "" | "computed"
  color: string
  description: string
  /** Optical fibre: number of strands, or null for non-fibre. */
  fiber_count: number | null
  /** Sparse per-strand annotations keyed by 1-based position (as a string). */
  strands: Record<string, { label?: string; status?: string }>
  /** True when `type` is an optical-fibre medium (smf/mmf). */
  is_fiber: boolean
  /** The Proxmox SDN VNet id this cable is ("" = none). */
  pve_vnet?: string
  a_terminations: Termination[]
  b_terminations: Termination[]
  /** Its ways through racks, in short (`/api/cable-ways/`). */
  ways?: CableWaySummary[]
  /** May the caller change or delete THIS cable: a grant limited to sites
   * reaches a cable only when every end is at its sites. */
  permissions?: ObjectPerms
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface CableWaySummary {
  id: string
  rack: { id: string; name: string }
  end: CableWayEnd
  state: CableWayState
  source: "auto" | "manual"
  length_mm: number | null
  hops: number
}

export type CableWayEnd = "A" | "B" | "AB"
export type CableWayState = "proposed" | "recorded" | "dismissed"
export type CableWayExit = "port" | "top" | "bottom" | "side" | ""

/** One hop of a way: a pathway of the rack, and for a vertical one or a
 * 0U channel the units it enters and leaves at. */
export interface CableWayHop {
  /** The pathway's row (null in a proposal for one not pinned yet). */
  pathway: string | null
  key: string
  kind: RackPathwayKind
  label: string
  enter_u: number | null
  leave_u: number | null
  /** A stored hop whose pathway is gone, or hidden now. */
  missing?: boolean
  hidden?: boolean
}

/** A worked-out way (the engine's proposal or one of its alternatives). */
export interface CableWayProposal {
  hops: CableWayHop[]
  exit: CableWayExit
  points: [number, number, number][]
  length_mm: number
  reasons: string[]
  alternatives?: CableWayProposal[]
}

/** A stored way (`/api/cable-ways/`). */
export interface CableWay {
  id: string
  cable_id: string
  rack: { id: string; name: string }
  end: CableWayEnd
  state: CableWayState
  source: "auto" | "manual"
  exit: CableWayExit
  hops: CableWayHop[]
  points: [number, number, number][]
  length_mm: number | null
  reasons: string[]
  /** Out of date: a hop no longer resolves, or the cable's ends moved. */
  stale: boolean | null
  updated_at: string
}

/** A cable's length from its ways and its room route. */
export interface CableLengthEstimate {
  length_mm: number | null
  ways: {
    rack: { id: string; name: string }
    end: CableWayEnd
    length_mm: number
  }[]
  /** The floor plan whose stored route it adds. */
  route: string | null
  run_mm?: number
  drop_a_mm?: number
  drop_b_mm?: number
  way_a_mm?: number
  way_b_mm?: number
  extra_mm?: number
  slack_mm?: number
}

/** `GET /api/cable-ways/summary/?cable=` - every rack the cable is in. */
export interface CableWaysDoc {
  cable_id: string
  mode: "propose" | "record"
  racks: {
    rack: { id: string; name: string }
    end: CableWayEnd
    ports: string[]
    /** Where its stored floor-plan route meets the rack. */
    route: {
      exit: "top" | "bottom"
      elevation_mm: number
      /** The tray it meets there, by name. */
      tray: string | null
    } | null
    proposal: CableWayProposal | null
    way: CableWay | null
  }[]
  /** Stored ways of racks the cable has no end in now. */
  orphans: CableWay[]
  length: CableLengthEstimate | null
}

/** Tenant fibre-strand colour palette (GET/POST /api/fiber-settings/). */
export type StrandModelling = "off" | "count" | "accurate"

export interface FiberSettings {
  id: string
  colors: { name: string; hex: string }[]
  strand_modelling: StrandModelling
  updated_at: string
}

/** One termination in a write payload. */
export interface TerminationInput {
  kind: TerminationKind
  id: string
}

export interface CableWritePayload {
  a: TerminationInput[]
  b: TerminationInput[]
  label?: string
  pve_vnet?: string
  cable_type_id?: string | null
  outer_diameter_mm?: number | null
  min_bend_mm?: number | null
  type?: string
  status_id?: string | null
  length?: string | null
  length_unit?: string
  color?: string
  description?: string
  fiber_count?: number | null
  strands?: Record<string, { label?: string; status?: string }>
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Topology / trace graph (React Flow shape) ──────────────────────────────

export type TopoPortKind =
  "interface" | "front" | "rear" | "console" | "power" | "aux"

export interface TopoPort {
  name: string
  kind: TopoPortKind
  /** Rear port sharing this row - a panel's front ⇄ rear pass-through. */
  pair?: string
  /** The port's label and description (#541), each only when set. */
  label?: string
  description?: string
  /** The `pair` rear port's. */
  pair_label?: string
  pair_description?: string
}

/** The field the topology prints a port by (#541). */
export type TopologyPortName = "name" | "label" | "description"

export interface TopoNode {
  id: string
  /** "group" = a group_by=site|location aggregate (data is TopoGroupData);
   * "provider_network" = the node a set of circuits meets at (data is
   * TopoProviderNetworkData, #466). */
  type:
    | "device"
    | "interface"
    | "front_port"
    | "rear_port"
    | "group"
    | "provider_network"
    | "unknown_neighbor"
  data: {
    name: string
    device_id?: string
    interface_id?: string
    status?: string
    status_display?: string
    /** Device nodes: the lifecycle status row (`is_default` = the status a
     * new device gets). Trace device nodes carry it too. */
    status_mini?: (StatusMini & { is_default?: boolean }) | null
    device_type?: string | null
    device_type_id?: string | null
    /** Trace and LLDP-neighbour nodes carry no role or device_type_id. */
    role?: {
      id?: string
      name: string
      slug?: string
      color: string
      icon?: string
      is_patch_panel?: boolean
    } | null
    site?: string | null
    location?: string | null
    primary_ip?: string | null
    interface_count?: number
    device_name?: string
    /** Pass-through-only device (patch panel). */
    panel?: boolean
    /** Cabled ports, ordered - each is an edge anchor on the stencil card. */
    ports?: TopoPort[]
    /** The device's own choice of what its ports print by (#541); absent
     * follows the map. */
    port_name?: TopologyPortName
    /** `include=card` only: the card lines this device resolved to. */
    card?: TopoCard
    /** `include=photo` only. */
    photo?: TopoPhoto
    /** Provider network nodes (#466) - see TopoProviderNetworkData. */
    kind?: string
    provider_network_id?: string
    provider?: { id: string; name: string; color?: string }
    color?: string
    service_id?: string
    circuit_count?: number
    circuits?: TopoCircuitRef[]
    /** `group_clusters` only (#517): the cluster this device hosts. */
    cluster?: { id: string; name: string }
    /** The PLC station this device is in (#570), when the caller may view
     * it. A controller its modules were folded into (`collapse_stations`)
     * also carries them. */
    station?: TopoStation
    /** A cluster drawn as one card (components/topology/clusters.ts). */
    cluster_card?: TopoClusterCard
  }
}

/** A device's PLC station on the topology (#570). */
export interface TopoStation {
  id: string
  name: string
  slot: number
  is_controller: boolean
  /** Folded into this controller: the modules on the map, by slot. */
  module_count?: number
  modules?: { device_id: string; name: string; slot: number }[]
  /** Cables between the station's own parts, now inside the card. */
  inner?: number
}

/** A cluster on the topology (`group_clusters`, #517): its hosts on the
 * map and its cables to each other node, counted per far node. */
export interface TopoCluster {
  id: string
  name: string
  /** Its frame or card node id (`cl:<id>`). */
  frame: string
  /** Host node ids, by name. */
  members: string[]
  member_count: number
  /** Cables between its hosts. */
  inner: number
  links: { node: string; cable_count: number; edges: string[] }[]
}

/** What a cluster drawn as one card carries. */
export interface TopoClusterCard {
  id: string
  name: string
  member_count: number
  /** Its hosts' names, by name. */
  members: string[]
  inner: number
}

/** A circuit as the topology's provider network nodes and lines name it. */
export interface TopoCircuitRef {
  id: string
  cid: string
  provider: { id: string; name: string }
  type: { id: string; name: string; color: string } | null
  status: (StatusMini & { is_default?: boolean }) | null
  commit_rate_kbps: number | null
  /** On a node's list: the site its site-side end lands on. */
  site?: { id: string; name: string }
}

/** One end of a circuit between two of your sites, as its line on the
 * topology carries it: the termination, its site, and the device port it
 * is cabled to (through the panels in `via`). */
export interface TopoCircuitEnd {
  side: "A" | "Z"
  termination: {
    id: string
    side: string
    port_speed_kbps: number | null
    upstream_speed_kbps: number | null
  }
  site: { id: string; name: string }
  device: { id: string; name: string }
  port: { id: string; name: string; kind: string }
  via: string[]
}

/** A provider network node's data (#466): the hub its circuits meet at. */
/** An undocumented neighbour on the map (#581): one box, or a switch's many
 * as one card. */
export interface TopoUnknownNeighborData {
  kind: "unknown_neighbor"
  name: string
  count: number
  kinds: { kind: KnownNeighbor["kind"]; count: number }[]
  neighbors: Pick<
    KnownNeighbor,
    | "id"
    | "label"
    | "address"
    | "mac"
    | "vendor"
    | "remote_port"
    | "platform"
    | "kind"
    | "kind_label"
    | "port_name"
    | "device"
    | "seen_by"
    | "state"
    | "last_seen"
  >[]
  dimmed?: boolean
}

export interface TopoProviderNetworkData {
  kind: "provider_network"
  provider_network_id: string
  name: string
  service_id: string
  /** The colour the card wears (#540): its own, else its provider's;
   * blank draws the neutral card. */
  color?: string
  provider: { id: string; name: string; color?: string }
  circuit_count: number
  circuits: TopoCircuitRef[]
  dimmed?: boolean
}

/** Where a device's card lines came from, most specific first. `view` =
 * the query's `card_fields` (a saved view's own list). */
export type TopoCardSource =
  "device" | "view" | "role" | "tenant" | "deployment" | "default"

/** An IP on a card line: `address` bare, `cidr` with its prefix length. */
export interface TopoCardIp {
  id: string
  address: string
  cidr: string
}

/** Card line values. Only the keys in the node's `card.fields` are present;
 * site, location, role, device type and status are already on the node. */
export interface TopoCardValues {
  primary_ip?: TopoCardIp | null
  secondary_ip?: TopoCardIp | null
  oob_ip?: TopoCardIp | null
  /** Addresses with the IP role `loopback` assigned to this device. */
  loopback?: TopoCardIp[]
  serial?: string
  asset_tag?: string
  /** The device's own platform, else its type's. */
  platform?: { id: string; name: string } | null
  manufacturer?: { id: string; name: string } | null
  rack?: { id: string; name: string; position: number | null } | null
  /** The DIN-rail cabinet and the rail's label. */
  cabinet?: { id: string; name: string; rail: string | null } | null
  room?: { id: string; name: string } | null
  /** The site's region. */
  region?: { id: string; name: string } | null
  /** Null while the cluster device field is hidden. */
  cluster?: { id: string; name: string } | null
  virtual_chassis?: {
    id: string
    name: string
    position: number | null
  } | null
  description?: string
  software_version?: string
  /** The ISO date and its text in the reader's date format. */
  warranty_end?: { date: string; text: string } | null
  tags?: Pick<Tag, "name" | "slug" | "color">[]
  /** Visible device custom fields, raw values. */
  [cf: `cf_${string}`]: unknown
}

export interface TopoCard {
  /** Resolved line keys (at most 8); `[]` = name only. */
  fields: string[]
  source: TopoCardSource
  values: TopoCardValues
  /** The label of each custom-field line listed (`cf_<key>` → label);
   * absent when the card lists none. */
  labels?: Record<string, string>
}

/** A photo marker resolved to one of this node's cabled ports. `x y w h`
 * are fractions of the image; `port` is the port's current name. */
export interface TopoPhotoMarker {
  port: string
  port_id: string
  /** The marker kind as saved on the type (`interface`, `front-port`...). */
  kind: string
  x: number
  y: number
  w: number
  h: number
}

/** A device's, type's or role's photo size on the Diagram; "" inherits. */
export type TopologyPhotoSize = "rack" | "own"

export interface TopoPhoto {
  /** Null when the type has no front photo. */
  front: {
    /** Same-origin media URL. */
    url: string
    /** Height / width; null when unreadable (use `naturalWidth`). */
    aspect: number | null
    /** The file's own pixel width; null when unreadable. */
    width?: number | null
    /** Display-size override from the type's layout (`ImagePorts.view`):
     * a fraction of `width`, the size on every surface. */
    scale: number | null
    /** The calibrated photo's true width, mm (the device's calibration,
     * else its type's); null when it has none. */
    mm?: number | null
    markers: TopoPhotoMarker[]
  } | null
  /** How wide the Diagram draws it: as a 19-inch device (`rack`), or at
   * the photo's own size (`own`) - the device's setting, else its type's,
   * else its role's. */
  size?: TopologyPhotoSize
  /** The type can render a `TypeFaceplate` (on screen only). */
  type_faceplate: boolean
  u_height: number
  /** The type's rack footprint: a half-width photo is drawn half as wide. */
  rack_width?: "full" | "half"
  vc_position: number | null
}

/** A subnet both ends of one cable pair sit in (`include=link_ips`). */
export interface TopoLinkSubnet {
  cidr: string
  family: 4 | 6
  /** The A and B end addresses (bare), oriented like the pair. */
  a: string
  b: string
  /** The LAG or sub-interface carrying the address, when not the port. */
  a_via?: string | null
  b_via?: string | null
}

export interface TopoEdge {
  id: string
  source: string
  target: string
  type?: string
  data?: {
    cable_id?: string
    cable_type?: string
    color?: string
    status?: string
    /** Cable edges: the cable's status row (`is_default` = the status a new
     * cable gets). */
    status_mini?: (StatusMini & { is_default?: boolean }) | null
    /** `a_id`/`a_kind` (and b): the component at each end - its termination
     * kind (interface, front_port, circuit_termination, ...). */
    pairs?: {
      a: string
      b: string
      a_port?: string
      b_port?: string
      a_id?: string
      a_kind?: string
      b_id?: string
      b_kind?: string
      /** The cable end (A/B) each side is terminated on, oriented like the
       * rest of the pair; null where it cannot be told. */
      a_end?: "A" | "B" | null
      b_end?: "A" | "B" | null
      /** `include=link_ips`: each end's addresses with length (at most 8). */
      a_ips?: string[]
      b_ips?: string[]
      /** Subnets shared by both ends, v4 first (at most 8). */
      subnets?: TopoLinkSubnet[]
      /** More than 8 shared subnets; the rest were left out. */
      subnets_truncated?: boolean
      /** A tunnel map's link: each end's outside (underlay) address,
       * drawn after its interface name. */
      a_outside?: string | null
      b_outside?: string | null
    }[]
    /** `include=link_ips`: every pair's shared subnets, de-duplicated. */
    subnets?: string[]
    cable_numid?: number | null
    cable_label?: string
    /** A tunnel map's link (tunnels/tunnel-graph.ts): the tunnel it is. */
    tunnel?: { id: string; name: string }
    /** A line to a provider network (`type: "circuit"`, #466): the circuit,
     * its network, its site-side termination and site, and - when cabled -
     * the device port it lands on. */
    circuit?: TopoCircuitRef
    /** A circuit between two of your sites (`id: "cc:<circuit id>"`): its
     * two ends, the source's first. Absent on a line to a provider
     * network. */
    ends?: TopoCircuitEnd[]
    provider_network?: {
      id: string
      name: string
      service_id?: string
      provider?: { id: string; name: string }
    }
    termination?: {
      id: string
      side: string
      port_speed_kbps: number | null
      upstream_speed_kbps: number | null
    }
    site?: { id: string; name: string }
    device?: { id: string; name: string }
    port?: { id: string; name: string; kind: string }
    length?: string | null
    length_unit?: string
    /** Link speed from an endpoint interface (free-form, e.g. "10G"). */
    speed?: string | null
    /** Panels this collapsed end-to-end link passes through. */
    via?: string[]
    /** Trace map: this cable is part of the traced run. */
    marked?: boolean
    /** The aggregate each end belongs to (oriented with source/target);
     * both set = a member link of a bundle the canvas may fold. */
    lag?: {
      a: { id: string; name: string } | null
      b: { id: string; name: string } | null
    }
    /** Device-map edges: the port names this collapsed link ran through. */
    endpoints?: { a: string; b: string }
    /** Device-map edges touching the origin: the origin's own port name. */
    origin_port?: string
    a_label?: string
    b_label?: string
    /** Ghost (LLDP) edges: the device + port ids needed to materialise a cable. */
    source_device?: string
    target_device?: string
    local_port?: string
    remote_port?: string
    /** BGP edges: the sessions between the two devices (both directions). */
    sessions?: string[]
    /** BGP edges: the session kind; dependency edges: dependency or peer. */
    kind?: "ibgp" | "ebgp" | DependencyKind | null
    vrf?: string | null
    address_families?: string[]
    a_asn?: number | null
    b_asn?: number | null
    /** Dependency edges (`type: "dependency"`, #450): source is the
     * upstream card, target the downstream one. */
    dependency_id?: string
    medium?: DependencyMediumRef | null
    redundancy_group?: string
    description?: string
    upstream?: string
    downstream?: string
  }
}

/** One LLDP ghost edge (GET /api/monitoring/topology/ghosts/). */
export interface GhostEdgeData {
  source_device: string
  target_device: string
  local_port: string
  remote_port: string
  pairs: { a: string; b: string }[]
  /** The other end is an undocumented neighbour's card, not a device. */
  neighbor?: boolean
  target_node?: string
}

export interface DevicePathRun {
  origin: {
    name: string
    kind: TopoPortKind
    /** The aggregate this port is a member of, when it is one. `elsewhere`:
     * it sits on another member of the stack. */
    lag?: { id: string; name: string; device: string; elsewhere: boolean }
  }
  /** A breakout: the same cable leaving this port and landing in several
   * places. Each leg is the tail after the shared origin chip + segment. */
  legs?: DevicePathRun["steps"][]
  steps: (
    | {
        t: "chip"
        device_id: string
        device: string
        ports: { name: string; label?: string; interface_id: string | null }[]
        panel: boolean
        origin?: boolean
        /** The far end is a circuit termination; device_id is the circuit. */
        circuit?: boolean
      }
    | {
        t: "seg"
        cable_id: string
        cable_numid: number | null
        label: string
        cable_label: string | null
        color: string | null
        fiber?: boolean
        fiber_count?: number | null
        strand?: number
        strand_color?: { name: string; hex: string }
      }
  )[]
  complete: boolean
}

/** The view styles that own an arrangement in a saved view. Mirrors
 * `TopologyViewSerializer.POSITION_STYLES`. */
export type TopologyPositionStyle =
  "stencil" | "hierarchy" | "flat" | "diagram" | "routing"

export type TopologyLineType = "straight" | "elbow" | "bendy" | "cyclical"

/** A labelled box behind the map. Zones are annotation only; bands group
 * the cards inside them by geometry. */
export interface TopologyViewZone {
  id: string
  label: string
  x: number
  y: number
  w: number
  h: number
  /** One of `ZONE_COLORS`; a band may be neutral (null or ""). */
  color: string | null
  /** Absent = "zone" (every view saved before bands). */
  kind?: "zone" | "band"
  /** Bands: a row (`h`) or a side band (`v`). */
  orient?: "h" | "v"
  /** Bands generated by Arrange: what they were generated from. */
  rule?: { by: "role" | "device_type"; ids: string[] }
  /** A row of several layers: a sub-row each (`stack`) or mixed in one
   * (`row`, the default). */
  layout?: "stack" | "row"
  /** A row: the line its cards' cables take (absent: Default). */
  line?: TopologyLineType
  /** The Routing tab: the AS this box frames (an AS box). */
  asn?: number
}

/** The Diagram tab's display settings (`state.filters.diagram`). */
export interface TopologyDiagramDisplay {
  mode: "simple" | "detailed"
  face: "card" | "photo"
  line: TopologyLineType
  labels: ("subnet" | "ip" | "port")[]
  /** The view's own card lines; absent inherits, `[]` = name only. */
  fields?: string[]
  /** Where cables meet a photo: on its ports (absent), or spread along
   * its edge like a card's. */
  photo_anchor?: TopologyPhotoAnchor
}

/** Where cables meet a device drawn as its photo. */
export type TopologyPhotoAnchor = "ports" | "edge"

/** `state.filters`: the map's settings under the page's own names. */
export interface TopologyViewFilters {
  [key: string]: unknown
  diagram?: TopologyDiagramDisplay
  /** The Routing tab's display. */
  routing?: RoutingDisplay
}

/** A per-link override, keyed by the sorted device pair `"<uuid>|<uuid>"`. */
export interface TopologyLinkOverride {
  line?: TopologyLineType
  /** Which side a cyclical arc bulges to. */
  flip?: 1 | -1
}

/** A free-text or icon annotation on the Diagram tab. */
/** A Diagram note: free text, or an icon with a caption under it. */
export interface TopologyViewNote {
  id: string
  kind: "text" | "icon"
  /** Its centre, as a card's. */
  x: number
  y: number
  text?: string
  icon?: "cloud" | "globe" | "building"
  /** Absent = "m". */
  size?: "s" | "m" | "l"
  /** A text note on a chip with a hairline edge. */
  outline?: boolean
}

export interface TopologyViewState {
  filters?: TopologyViewFilters
  /** Node arrangements per view style - the cards differ in size between
   * styles, so each keeps its own coordinates. */
  positions_by_style?: Partial<
    Record<TopologyPositionStyle, Record<string, [number, number]>>
  >
  /** The style-on-save arrangement. Predates `positions_by_style`; still
   * written so older readers keep working. */
  positions?: Record<string, [number, number]>
  /** Labelled backdrop boxes, per view style - same reason as positions. */
  zones_by_style?: Partial<Record<TopologyPositionStyle, TopologyViewZone[]>>
  /** What the eyes switched off - `components/topology/hidden.ts`'s
   * TopoHidden; a flat list of node ids in views saved before it. */
  hidden?: unknown
  /** Per-link line overrides (at most 20,000). */
  links?: Record<string, TopologyLinkOverride>
  /** Per-device overrides, keyed by device id. */
  nodes?: Record<
    string,
    {
      face?: "card" | "photo"
      anchor?: TopologyPhotoAnchor
      /** The line its cables take (absent: Default). */
      line?: TopologyLineType
    }
  >
  /** Diagram annotations (at most 500). */
  notes?: TopologyViewNote[]
}

export interface TopologyViewSaved {
  id: string
  numid: number | null
  name: string
  state: TopologyViewState
  created_at: string
  updated_at: string
}

/** The light saved-view list (GET /api/topology-views/?picker=1) - no state. */
export interface TopologyViewSummary {
  id: string
  numid: number | null
  name: string
  updated_at: string
}

/** A saved view as the Topology page lists it
 * (GET /api/topology-views/?summary=1): who made it and changed it last,
 * from the change log ("" when the log has none), and whether it is the
 * tenant's default. */
export interface TopologyViewListRow extends TopologyViewSummary {
  created_at: string
  created_by: string
  updated_by: string
  is_default: boolean
}

export interface TopologyGraphMeta {
  /** `include=card`: the tenant/deployment global list (before role, view
   * and device lists). `uses_monitor` = some node lists `monitor` (fetch
   * check states). */
  card?: { fields: string[]; source: TopoCardSource; uses_monitor: boolean }
}

export interface TopologyGraph {
  nodes: TopoNode[]
  edges: TopoEdge[]
  /** Present only when the query asked for an `include`. */
  meta?: TopologyGraphMeta
  /** `group_clusters` only (#517). */
  clusters?: TopoCluster[]
}

export type TopologyInclude = "card" | "link_ips" | "photo"

/** The /api/topology/ query - GET params, or the POST body for large sets. */
export interface TopologyQuery {
  /** Present (even empty) = the induced subgraph on exactly these devices;
   * focus and filters are ignored. At most 10,000. */
  devices?: string[]
  device?: string
  depth?: number
  site?: string
  location?: string
  role?: string
  status?: string
  /** Tag slug. */
  tag?: string
  /** Walk patch panels end to end (the server default is on). */
  collapse_panels?: boolean
  /** Hosts of a cluster carry `cluster`, and the graph `clusters` (#517).
   * Off by default; ignored with `group_by`. */
  group_clusters?: boolean
  /** Fold each PLC station into its controller's card (#570). The server
   * default is on; ignored with `devices`. */
  collapse_stations?: boolean
  group_by?: "site" | "location"
  /** Opt-in enrichment; ignored with `group_by`. */
  include?: TopologyInclude[]
  /** A saved view's own card lines, applied over role and global lists. */
  card_fields?: string[]
}

function topologyParams(q: TopologyQuery): URLSearchParams {
  const p = new URLSearchParams()
  if (q.devices) p.set("devices", q.devices.join(","))
  for (const k of [
    "device",
    "site",
    "location",
    "role",
    "status",
    "tag",
    "group_by",
  ] as const) {
    const v = q[k]
    if (v) p.set(k, v)
  }
  if (q.depth !== undefined) p.set("depth", String(q.depth))
  if (q.collapse_panels !== undefined)
    p.set("collapse_panels", q.collapse_panels ? "1" : "0")
  if (q.group_clusters) p.set("group_clusters", "1")
  if (q.collapse_stations !== undefined)
    p.set("collapse_stations", q.collapse_stations ? "1" : "0")
  if (q.include?.length) p.set("include", q.include.join(","))
  if (q.card_fields) p.set("card_fields", q.card_fields.join(","))
  return p
}

/** POST /api/topology/ with the query as a JSON body. A device set rides
 * here: a few hundred ids overflow gunicorn's 8190-byte request line. */
export function postTopology(
  q: TopologyQuery,
  init: { signal?: AbortSignal } = {}
): Promise<TopologyGraph> {
  return api<TopologyGraph>("/api/topology/", {
    method: "POST",
    body: JSON.stringify(q),
    signal: init.signal,
  })
}

/** The topology graph: GET for a filtered or focused map, POST once a
 * device set is given. */
export function fetchTopology(
  q: TopologyQuery,
  init: { signal?: AbortSignal } = {}
): Promise<TopologyGraph> {
  if (q.devices !== undefined) return postTopology(q, init)
  return api<TopologyGraph>(`/api/topology/?${topologyParams(q)}`, {
    signal: init.signal,
  })
}

// ── The Routing tab (`/api/topology/routing/`) ──────────────────────────

/** A line layer of the Routing tab; each is an edge `type` too (the
 * Circuits layer's lines are `circuit`, the Cables layer's `cable`). */
export type RoutingLayer =
  "ebgp" | "ibgp" | "ospf" | "isis" | "static" | "circuits" | "cables"

/** A Routing card's lines (`filters.routing.fields`). */
export type RoutingCardField =
  "role" | "router_id" | "asn" | "loopback" | "site" | "primary_ip" | "status"

/** The routing table the Routing tab draws: the global one, every one, or
 * a VRF by id. */
export type RoutingVrf = "global" | "all" | (string & {})

/** The Routing tab's display a saved view keeps (`filters.routing`). */
export interface RoutingDisplay {
  mode?: "simple" | "detailed"
  /** Each layer on or off; absent = its default. */
  layers?: Partial<Record<RoutingLayer, boolean>>
  /** The card lines; absent = the default list. */
  fields?: RoutingCardField[]
  /** The table drawn; absent = every table. */
  vrf?: RoutingVrf
  /** The Checks chip on; absent = off. */
  checks?: boolean
}

/** A Checks item: something that looks wrong on one line. */
export type RoutingCheckKind =
  | "bgp_one_sided"
  | "bgp_as_mismatch"
  | "ospf_area"
  | "ospf_timers"
  | "ospf_mtu"
  | "isis_level"

export interface RoutingCheck {
  id: string
  kind: RoutingCheckKind
  /** The line it is on. */
  edge: string
  layer: "ebgp" | "ibgp" | "ospf" | "isis" | "static"
  /** The line's two ends ("r1 ⇄ r2"). */
  title: string
  text: string
}

/** A routing process on a router. */
export interface RoutingProcess {
  kind: "bgp" | "ospf" | "isis" | "eigrp" | "ldp" | "static"
  id: string | null
  vrf: string | null
  router_id: string | null
  asn?: number
  asn_id?: string
  cluster_id?: string | null
  /** Static routes: how many. */
  count?: number
}

export interface RoutingRouterData {
  kind: "device" | "vm"
  device_id: string | null
  vm_id: string | null
  name: string
  role: { id: string; name: string; slug: string; color: string } | null
  status_mini: (StatusMini & { is_default?: boolean }) | null
  site: string | null
  site_id: string | null
  primary_ip: string | null
  /** Runs a routing process (false: only the far end of a line). */
  router: boolean
  router_id: string | null
  /** Its local ASes, one per BGP instance (table). */
  asns: { asn: number; vrf: string | null }[]
  /** The AS box it sits in. */
  as_group: number | null
  loopback: string | null
  instances: RoutingProcess[]
}

export interface RoutingRef {
  id: string
  name: string
}

/** One BGP session as a line's panel lists it. */
export interface RoutingSessionRow {
  id: string
  numid: number | null
  name: string | null
  /** The node whose session it is. */
  node: string
  vrf: string | null
  local_asn: number | null
  remote_asn: number | null
  local_address: string | null
  remote_address: string | null
  interface: string | null
  status_mini: (StatusMini & { is_default?: boolean }) | null
  peer_group: RoutingRef | null
  import_policy: RoutingRef | null
  export_policy: RoutingRef | null
  address_families: {
    afi_safi: string
    activate: boolean
    import_policy: RoutingRef | null
    export_policy: RoutingRef | null
    maximum_prefix: number | null
    maximum_prefix_threshold: number | null
    maximum_prefix_restart: number | null
    maximum_prefix_warning_only: boolean | null
    route_reflector_client: boolean | null
  }[]
  maximum_prefix: number | null
  maximum_prefix_threshold: number | null
  maximum_prefix_restart: number | null
  maximum_prefix_warning_only: boolean | null
  bfd: boolean
  bfd_profile: RoutingRef | null
  keepalive: number | null
  hold_time: number | null
  route_reflector_client: boolean
  cluster_id: string | null
  rpki_caches: RoutingRef[]
}

export interface RoutingBgpData {
  kind: "ebgp" | "ibgp" | null
  vrf: string | null
  address_families: string[]
  /** The source end's AS, then the target's. */
  a_asn: number | null
  b_asn: number | null
  pairs: { a: string; b: string }[]
  sessions: RoutingSessionRow[]
  /** iBGP: a route reflector at the source, its client at the target. */
  rr: { reflector: string; client: string; cluster_id: string | null } | null
  /** Only one end defines the session. */
  one_sided: boolean
  vrf_id?: string | null
  /** The Checks kinds on this line. */
  problems?: RoutingCheckKind[]
}

/** One end of an OSPF or IS-IS adjacency. */
export interface RoutingIgpEnd {
  node: string
  /** The OSPF / IS-IS interface row. */
  id: string
  instance_id: string
  process: string | null
  interface: string | null
  interface_id: string | null
  vm_interface_id: string | null
  network_type: string | null
  passive: boolean
  bfd: boolean
  bfd_profile: RoutingRef | null
  /** The authentication kind (md5, sha…), null for none. */
  authentication: string | null
  /** The keychain's name - never its key. */
  keychain: RoutingRef | null
  // OSPF
  area?: string
  area_ref?: RoutingRef | null
  cost?: number | null
  priority?: number | null
  hello?: number | null
  dead?: number | null
  mtu?: number | null
  mtu_ignore?: boolean
  // IS-IS
  level?: "1" | "2" | "1-2"
  metric?: number | null
  metric_l2?: number | null
  hello_interval?: number | null
  hello_multiplier?: number | null
}

/** One adjacency on an IGP line: two interfaces joined by a cable (through
 * patch panels) or sharing a subnet. */
export interface RoutingIgpLink {
  via: "cable" | "subnet"
  cable_id: string | null
  subnet: string | null
  /** The end on the line's source, then its target's. */
  a: RoutingIgpEnd
  b: RoutingIgpEnd
}

export interface RoutingOspfData {
  vrf: string | null
  vrf_id: string | null
  version: 2 | 3
  /** The area both ends are in; null when they differ. */
  area: string | null
  /** Each end's area (the first link's), source first. */
  areas: [string, string]
  /** Each end's cost (the first link's), source first. */
  cost: [number | null, number | null]
  links: RoutingIgpLink[]
  problems?: RoutingCheckKind[]
}

export interface RoutingIsisData {
  vrf: string | null
  vrf_id: string | null
  /** The level the two ends meet at; null when they share none. */
  level: "1" | "2" | "1-2" | null
  levels: [string, string]
  metric: [number | null, number | null]
  links: RoutingIgpLink[]
  problems?: RoutingCheckKind[]
}

/** Static routes from the source to the router their next hop is on. */
export interface RoutingStaticData {
  vrf: string | null
  vrf_id: string | null
  count: number
  /** The first routes; `count` has them all. */
  routes: {
    id: string
    numid: number | null
    prefix: string
    next_hop: string
    distance: number | null
  }[]
  problems?: RoutingCheckKind[]
}

export interface RoutingCableData {
  cables: {
    id: string
    numid: number | null
    label: string | null
    a: string | null
    b: string | null
  }[]
}

export type RoutingNode =
  | { id: string; type: "router"; data: RoutingRouterData }
  | { id: string; type: "provider_network"; data: TopoProviderNetworkData }

/** A BGP line: eBGP or iBGP. */
export interface RoutingBgpEdge<
  TKind extends "ebgp" | "ibgp" = "ebgp" | "ibgp",
> {
  id: string
  source: string
  target: string
  type: TKind
  data: RoutingBgpData
}

export type RoutingEdge =
  | RoutingBgpEdge<"ebgp">
  | RoutingBgpEdge<"ibgp">
  | {
      id: string
      source: string
      target: string
      type: "circuit"
      data: NonNullable<TopoEdge["data"]>
    }
  | {
      id: string
      source: string
      target: string
      type: "cable"
      data: RoutingCableData
    }
  | {
      id: string
      source: string
      target: string
      type: "ospf"
      data: RoutingOspfData
    }
  | {
      id: string
      source: string
      target: string
      type: "isis"
      data: RoutingIsisData
    }
  | {
      id: string
      source: string
      target: string
      type: "static"
      data: RoutingStaticData
    }

/** An AS box: the cards whose global table runs this AS. */
export interface RoutingAsGroup {
  id: string
  asn: number
  asn_id: string | null
  /** The ASN's description, first line. */
  name: string | null
  nodes: string[]
}

export interface RoutingTopology {
  nodes: RoutingNode[]
  edges: RoutingEdge[]
  as_groups: RoutingAsGroup[]
  meta: {
    /** The layers the caller may see. */
    layers: Record<RoutingLayer, boolean>
    requested: RoutingLayer[]
    /** The table drawn. */
    vrf?: RoutingVrf
    /** The VRFs the map's processes and routes run in. */
    vrfs?: (RoutingRef & { color: string | null })[]
  }
  /** What looks wrong on the lines drawn. */
  checks?: RoutingCheck[]
}

export type RoutingQuery = Omit<
  TopologyQuery,
  | "include"
  | "card_fields"
  | "group_by"
  | "collapse_panels"
  | "collapse_stations"
> & { chassis?: string[]; layers?: RoutingLayer[]; vrf?: RoutingVrf }

/** The Routing tab's map, the query as a JSON body (a device set would
 * overflow a URL). */
export function fetchRoutingTopology(
  q: RoutingQuery,
  init: { signal?: AbortSignal } = {}
): Promise<RoutingTopology> {
  return api<RoutingTopology>("/api/topology/routing/", {
    method: "POST",
    body: JSON.stringify(q),
    signal: init.signal,
  })
}

/** The card-line vocabulary, served with the settings so it lives in one
 * place. `cf_<key>` keys are not listed; add the tenant's device custom
 * fields client-side. */
export interface TopologyCardVocabulary {
  available: string[]
  /** The keys that render as the card's pill, not as a line. */
  pills: string[]
  defaults: string[]
  max_fields: number
}

/** The effective card lines for the active tenant (GET /api/topology-card/).
 * A `role:<slug>` absent from `role_overrides` inherits `fields`. */
export interface TopologyCardConfig extends TopologyCardVocabulary {
  fields: string[]
  role_overrides: Record<string, string[]>
  source: "tenant" | "deployment" | "default"
}

/** Card-lines editor shape: GET/PUT /api/deployment/topology-card/ and
 * /api/tenant-settings/topology-card/. A PUT of `card_fields: null` resets
 * to the built-in default. */
export interface TopologyCardSettings extends TopologyCardVocabulary {
  card_fields: string[]
  /** `card_fields` is the built-in default (nothing stored). */
  is_default: boolean
  role_overrides: Record<string, string[]>
  /** Tenant layer only: whether this tenant overrides the deployment. */
  override?: boolean
  /** Tenant layer only: what it inherits when `override` is false. */
  deployment_defaults?: {
    card_fields: string[]
    /** The deployment stores no list: `card_fields` is the default. */
    is_default: boolean
    role_overrides: Record<string, string[]>
  }
}

/** A device palette row (GET /api/devices/?picker=palette). */
export interface DevicePaletteRow {
  id: string
  numid: number | null
  name: string
  role: {
    id: string
    name: string
    slug: string
    color: string
    icon?: string
    is_patch_panel?: boolean
  } | null
  device_type: {
    id: string
    name: string
    model: string
    manufacturer: { id: string; name: string } | null
  } | null
  site: { id: string; name: string } | null
  location: { id: string; name: string } | null
  rack: { id: string; name: string } | null
  status: StatusMini | null
  /** The type has a front photo. */
  has_photo: boolean
}

/** GET /api/topology/logical/ - VLANs as rails, devices + VMs attached. */
export interface LogicalRail {
  id: string
  vlan_id: number
  name: string
  /** VLAN's own color, else its zone's; "" = palette shade. */
  color: string
  group: string | null
  /** The VLAN's status, for its pill on the rail. */
  status?: StatusMini | null
}

export interface LogicalNode {
  kind: "device" | "vm"
  id: string
  name: string
  /** The status's display name (older readers); `status_mini` has its
   * color. */
  status: string | null
  status_mini?: StatusMini | null
  /** The role, whose color fills the card. */
  role?: { id: string; name: string; color: string } | null
  /** Role name (devices) or cluster name (VMs). */
  sub: string | null
  attachments: {
    rail: string
    iface: string
    tagged: boolean
    /** Interface id for device attachments (click-through); null for VMs. */
    iface_id: string | null
  }[]
}

export interface LogicalTopology {
  rails: LogicalRail[]
  nodes: LogicalNode[]
}

/** Trace adds an origin + a completeness flag to the same graph shape. */
export interface TraceGraph extends TopologyGraph {
  origin: { type: string; id: string }
  complete: boolean
  /** Device-level map of the traced devices, with the traced cables
   * flagged (edge.data.marked). Drawn as the trace map, in the Diagram's
   * cards (trace-section.tsx). */
  device_graph?: TopologyGraph
}

export interface InterfaceOption {
  id: string
  name: string
  device_id: string
}

export interface IPWritePayload {
  /** May carry a length ("10.0.0.1/31"); it lands in mask_length. */
  ip_address: string
  mask_length?: number | null
  prefix_id?: string
  status_id?: string | null
  role_id?: string | null
  assigned_device_id?: string | null
  assigned_interface_id?: string | null
  assigned_vm_id?: string | null
  assigned_vm_interface_id?: string | null
  switch_id?: string | null
  switch_interface_id?: string | null
  mac_address?: string
  dns_name?: string
  description?: string
  reservation_note?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

/** One row on the MAC addresses page: a MAC and everything it's paired with. */
/** A MAC's interface assignment, as returned by the aggregation views. */
export interface MacIfaceRef {
  id: string
  name: string
  device: { id: string; name: string }
}

/** A VM interface bearing the MAC - links to the VM, since VM interfaces
 * have no page of their own. */
export interface MacVmIfaceRef {
  id: string
  name: string
  vm: { id: string; name: string }
}

/** Where a MAC's vendor came from: the IEEE registry, a tenant's custom
 * range, the locally-administered bit, or a hand-set override. */
export interface MacVendor {
  name: string
  source: "ieee" | "custom" | "local" | "override"
}

/** A first-class MAC object (row-level view on the aggregation pages). */
export interface MacObject {
  id: string
  numid: number | null
  mac_address: string
  description: string
  vendor_override: string
  assigned_interface: MacIfaceRef | null
  tags: Tag[]
}

/** MAC object on the detail page - adds its editable custom-field values. */
export interface MacObjectDetail extends MacObject {
  custom_fields: Record<string, unknown>
}

export interface MacEntry {
  mac: string
  vendor: MacVendor | null
  interfaces: MacIfaceRef[]
  vm_interfaces: MacVmIfaceRef[]
  ips: {
    id: string
    ip_address: string
    device: { id: string; name: string } | null
  }[]
  objects: MacObject[]
  /** Where the network learned it - the MAC page's Location (#344). */
  location: MacListLocation | null
}

/** MAC detail - richer than the list row (interface enabled, IP status). */
export interface MacDetail {
  mac: string
  vendor: MacVendor | null
  objects: MacObjectDetail[]
  interfaces: {
    id: string
    name: string
    enabled: boolean
    device: { id: string; name: string }
  }[]
  vm_interfaces: (MacVmIfaceRef & { enabled: boolean })[]
  ips: {
    id: string
    ip_address: string
    status: { name: string; color: string; text_color: string } | null
    device: { id: string; name: string } | null
    interface: { id: string; name: string } | null
  }[]
  /** SNMP sightings - the ARP/FDB rows on polled devices that carry this MAC.
   * A MAC clicked on a monitoring card may exist only here. Present and gone
   * rows (the history) since #284; a device polled before 0.17 still answers
   * from its old tables with `first_seen` null. */
  seen: {
    /** The polled owner - a device OR a VM (#139), never both. */
    device?: { id: string; name: string } | null
    vm?: { id: string; name: string } | null
    source: "arp" | "fdb"
    ip?: string | null
    port?: string | null
    interface?: { id: string; name: string } | null
    vlan?: number | null
    first_seen?: string | null
    last_seen?: string | null
    gone_at?: string | null
    present?: boolean
    /** fdb rows: is the port an access port or an uplink. */
    role?: "access" | "uplink" | null
  }[]
  /** Where the MAC really sits; null when no viewable switch reports it. */
  location?: MacLocation | null
  /** IPs the MAC answers to, with where each was learned. */
  ips_observed?: ObservedIp[]
  /** Names in label priority: known object, then DNS, then DHCP. */
  names?: ObservedName[]
  name?: string | null
  name_source?: ObservedName["source"] | null
}

/** Full first-class MAC object - the `/api/mac-addresses/` CRUD serializer.
 * Same shape as the detail-page object, plus timestamps. */
export interface MACAddress extends MacObjectDetail {
  vendor: MacVendor | null
  location: MacListLocation | null
  created_at: string
  updated_at: string
}

/** A tenant's custom OUI range (`/api/oui-ranges/`). */
export interface OuiRange {
  id: string
  /** Colon-separated display form, e.g. "02:00:aa" or "06:00:cc:0". */
  prefix: string
  bits: number
  vendor: string
  description: string
  created_at: string
  updated_at: string
}

export interface OuiImportRun {
  id: string
  source: "upload" | "url"
  source_url: string
  status: "queued" | "running" | "success" | "failed"
  progress: {
    done?: number
    total?: number
    created?: number
    updated?: number
    removed?: number
  }
  error: string
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface OuiStatus {
  prefixes: number
  last_import: OuiImportRun | null
}

export interface MACAddressWritePayload {
  mac_address: string
  assigned_interface_id: string | null
  description: string
  tag_ids: number[]
  custom_fields: Record<string, unknown>
  vendor_override?: string
}

export interface IPBulkUpdateFields {
  status_id?: string | null
  role_id?: string | null
  description?: string
  add_tag_ids?: number[]
  remove_tag_ids?: number[]
}

// Nested IPs endpoint returns a flat list (no DRF pagination on this
// action). Carries the same Paginated-ish shape so the React side can
// reuse list helpers.
/** A DHCP scope's pool range on a prefix - shades free addresses in the pane. */
export interface DhcpScopeRange {
  scope_id: string
  name: string
  start: string
  end: string
  /** Exclusion ranges carved out of the pool - never shaded as pool space. */
  exclusions: { start: string; end: string }[]
}

export interface IPListResponse {
  count: number
  results: IPAddress[]
  /** Present on the prefix IPs endpoint: the scope pool ranges on this prefix. */
  dhcp_ranges?: DhcpScopeRange[]
}

export interface BulkUpdateFields {
  status_id?: string | null
  role_id?: string | null
  vrf_id?: string | null
  site_id?: string | null
  vlan_id?: string | null
  description?: string
  auto_gateway?: boolean
  add_tag_ids?: number[]
  remove_tag_ids?: number[]
}

// ─── VLAN (full read+write shape, separate from VLANOption picker shape) ─

export interface VLAN {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  vlan_id: number
  name: string
  /** The VLAN's own display colour ("" when unset). */
  color: string
  site: { id: string; name: string } | null
  group: { id: string; name: string } | null
  zone: { id: string; name: string; color: string; text_color: string } | null
  /** The routing table the VLAN's SVI lives in, when documented. */
  vrf: { id: string; name: string; rd: string; color: string } | null
  /** Active / Reserved / Deprecated, or the tenant's own (#172). */
  status: StatusMini | null
  description: string
  tags: Tag[]
  prefix_count: number
  /** L2VPNs terminating on this VLAN; 0 on list responses. */
  l2vpn_count: number
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface VLANWritePayload {
  vlan_id: number
  name: string
  color?: string
  site_id?: string | null
  group_id?: string | null
  zone_id?: string | null
  vrf_id?: string | null
  status_id?: string | null
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export interface VLANGroup {
  id: string
  numid: number | null
  name: string
  slug: string
  site: { id: string; name: string } | null
  cluster: { id: string; name: string } | null
  min_vid: number
  max_vid: number
  description: string
  vlan_count: number
  created_at: string
  updated_at: string
}

export interface VLANGroupWritePayload {
  name: string
  slug?: string
  site_id?: string | null
  cluster_id?: string | null
  min_vid: number
  max_vid: number
  description?: string
}

export interface VLANGroupOption {
  id: string
  name: string
  slug: string
  min_vid: number
  max_vid: number
}

// ─── Zones (Palo-Alto-style firewall zones, full read+write) ─────────────

export interface Zone {
  id: string
  name: string
  slug: string
  color: string
  text_color: string
  description: string
  weight: number
  usage_count: number
  owning_site: { id: string; name: string } | null
  permissions?: ObjectPerms
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface ZoneWritePayload {
  name: string
  slug?: string
  color?: string
  description?: string
  weight?: number
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
  owning_site_id?: string | null
}

/** Picker shape (?picker=1). */
export interface ZoneOption {
  id: string
  name: string
  slug: string
  color: string
  text_color: string
  weight: number
}

// ─── FHRP groups ───────────────────────────────────────────────────────────

export type FHRPProtocol =
  "vrrp2" | "vrrp3" | "hsrp" | "glbp" | "carp" | "anycast"

export interface FHRPGroupAssignment {
  id: string
  interface: {
    id: string
    name: string
    device: { id: string; name: string }
  } | null
  vm_interface: {
    id: string
    name: string
    vm: { id: string; name: string }
  } | null
  priority: number
  created_at: string
  updated_at: string
}

export interface FHRPGroup {
  id: string
  numid: number | null
  name: string
  protocol: FHRPProtocol
  protocol_display: string
  group_id: number
  auth_type: "" | "plaintext" | "md5"
  auth_type_display: string
  /** Whether an authentication key is stored (#383). The key itself is
   * never serialised - fetch it from `POST /api/fhrp-groups/{id}/reveal-psk/`. */
  auth_key_set: boolean
  virtual_ip: { id: string; ip_address: string } | null
  /** Anycast gateway: send IPv6 router advertisements, and how often. */
  nd_ra: boolean
  nd_ra_interval: number | null
  assignments: FHRPGroupAssignment[]
  assignment_count: number
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface FHRPGroupWritePayload {
  name?: string
  protocol: FHRPProtocol
  group_id: number
  auth_type?: "" | "plaintext" | "md5"
  /** Write-only: blank keeps the stored key, null clears it. */
  auth_key?: string | null
  virtual_ip_id?: string | null
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
  nd_ra?: boolean
  nd_ra_interval?: number | null
}

// ─── Contacts ────────────────────────────────────────────────────────────────

export interface ContactGroup {
  id: string
  numid: number | null
  name: string
  slug: string
  parent: { id: string; name: string; slug: string } | null
  description: string
  contact_count: number
  child_count: number
  created_at: string
  updated_at: string
}

export interface ContactGroupWritePayload {
  name: string
  slug?: string
  parent_id?: string | null
  description?: string
}

export interface ContactGroupOption {
  id: string
  name: string
  slug: string
}

export interface ContactRole {
  id: string
  numid: number | null
  name: string
  slug: string
  description: string
  assignment_count: number
  created_at: string
  updated_at: string
}

export interface ContactRoleWritePayload {
  name: string
  slug?: string
  description?: string
}

export interface ContactRoleOption {
  id: string
  name: string
  slug: string
}

/** A weekly opening schedule, keyed "0" (Mon) to "6" (Sun); a missing day is
 * closed. Each day holds a LIST of spans, so a schedule with a break
 * ("08:00-12:00, 13:00-17:00") is representable. Shared by contacts (#66) and
 * providers (#67). */
export type BusinessHours = Record<string, [string, string][]>

/** The read-only pair the API derives from a schedule. `open_now` is null when
 * no hours are recorded - "unknown" is not "closed". */
export interface BusinessHoursReads {
  business_hours: BusinessHours
  business_hours_tz: string
  business_hours_display: string
  open_now: boolean | null
}

export interface Contact extends BusinessHoursReads {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  name: string
  title: string
  phone: string
  email: string
  address: string
  link: string
  comments: string
  group: { id: string; name: string; slug: string } | null
  assignment_count: number
  /** The Danbyte account this contact is, if any: its name and email
   * follow the account and are read-only here. */
  user?: ContactUser | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

/** The account a contact is linked to. */
export interface ContactUser {
  id: number
  display_name: string
  avatar: UserAvatarInfo | null
}

export interface ContactMini {
  id: string
  name: string
  title: string
  email: string
  phone: string
  user?: ContactUser | null
  /** Somebody whose name the reader may not see; every other field is null. */
  hidden?: boolean
}

export interface ContactWritePayload {
  name: string
  title?: string
  phone?: string
  email?: string
  address?: string
  link?: string
  comments?: string
  group_id?: string | null
  business_hours?: BusinessHours
  business_hours_tz?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export type ContactPriority = "primary" | "secondary" | "tertiary" | "inactive"

export interface ContactAssignment {
  id: string
  contact: ContactMini
  role: { id: string; name: string; slug: string } | null
  object_type: string
  object_id: string
  priority: ContactPriority
  priority_display: string
  created_at: string
  updated_at: string
}

export interface ContactAssignmentWritePayload {
  /** One of the two: a contact, or a person whose linked contact the
   * server makes or reuses. */
  contact_id?: string
  user_id?: number
  role_id?: string | null
  object_type: string
  object_id: string
  priority: ContactPriority
}

export interface VLANBulkUpdateFields {
  site_id?: string | null
  zone_id?: string | null
  vrf_id?: string | null
  status_id?: string | null
  description?: string
  add_tag_ids?: number[]
  remove_tag_ids?: number[]
}

// ─── VRF + Route Target (full read+write) ────────────────────────────────

export interface RouteTarget {
  id: string
  numid: number | null
  name: string
  description: string
  import_vrf_count: number
  export_vrf_count: number
  /** Distinct VRFs importing or exporting this target. */
  vrf_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface RouteTargetMini {
  id: string
  name: string
}

export interface VRF {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  name: string
  rd: string
  color: string
  description: string
  /** Has no effect; not shown anywhere. */
  enforce_unique: boolean
  import_targets: RouteTargetMini[]
  export_targets: RouteTargetMini[]
  tags: Tag[]
  prefix_count: number
  ip_count: number
  vlan_count: number
  /** Detail only; 0 on list responses. */
  static_route_count: number
  bgp_session_count: number
  custom_fields: Record<string, unknown>
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface VRFWritePayload {
  name: string
  rd?: string
  color?: string
  description?: string
  import_target_ids?: string[]
  export_target_ids?: string[]
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export interface RouteTargetWritePayload {
  name: string
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Site (full read+write) ──────────────────────────────────────────────

export type SiteGatewayPolicy = "first" | "last" | "none"

export interface Site {
  id: string
  numid: number | null
  name: string
  /** Short name ("KBH") generated names use in place of the name; "" = unset. */
  code: string
  region: { id: string; name: string } | null
  /** Free-text postal address (labelled "Address" in the UI). `address` is a
   * read+write alias of the same value; `location` stays for compatibility. */
  location: string
  address: string
  latitude: string | null
  longitude: string | null
  /** Map marker color (#rrggbb) or "" for the theme default. */
  color: string
  /** Lucide icon name shown in the map pin, or "". */
  icon: string
  description: string
  /** IANA tz name (e.g. "Europe/Copenhagen"), or "" when unset. */
  time_zone: string
  gateway_policy: SiteGatewayPolicy
  /** The prefix new addresses here come from by default - a hint for staff at
   * this site, not a constraint. */
  default_prefix: { id: string; cidr: string } | null
  vrfs: { id: string; name: string; rd: string; color: string }[]
  tags: Tag[]
  prefix_count: number
  vlan_count: number
  device_count: number
  /** VMs whose own site is this one (a cluster's site isn't inherited). */
  vm_count: number
  /** Racks at the site (detail only; 0 on the list) - the Capacity tab
   * shows when it is above 0. */
  rack_count: number
  cabinet_count: number
  /** Locations in the site, every level of the tree. */
  location_count: number
  contact_count: number
  circuit_count: number
  document_count: number
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

/** One rack on a site's Capacity tab (#247), with the figures its own page
 * gives it. */
export interface SiteCapacityRack {
  id: string
  name: string
  role: { id: string; name: string; color: string } | null
  status: StatusMini | null
  u_height: number
  u_used: number
  /** Units in use, as a whole percentage; null for a 0U rack. */
  u_pct: number | null
  power: RackPower
  /** Heat load vs cooling capacity (#434). */
  cooling?: RackCooling
  ports: PortCountRow
  panel_ports: PortCountRow
  device_count: number
}

/** Racks' figures added up. `power.pdu_rating` / `power.no_supply`: how
 * many of the racks have only their PDUs' rating, or no supply figure. */
export interface SiteCapacityTotals {
  racks: number
  devices: number
  u_height: number
  u_used: number
  u_pct: number | null
  power: {
    available_w: number
    allocated_w: number
    maximum_w: number
    pdu_rating: number
    /** Racks whose supply figure is their power budget. */
    budget?: number
    no_supply: number
  }
  /** Heat load and cooling capacity added up (#434); `budget` / `no_supply`
   * count the racks with and without a cooling capacity. */
  cooling?: {
    available_w: number
    heat_allocated_w: number
    heat_maximum_w: number
    budget: number
    no_supply: number
    mismatched: number
  }
  ports: PortCountRow
  panel_ports: PortCountRow
}

/** One floor plan's card: the site's racks standing on it and a thumbnail -
 * its rack tiles only, in grid cells. */
export interface SiteCapacityPlan {
  id: string
  name: string
  /** Null for a site-wide floor plan. */
  location: { id: string; name: string } | null
  grid_width: number
  grid_height: number
  totals: SiteCapacityTotals
  racks: SiteCapacityRack[]
  tiles: {
    rack_id: string
    x: number
    y: number
    w: number
    h: number
    orientation: number
  }[]
}

/** `GET /api/sites/{id}/capacity/`: the floor plans and racks you may view.
 * `unplaced` is the racks on no floor plan at all; `totals` every rack of
 * the site you may view. */
export interface SiteCapacity {
  site: { id: string; name: string }
  count_virtual: boolean
  totals: SiteCapacityTotals
  floor_plans: SiteCapacityPlan[]
  unplaced: { totals: SiteCapacityTotals; racks: SiteCapacityRack[] }
}

export interface SiteWritePayload {
  name: string
  code?: string
  region_id?: string | null
  location?: string
  /** Alias of `location`; either may be sent. */
  address?: string
  time_zone?: string
  latitude?: string | null
  longitude?: string | null
  color?: string
  icon?: string
  description?: string
  gateway_policy?: SiteGatewayPolicy
  default_prefix_id?: string | null
  vrf_ids?: string[]
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Regions & Locations (org-tree nesting) ─────────────────────────────
export interface RegionOption {
  id: string
  name: string
  slug: string
}

export interface Region {
  id: string
  numid: number | null
  name: string
  slug: string
  parent: RegionOption | null
  description: string
  color: string
  boundary: GeoBoundary | null
  boundary_label: string
  site_count: number
  child_count: number
  created_at: string
  updated_at: string
}

export interface RegionWritePayload {
  name: string
  slug?: string
  parent_id?: string | null
  description?: string
  color?: string
  boundary?: GeoBoundary | null
  boundary_label?: string
}

export type LocationStatus =
  "active" | "planned" | "decommissioning" | "retired"

export interface LocationOption {
  id: string
  name: string
  slug: string
}

/** A location in a picker (`?picker=1`). */
export interface LocationPickerOption extends LocationOption {
  site_id: string
  parent_id: string | null
}

/** A location type - the editable catalog of what kind of place a
 * location is (Building, Floor, Manhole…). Nothing is seeded. */
export interface LocationType {
  id: string
  numid: number | null
  name: string
  slug: string
  /** #rrggbb or "" for none. */
  color: string
  /** Lucide icon name, or "". */
  icon: string
  description: string
  location_count: number
  created_at: string
  updated_at: string
}

/** How a location names its type (and `?picker=1` on /api/location-types/). */
export interface LocationTypeRef {
  id: string
  name: string
  color: string
  icon: string
}

export interface LocationTypeWritePayload {
  name: string
  slug?: string
  color?: string
  icon?: string
  description?: string
}

/** `/api/locations/?picker=1`: `color`/`icon` are what the location is
 * drawn with - its own, else its type's. */
export interface LocationPick extends LocationOption {
  code: string
  color: string
  icon: string
  location_type: LocationTypeRef | null
  site_id: string
  parent_id: string | null
}

export interface Location {
  id: string
  numid: number | null
  name: string
  slug: string
  /** Short code (A1, B2), or "". */
  code: string
  site: SiteOption | null
  parent: LocationOption | null
  location_type: LocationTypeRef | null
  status: StatusMini | null
  /** Badge color (#rrggbb) or "" for the default. */
  color: string
  /** Lucide icon name, or "". */
  icon: string
  description: string
  child_count: number
  device_count: number
  rack_count: number
  cabinet_count: number
  room_count: number
  document_count: number
  created_at: string
  updated_at: string
}

export interface LocationWritePayload {
  name: string
  slug?: string
  code?: string
  site_id: string
  parent_id?: string | null
  location_type_id?: string | null
  status_id?: string | null
  color?: string
  icon?: string
  description?: string
}

// ─── Rooms (Region → Site → Location → Room) ────────────────────────────────

/** How a device, rack or cabinet names its room. */
export interface RoomRef {
  id: string
  name: string
  code: string
  /** Badge color (#rrggbb) or "" for the default. */
  color: string
}

/** A `?picker=1` row. */
export interface RoomOption extends RoomRef {
  slug: string
  location_id: string
}

export interface Room {
  id: string
  numid: number | null
  name: string
  slug: string
  /** The number or code on the door, e.g. "210". */
  code: string
  location: { id: string; name: string; color: string; icon: string }
  site: { id: string; name: string }
  status: StatusMini | null
  color: string
  description: string
  device_count: number
  rack_count: number
  cabinet_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface RoomWritePayload {
  name: string
  slug?: string
  code?: string
  location_id: string
  status_id?: string | null
  color?: string
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Virtualization: cluster types / groups / clusters ──────────────────────

export interface ClusterType {
  id: string
  numid: number | null
  name: string
  slug: string
  description: string
  cluster_count: number
  created_at: string
  updated_at: string
}

export interface ClusterTypeWritePayload {
  name: string
  slug?: string
  description?: string
}

export interface ClusterGroup {
  id: string
  numid: number | null
  name: string
  slug: string
  description: string
  cluster_count: number
  created_at: string
  updated_at: string
}

export interface ClusterGroupWritePayload {
  name: string
  slug?: string
  description?: string
}

export type ClusterStatus =
  "active" | "planned" | "staging" | "offline" | "decommissioning"

export interface Cluster {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  name: string
  type: { id: string; name: string; slug: string }
  group: { id: string; name: string; slug: string } | null
  site: { id: string; name: string } | null
  /** Give VMs on this cluster its site when they have none of their own. */
  apply_site_to_vms: boolean
  status: StatusMini | null
  description: string
  vm_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface ClusterWritePayload {
  name: string
  type_id: string
  group_id?: string | null
  site_id?: string | null
  apply_site_to_vms?: boolean
  status_id?: string | null
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Virtual machine (full read+write) ───────────────────────────────────

export type VMStatus =
  "active" | "offline" | "planned" | "staged" | "decommissioning"

/** A vApp, resource pool or folder - how the hypervisor groups its VMs.
 * The hypervisor owns membership; a group an operator sets by hand is
 * never overwritten by a sync. */
export interface VirtualMachineGroup {
  id: string
  numid: number | null
  name: string
  kind: "vapp" | "pool" | "folder" | "other"
  kind_display: string
  cluster: { id: string; name: string; status: StatusMini | null }
  /** The cluster's site - a group has none of its own. */
  site: { id: string; name: string } | null
  description: string
  vm_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface VirtualMachineGroupWritePayload {
  name: string
  cluster_id: string
  kind?: VirtualMachineGroup["kind"]
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export interface VirtualMachine {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  name: string
  /** Built-in discovery never contacts it (#451). Read-only here - set with
   * POST /api/discovery/exempt/. */
  scan_exempt?: boolean
  /** This VM's own config-context data, merged last; null = none. */
  local_context_data?: Record<string, unknown> | null
  /** PRTG registration: follow policies, always, or never. */
  prtg_sync?: PrtgSync
  /** What PRTG polls instead of the primary address ("" = the primary). */
  prtg_host?: string
  /** On a save that changed the PRTG setting: what the plan made of it. */
  prtg_plan?: PrtgSavePlan | null
  cluster: { id: string; name: string; status: StatusMini | null }
  group: { id: string; name: string; kind: string } | null
  device: { id: string; name: string } | null
  site: SiteRegionMini | null
  role: {
    id: string
    name: string
    slug: string
    color: string
    icon: string
  } | null
  platform:
    | ({
        id: string
        name: string
        slug: string
        release_date?: string | null
        end_of_support?: string | null
        lifecycle_state?: LifecycleState
        /** The version operators want running (#395); "" = no target. */
        target_version?: string
        /** End-of-life data (#8); null while the feature is off. */
        eol?: EolInfo | null
      } & EffectiveOsDates)
    | null
  /** The platform's effective end of life (#436). */
  lifecycle_next?: LifecycleNext | null
  /** Open vulnerability records (#451), as on a device row. */
  vulnerabilities?: HostVulnerabilities | null
  vulnerability_summary?: HostVulnerabilitySummary | null
  /** The day of the newest update on it; null when nobody knows. */
  os_updated_on?: string | null
  status: StatusMini | null
  /** The software version running (#395). */
  software_version?: string
  /** The version it should run; null = no target. Read-only. */
  software_target?: SoftwareTarget | null
  /** Set when an integration filled software_version; read-only. */
  software_version_seen_at?: string | null
  /** Where software_version came from (#451); read-only, "" when blank. */
  software_version_source?: SoftwareVersionSource
  /** Hypervisor-reported runtime state - "running" | "stopped" | "suspended".
   * Null for a VM no sync tracks. Distinct from `status`, which is the
   * operator's lifecycle field: a VM can be Active and powered off. */
  power_state: string | null
  /** When that reading was taken; a stale power state shown as live misleads. */
  power_state_at: string | null
  /** Which virtualization source syncs this VM; null when nobody does. */
  synced_from: string | null
  synced_from_id: string | null
  /** Unresolved differences between Danbyte and the hypervisor. */
  drift_count: number
  vcpus: number | null
  memory_mb: number | null
  disk_gb: number | null
  disks: VirtualDisk[]
  /** Danbyte holds the intent: sync raises drift, never overwrites it,
   * never deletes the VM or prunes its NICs and disks. */
  intended?: boolean
  /** The Device this VM is (a virtual router), not its host. */
  represents_device?: { id: string; name: string } | null
  /** The hypervisor id to build it with; unique per cluster. */
  vmid?: number | null
  cpu_type?: string
  sockets?: number | null
  /** Template or cloud image; the runner interprets it. */
  image?: string
  /** Default storage for disks that name none. */
  storage?: string
  hypervisor_options?: Record<string, unknown>
  /** When the hypervisor stopped reporting this VM's guest; null if present. */
  missing_since?: string | null
  interface_count?: number
  disk_count?: number
  service_count?: number
  certificate_count?: number
  routing_count?: number
  /** Installed software rows (#436), list and detail - the Software tab. */
  install_count?: number
  /** Every address the VM uses - on it, on its interfaces, or its primary. */
  ip_count?: number
  /** Device profiles in order, with their assignment state. */
  device_profiles?: HostDeviceProfile[]
  primary_ip: { id: string; ip_address: string; dns_name: string } | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface VirtualDisk {
  id: string
  vm?: { id: string; name: string; status: StatusMini | null }
  key: string
  name: string
  size_gb: number | null
  storage: string
  controller: string
  disk_format: string
  created_disk: boolean
  description: string
}

export interface VirtualDiskWritePayload {
  vm_id: string
  key: string
  name?: string
  size_gb?: number | null
  storage?: string
  controller?: string
  disk_format?: string
  description?: string
}

export interface VirtNetwork {
  id: string
  name: string
  ext_key: string
  /** Proxmox SDN: the VNet's zone ("" for a bridge or port group). */
  sdn_zone?: string
  sdn_alias?: string
  sdn_tag?: number | null
  vlan: {
    id: string
    vlan_id: number
    name: string
    /** VLAN colour (own colour first, zone colour second, null = neither). */
    color: string | null
    /** The VLAN's status, for its pill on the rail. */
    status?: StatusMini | null
  } | null
  vswitch: string | null
  vswitch_name: string | null
  /** Routing context in force. `inherited` means it comes from the switch,
   * not from this network - the editor needs to tell those apart. */
  vrf: { id: string; name: string; inherited: boolean } | null
  vms: {
    id: string
    name: string
    /** The status's display name; `status_mini` has its color. */
    status: string | null
    status_mini?: StatusMini | null
    /** The role, whose color fills the VM's card. */
    role?: { id: string; name: string; color: string } | null
    iface?: string
  }[]
  /** Azure: what the network has there, its prefixes here, and how far it is. */
  facts?: {
    region?: string
    subscription_name?: string
    group?: string
    spaces?: string[]
    peers?: string[]
  }
  /** The name of the region whose code is in `facts`. */
  region_name?: string
  prefixes?: { id: string; cidr: string }[]
  state?: "" | "here" | "review" | "ignored" | "gone"
  last_seen_at: string | null
}

export interface VirtualSwitch {
  id: string
  name: string
  kind: string
  kind_display: string
  cluster: { id: string; name: string } | null
  uplinks: string
  uplink_interfaces: {
    id: string
    name: string
    device: { id: string; name: string }
  }[]
  mtu: number | null
  /** Default routing context for addresses on this switch's networks.
   * null = follow the sync source. */
  vrf: { id: string; name: string } | null
  created_switch: boolean
  description: string
  created_at: string
  updated_at: string
}

export interface VirtualMachineWritePayload {
  name: string
  prtg_sync?: PrtgSync
  prtg_host?: string
  cluster_id: string
  /** A VM group on the same cluster, or null for none. */
  group_id?: string | null
  device_id?: string | null
  site_id?: string | null
  role_id?: string | null
  platform_id?: string | null
  primary_ip_id?: string | null
  status_id?: string | null
  vcpus?: number | null
  memory_mb?: number | null
  disk_gb?: number | null
  intended?: boolean
  represents_device_id?: string | null
  vmid?: number | null
  cpu_type?: string
  sockets?: number | null
  image?: string
  storage?: string
  hypervisor_options?: Record<string, unknown>
  /** The software version running (#395). */
  software_version?: string
  local_context_data?: Record<string, unknown> | null
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── VM interfaces (full read+write) ─────────────────────────────────────

export interface VMInterface {
  id: string
  vm: { id: string; name: string; status: StatusMini | null }
  name: string
  /** "" = regular virtual NIC; bridge / loopback / tunnel are software
   * constructs with no meaningful MAC or link speed (#140). */
  kind: "" | "bridge" | "loopback" | "tunnel"
  /** The interface this one rides on (wg0 over eth0); same-VM, no loops. */
  parent: { id: string; name: string } | null
  /** Hypervisor slot (Proxmox netN); unique per VM. */
  index?: number | null
  model?: VMInterfaceModel
  /** SDN VNet or Linux bridge name. */
  bridge?: string
  firewall?: boolean | null
  enabled: boolean
  /** Sync must not record this NIC's guest-reported IPs (Docker bridge). */
  sync_ignore_ips: boolean
  /** The guest's own SNMP name for this NIC, when it differs. */
  snmp_name: string
  mac_address: string
  mtu: number | null
  speed: string
  vlan: VLANMini | null
  mode: "" | "access" | "tagged" | "tagged-all"
  mode_display: string
  tagged_vlans: VLANMini[]
  vrf: { id: string; name: string } | null
  description: string
  ip_addresses: { id: string; ip_address: string }[]
  /** The circuit end landing on this NIC (#432), when the caller may view
   * it. */
  circuit_termination?: {
    id: string
    side: CircuitTermSide
    circuit: { id: string; cid: string }
  } | null
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export type VMInterfaceModel =
  "" | "virtio" | "e1000" | "e1000e" | "vmxnet3" | "rtl8139"

export interface VMInterfaceWritePayload {
  vm_id: string
  name: string
  kind?: string
  index?: number | null
  model?: VMInterfaceModel
  bridge?: string
  firewall?: boolean | null
  parent_id?: string | null
  enabled?: boolean
  sync_ignore_ips?: boolean
  snmp_name?: string
  mac_address?: string
  mtu?: number | null
  speed?: string
  vlan_id?: string | null
  mode?: string
  tagged_vlan_ids?: string[]
  vrf_id?: string | null
  description?: string
  tag_ids?: number[]
}

// ─── Services (port/protocol exposed by a device or VM) ──────────────────

export type ServiceProtocol = "tcp" | "udp"

/** Ports per protocol - a service may answer on both (DNS is TCP 53 and UDP
 * 53). Empty/absent means the single `protocol` + `ports` pair applies. */
export type ProtocolPorts = Partial<Record<ServiceProtocol, number[]>>

/** A NAT / port-forward mapping - documentation, never pushed anywhere. */
/** One Zabbix server Danbyte reads from (#162). */
export interface ZabbixConnection {
  id: string
  name: string
  url: string
  /** Derived - the JSON-RPC endpoint Danbyte actually posts to. */
  api_url: string
  /** Whether an API token is stored. The value is never returned. */
  token_set: boolean
  verify_tls: boolean
  enabled: boolean
  /** Monitoring engine ids that read through this connection. */
  engines: string[]
  engine_names: { id: string; name: string }[]
  /** What the last Test learned. Empty until one has run. */
  version: string
  /** False below the supported floor, or before it has ever answered. */
  supported: boolean
  last_checked_at: string | null
  last_error: string
  /** Zabbix severity (0-5, keyed as a string) -> Danbyte status. */
  severity_map: Record<string, string>
  provision_mode: "off" | "review" | "auto"
  /** Which devices get a host: the ones with a Zabbix check, or every device
   * the provisioning rules match. */
  provision_scope: "checks" | "rules"
  prune_hosts: boolean
  prune_after_days: number
  /** Run the sync pass on a timer. Separate from provision_mode: when it runs
   * and what it does with what it finds are two decisions. */
  auto_sync: boolean
  sync_interval_minutes: number
  last_sync_at: string | null
  last_sync_summary: Record<string, unknown>
  /** Write the device's SNMP credentials into Zabbix as secret host macros.
   * Its own switch: creating a host is inventory, handing over a community
   * string is handing a credential to another system. */
  send_snmp_credentials: boolean
  /** Sending waits: the address or token changed (core/secret_routes.py). */
  logins_held: boolean
  /** Where they go, in words; said back to let them go again. */
  logins_to: string
  /** Mirror maintenance and outage windows as Zabbix maintenance periods. */
  sync_maintenance: boolean
  last_maintenance_sync_at: string | null
  /** The Zabbix server's IANA zone, for repeating periods' start times.
   * Blank: each event's own zone. */
  server_timezone: string
  /** Acknowledging an alert acknowledges the Zabbix problems behind it. */
  write_acknowledgements: boolean
  /** Record what Zabbix's inventory says, so a disagreement shows in the
   * device's drift inbox. Rides the host read the sync already makes. */
  read_inventory: boolean
  /** Read each linked host's open problems and reachability on its own
   * cadence, so the device page shows what Zabbix sees with or without a
   * Zabbix check and with provisioning off. On by default; read-only. */
  read_host_status: boolean
  status_interval_minutes: number
  last_status_sync_at: string | null
  /** Propose a device for every Zabbix host Danbyte has no device for. */
  adopt_hosts: boolean
  adopt_site: string | null
  adopt_role: string | null
  adopt_device_type: string | null
  adopt_names: {
    site: string | null
    role: string | null
    device_type: string | null
  }
  created_at: string
  updated_at: string
}

export interface ZabbixDefaults {
  severities: { value: string; label: string }[]
  default_map: Record<string, string>
  /** The statuses a severity can map onto, named and coloured by the tenant's
   * own catalog where it has an opinion. */
  statuses: {
    value: string
    label: string
    color: string
    text_color: string
  }[]
}

/** A rule saying what a kind of device carries in Zabbix - templates, and the
 * host groups it belongs in. Rules stack. */
/** Where an adopted Zabbix host lands, decided by its name, group or address.
 * First match wins in weight order; a rule sets only what it names. */
export interface ZabbixAdoptionRule {
  id: string
  connection: string
  scope: "name" | "group" | "ip"
  scope_display: string
  /** Glob by default, `regex:` for a regular expression, a CIDR for an
   * address rule. */
  pattern: string
  site: string
  site_name: string
  role: string | null
  role_name: string
  device_type: string | null
  device_type_name: string
  weight: number
  enabled: boolean
  created_at: string
  updated_at: string
}

export interface ZabbixProvisionRule {
  id: string
  connection: string
  scope: string
  scope_display: string
  object_id: string | null
  object_name: string
  templates: string[]
  /** Host groups. Empty means the device's site is used, as it always was. */
  groups: string[]
  /** Zabbix proxy the host is monitored through, by name. Empty = no opinion.
   * Does not stack: the most specific rule naming one wins, a site first. */
  proxy: string
  enabled: boolean
  created_at: string
  updated_at: string
}

/** Every template on the connected Zabbix server, for the rule picker.
 * `error` is set instead of failing the request when the server is
 * unreachable - a rule stays editable either way. */
/** Which devices a connection should keep hosts for, and where each has got
 * to. Scope is derived from the checks, so this is the only place it is
 * visible. */
export interface ZabbixScope {
  devices: {
    device: { id: string; name: string }
    site: string
    address: string
    hostid: string
    host_name: string
    matched_by: string
    created_here: boolean
    templates: string[]
    groups: string[]
    proxy: string
    pending: string[]
  }[]
}

export interface ZabbixServerTemplates {
  templates: { value: string; label: string }[]
  proxies: { value: string; label: string }[]
  error: string
}

export interface ZabbixProvisionScopes {
  scopes: { value: string; label: string; catalog: string }[]
}

export interface ZabbixTestResult {
  ok: boolean
  detail: string
  version: string
  hosts: number | null
}

/** A device paired with a Zabbix host. */
/** A Danbyte window as written into Zabbix, for one connection. */
export interface ZabbixMaintenance {
  id: string
  event: { id: string; name: string; kind: "maintenance" | "outage" } | null
  name: string
  maintenanceid: string
  starts_at: string
  ends_at: string
  host_count: number
  synced_at: string | null
  last_error: string
}

export interface ZabbixHostLink {
  id: string
  device: { id: string; name: string } | null
  hostid: string
  host_name: string
  /** link | address | serial | name | created */
  matched_by: string
  /** Danbyte made this host, so Danbyte may remove it. */
  created_here: boolean
  last_seen_at: string | null
  unwanted_since: string | null
}

/** One proposed write, waiting for a person. */
export interface ZabbixChange {
  id: string
  kind:
    | "create_host"
    | "update_host"
    | "link_template"
    | "ambiguous"
    | "prune_host"
    | "adopt_host"
  kind_display: string
  device: { id: string; name: string } | null
  detail: Record<string, unknown>
  ignored: boolean
  /** False for "needs a decision" - it has to be resolved by hand. */
  applicable: boolean
  created_at: string
}

/** What applying a batch of proposals did, and what Zabbix refused. */
export interface ZabbixApplyResult {
  applied: number
  failed: number
  errors?: { device: string; kind: string; detail: string }[]
}

export interface ZabbixSyncResult {
  scoped: number
  linked: number
  create: number
  update: number
  /** Linked hosts missing a template a rule asks for. */
  template: number
  ambiguous: number
  prune: number
  /** Zabbix hosts Danbyte has no device for, offered as devices. */
  adopt: number
  /** Devices the rules match that have no address, so cannot become a host. */
  no_address?: number
  applied?: number
  failed?: number
  /** What Zabbix said about the writes it refused - its refusals are usually
   * the answer ("both templates define icmpping"), not just noise. */
  errors?: { device: string; kind: string; detail: string }[]
}

export interface NATRule {
  id: string
  numid: number | null
  name: string
  kind: "dnat" | "snat" | "static" | "masquerade"
  kind_display: string
  protocol: "tcp" | "udp" | "tcp-udp" | "icmp" | "any"
  protocol_display: string
  device: { id: string; name: string } | null
  /** The address reached from outside. Null for masquerade. */
  external_ip: { id: string; ip_address: string; dns_name: string } | null
  /** A port or an inclusive range: "443", "8000-8100", or "". */
  external_ports: string
  internal_ip: { id: string; ip_address: string; dns_name: string } | null
  internal_ports: string
  /** Optional restriction on who the rule applies to. */
  source_ip: { id: string; ip_address: string; dns_name: string } | null
  source_prefix: { id: string; cidr: string } | null
  /** The egress port the rule applies on ("masquerade on mgmt0"). */
  out_interface: { id: string; name: string } | null
  status: StatusMini | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

// ─── Routing ────────────────────────────────────────────────────────────────

export type RoutingAction = "permit" | "deny"

interface RoutingCatalogBase {
  id: string
  numid: number | null
  name: string
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface PrefixListRule {
  id: string
  sequence: number
  action: RoutingAction
  prefix: string
  prefix_obj: PrefixMini | null
  ge: number | null
  le: number | null
  description: string
}

export interface PrefixList extends RoutingCatalogBase {
  family: "ipv4" | "ipv6"
  /** Empty on the list page; the detail carries them. */
  rules: PrefixListRule[]
  rule_count: number
}

export interface PrefixListMini {
  id: string
  name: string
  family: "ipv4" | "ipv6"
}

export interface Community extends RoutingCatalogBase {
  value: string
  kind: "standard" | "large" | "extended"
}

export interface CommunityMini {
  id: string
  name: string
  value: string
  kind: Community["kind"]
}

export interface CommunityListRule {
  id: string
  sequence: number
  action: RoutingAction
  communities: CommunityMini[]
  regex: string
  description: string
}

export interface CommunityList extends RoutingCatalogBase {
  kind: "standard" | "expanded" | "large" | "extended"
  rules: CommunityListRule[]
  rule_count: number
}

export interface ASPathListRule {
  id: string
  sequence: number
  action: RoutingAction
  regex: string
  description: string
}

export interface ASPathList extends RoutingCatalogBase {
  rules: ASPathListRule[]
  rule_count: number
}

export interface RoutingPolicyRule {
  id: string
  sequence: number
  action: RoutingAction
  description: string
  match_prefix_lists: PrefixListMini[]
  match_community_lists: { id: string; name: string; kind: string }[]
  match_as_path_lists: { id: string; name: string }[]
  match_next_hop: PrefixListMini | null
  /** `match rpki <state>`; blank = not matched. */
  match_rpki: RPKIState
  match_extra: Record<string, unknown>
  set_local_pref: number | null
  set_med: number | null
  set_weight: number | null
  set_origin: "" | "igp" | "egp" | "incomplete"
  set_next_hop: string
  set_as_path_prepend: string
  set_communities: CommunityMini[]
  set_communities_additive: boolean
  set_metric_type: 1 | 2 | null
  set_extra: Record<string, unknown>
  continue_seq: number | null
}

export interface RoutingPolicy extends RoutingCatalogBase {
  rules: RoutingPolicyRule[]
  rule_count: number
}

export type RPKIState = "" | "valid" | "invalid" | "notfound"

export interface RPKICacheMini {
  id: string
  name: string
  address: string
  port: number
  transport: "tcp" | "ssh"
  preference: number
}

export interface RPKICache extends RoutingCatalogBase {
  address: string
  port: number
  transport: "tcp" | "ssh"
  preference: number
  ssh_username: string
  ssh_host_key: string
  /** The SSH private key lives in the secret store; only whether one
   * exists is read. */
  ssh_private_key_set: boolean
  bgp_instance_count: number
}

export interface ROA {
  id: string
  numid: number | null
  prefix: string
  max_length: number
  origin_asn: ASNMini
  aggregate: { id: string; prefix: string } | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface RoutingKeychain extends RoutingCatalogBase {
  algorithm: "md5" | "sha1" | "sha256" | "hmac-sha-256"
  /** The key lives in the secret store; only whether one exists is read. */
  psk_set: boolean
}

export type AfiSafi =
  | "ipv4-unicast"
  | "ipv6-unicast"
  | "vpnv4-unicast"
  | "vpnv6-unicast"
  | "l2vpn-evpn"
  | "ipv4-labeled-unicast"

export type RemoteAsnMode = "asn" | "external" | "internal"
export type SendCommunity =
  "" | "none" | "standard" | "extended" | "both" | "large"

export interface ASNMini {
  id: string
  asn: number
}

/** The neighbour settings a session and a peer group share. Null on a
 * session means "as the group says"; on a group, the platform default. */
export interface BFDProfileMini {
  id: string
  name: string
  min_tx: number
  min_rx: number
  multiplier: number
}

export interface BFDProfile extends BFDProfileMini {
  numid: number | null
  echo: boolean
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

/** A multihomed server's LAG, seen from every leaf it lands on: the
 * interfaces are on different devices by design. Identified by a full ESI
 * (type 0) or an es-id plus a system MAC (type 3). */
export interface EthernetSegment {
  id: string
  numid: number | null
  name: string
  esi: string
  es_id: number | null
  sys_mac: string
  /** The default `es-df-pref`; a member may set its own. */
  df_preference: number | null
  interfaces: { id: string; name: string; device: DeviceMini }[]
  members: EthernetSegmentMember[]
  device_count: number
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

/** One port of a segment (`/api/routing/ethernet-segment-members/`). */
export interface EthernetSegmentMember {
  id: number
  interface: { id: string; name: string }
  device: { id: string; name: string }
  /** This port's own value; null = the segment's. */
  df_preference: number | null
  df_preference_effective: number | null
}

/** `mpls ldp` on one device. */
export interface LDPInstance {
  id: string
  numid: number | null
  device: DeviceMini
  site: { id: string; name: string } | null
  router_id: string
  /** Blank = the router ID. */
  transport_address: string
  label_allocation: "all" | "host-routes"
  interfaces: { id: string; name: string; device: DeviceMini }[]
  bfd: boolean
  bfd_profile: BFDProfileMini | null
  status: StatusMini | null
  description: string
  extra: Record<string, unknown>
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface BGPPeerKnobs {
  address_families: AfiSafi[]
  import_policy: { id: string; name: string } | null
  export_policy: { id: string; name: string } | null
  bfd: boolean | null
  bfd_profile: BFDProfileMini | null
  ebgp_multihop: number | null
  next_hop_self: boolean | null
  route_reflector_client: boolean | null
  send_community: SendCommunity
  keepalive: number | null
  hold_time: number | null
  keychain: { id: string; name: string; algorithm: string } | null
  default_originate: boolean | null
  /** `default-originate route-map <policy>`. */
  default_originate_policy: { id: string; name: string } | null
  maximum_prefix: number | null
  maximum_prefix_threshold: number | null
  maximum_prefix_restart: number | null
  maximum_prefix_warning_only: boolean | null
  allowas_in: number | null
  as_override: boolean | null
  remove_private_as: boolean | null
  soft_reconfiguration: boolean | null
  /** RFC 5549 - IPv4 routes over an IPv6 next hop. */
  capability_extended_nexthop: boolean | null
  /** GTSM hop count; null = off. */
  ttl_security_hops: number | null
  extra: Record<string, unknown>
}

export interface Redistribution {
  id: string
  source: "connected" | "static" | "bgp" | "ospf" | "isis" | "eigrp" | "kernel"
  policy: { id: string; name: string } | null
  metric: number | null
  /** IS-IS only; blank = the instance's own level / IPv4. */
  level: "" | "1" | "2" | "1-2"
  family: "" | "ipv4" | "ipv6"
  extra: Record<string, unknown>
}

export interface BGPAddressFamily {
  id: string
  afi_safi: AfiSafi
  afi_safi_display: string
  networks: string[]
  maximum_paths: number | null
  maximum_paths_ibgp: number | null
  /** EVPN only: leak the VRF's unicast routes into EVPN as type-5. */
  advertise_ipv4_unicast: boolean
  advertise_ipv6_unicast: boolean
  import_policy: { id: string; name: string } | null
  export_policy: { id: string; name: string } | null
  redistributions: Redistribution[]
  extra: Record<string, unknown>
}

/** A VM in a routing row - the box a route or instance runs on (#217). */
export interface VMMini {
  id: string
  name: string
}

export interface BGPInstance {
  id: string
  numid: number | null
  /** Exactly one of `device` / `virtual_machine` is set. */
  device: DeviceMini | null
  virtual_machine: VMMini | null
  site: { id: string; name: string } | null
  vrf: { id: string; name: string; rd: string; color: string } | null
  asn: ASNMini
  router_id: string
  cluster_id: string
  graceful_restart: boolean
  /** `distance bgp <ebgp> <ibgp> <local>` - all three or none. */
  distance_ebgp: number | null
  distance_ibgp: number | null
  distance_local: number | null
  bestpath_multipath_relax: boolean
  /** Per-VRF instance (MPLS L3VPN): the unicast routes leave for and
   * arrive from the VPN table. */
  vpn_export: boolean
  vpn_import: boolean
  /** "" | "auto" | a label number. */
  vpn_label_export: string
  /** An address, or "" for the platform default. */
  vpn_nexthop_export: string
  bfd: boolean
  bfd_profile: BFDProfileMini | null
  rpki_caches: RPKICacheMini[]
  address_families: BGPAddressFamily[]
  session_count: number
  status: StatusMini | null
  description: string
  extra: Record<string, unknown>
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface BGPInstanceMini {
  id: string
  device: DeviceMini | null
  virtual_machine: VMMini | null
  vrf: { id: string; name: string; rd: string; color: string } | null
  asn: ASNMini
}

export interface BGPPeerGroup extends RoutingCatalogBase, BGPPeerKnobs {
  remote_asn: number | null
  remote_asn_mode: RemoteAsnMode
  local_asn: ASNMini | null
  update_source: string
  /** One row per address family; `address_families` lists the active ones. */
  afs: BGPNeighborAF[]
  session_count: number
}

/** A neighbour family with every knob resolved. */
export interface BGPNeighborAFEffective {
  afi_safi: AfiSafi
  activate: boolean
  import_policy: { id: string; name: string } | null
  export_policy: { id: string; name: string } | null
  prefix_list_in: { id: string; name: string } | null
  prefix_list_out: { id: string; name: string } | null
  default_originate: boolean | null
  default_originate_policy: { id: string; name: string } | null
  next_hop_self: boolean | null
  route_reflector_client: boolean | null
  soft_reconfiguration: boolean | null
  as_override: boolean | null
  remove_private_as: boolean | null
  send_community: SendCommunity | null
  allowas_in: number | null
  maximum_prefix: number | null
  maximum_prefix_threshold: number | null
  maximum_prefix_restart: number | null
  maximum_prefix_warning_only: boolean | null
  extra: Record<string, unknown>
}

/** One address family of a session or a peer group
 * (`/api/routing/bgp-neighbor-afs/`). A null knob inherits. */
export interface BGPNeighborAF {
  id: string
  parent: { kind: "session" | "peer_group"; id: string; name: string }
  afi_safi: AfiSafi
  afi_safi_display: string
  activate: boolean
  import_policy: { id: string; name: string } | null
  export_policy: { id: string; name: string } | null
  prefix_list_in: { id: string; name: string } | null
  prefix_list_out: { id: string; name: string } | null
  default_originate: boolean | null
  default_originate_policy: { id: string; name: string } | null
  next_hop_self: boolean | null
  route_reflector_client: boolean | null
  soft_reconfiguration: boolean | null
  as_override: boolean | null
  remove_private_as: boolean | null
  send_community: "" | SendCommunity
  allowas_in: number | null
  maximum_prefix: number | null
  maximum_prefix_threshold: number | null
  maximum_prefix_restart: number | null
  maximum_prefix_warning_only: boolean | null
  extra: Record<string, unknown>
  /** What the box ends up with in this family (detail reads only). */
  effective: BGPNeighborAFEffective | null
}

export interface BGPPeerGroupMini {
  id: string
  name: string
  remote_asn: number | null
  remote_asn_mode: RemoteAsnMode
}

export interface BGPSessionEffective {
  address_families: AfiSafi[]
  import_policy: { id: string; name: string } | null
  export_policy: { id: string; name: string } | null
  bfd: boolean
  bfd_profile: BFDProfileMini | null
  ebgp_multihop: number | null
  next_hop_self: boolean | null
  route_reflector_client: boolean | null
  send_community: SendCommunity
  keepalive: number | null
  hold_time: number | null
  keychain: { id: string; name: string; algorithm: string } | null
  default_originate: boolean | null
  maximum_prefix: number | null
  maximum_prefix_threshold: number | null
  maximum_prefix_restart: number | null
  maximum_prefix_warning_only: boolean | null
  allowas_in: number | null
  as_override: boolean | null
  remove_private_as: boolean | null
  soft_reconfiguration: boolean | null
  default_originate_policy: { id: string; name: string } | null
  capability_extended_nexthop: boolean | null
  ttl_security_hops: number | null
  extra: Record<string, unknown>
  remote_asn_mode: RemoteAsnMode
  remote_asn: number | null
  local_asn: number
  update_source: string
  /** Derived from the two AS numbers - never set by hand. */
  kind: "ibgp" | "ebgp" | null
}

export interface BGPSession extends BGPPeerKnobs {
  id: string
  numid: number | null
  instance: BGPInstanceMini
  name: string
  peer_group: BGPPeerGroupMini | null
  remote_asn: number | null
  remote_asn_mode: "" | RemoteAsnMode
  local_asn: ASNMini | null
  local_address: { id: string; ip_address: string; dns_name: string } | null
  /** The far end: an address, or an interface for unnumbered peering. */
  remote_address: string
  interface: { id: string; name: string; device: DeviceMini } | null
  /** Unnumbered peering out of a VM's port. */
  vm_interface: { id: string; name: string; vm: VMMini } | null
  remote_address_obj: {
    id: string
    ip_address: string
    dns_name: string
  } | null
  peer_device: DeviceMini | null
  peer_session: {
    id: string
    device?: DeviceMini
    virtual_machine?: VMMini
  } | null
  effective: BGPSessionEffective
  /** The session's own address-family rows. */
  afs: BGPNeighborAF[]
  /** Every family it speaks, resolved (detail reads only). */
  effective_afs: BGPNeighborAFEffective[]
  status: StatusMini | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface OSPFArea extends RoutingCatalogBase {
  area_id: string
  kind: "normal" | "stub" | "totally-stub" | "nssa" | "totally-nssa"
  kind_display: string
  interface_count: number
}

export interface OSPFAreaMini {
  id: string
  name: string
  area_id: string
  kind: OSPFArea["kind"]
}

export interface OSPFInterface {
  id: string
  /** The device's port, or `vm_interface` on a VM-owned instance. */
  interface: { id: string; name: string; device: DeviceMini } | null
  vm_interface: { id: string; name: string; vm: VMMini } | null
  area: OSPFAreaMini
  cost: number | null
  network_type:
    "" | "broadcast" | "point-to-point" | "nbma" | "point-to-multipoint"
  /** Null = the instance's passive_by_default. */
  passive: boolean | null
  priority: number | null
  hello: number | null
  dead: number | null
  bfd: boolean
  bfd_profile: BFDProfileMini | null
  mtu_ignore: boolean
  authentication: "none" | "simple" | "md5" | "sha"
  keychain: { id: string; name: string; algorithm: string } | null
  extra: Record<string, unknown>
}

interface IGPInstanceBase {
  id: string
  numid: number | null
  device: DeviceMini | null
  virtual_machine: VMMini | null
  site: { id: string; name: string } | null
  vrf: { id: string; name: string; rd: string; color: string } | null
  bfd: boolean
  bfd_profile: BFDProfileMini | null
  redistributions: Redistribution[]
  interface_count: number
  status: StatusMini | null
  description: string
  extra: Record<string, unknown>
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface OSPFInstance extends IGPInstanceBase {
  process_id: string
  version: 2 | 3
  router_id: string
  reference_bandwidth: number | null
  passive_by_default: boolean
  default_originate: boolean
  interfaces: OSPFInterface[]
}

export interface ISISInterface {
  id: string
  /** The device's port, or `vm_interface` on a VM-owned instance. */
  interface: { id: string; name: string; device: DeviceMini } | null
  vm_interface: { id: string; name: string; vm: VMMini } | null
  families: ("ipv4" | "ipv6")[]
  level: "" | "1" | "2" | "1-2"
  metric: number | null
  metric_l2: number | null
  network_type: "" | "point-to-point" | "broadcast"
  passive: boolean | null
  hello_interval: number | null
  hello_multiplier: number | null
  bfd: boolean
  bfd_profile: BFDProfileMini | null
  authentication: "none" | "text" | "md5"
  keychain: { id: string; name: string; algorithm: string } | null
  extra: Record<string, unknown>
}

export interface ISISInstance extends IGPInstanceBase {
  process: string
  net: string
  router_id: string
  level: "1" | "2" | "1-2"
  metric_style: "wide" | "narrow" | "transition"
  authentication: "none" | "text" | "md5"
  keychain: { id: string; name: string; algorithm: string } | null
  /** Timers and LSP settings; null = the platform default. */
  lsp_gen_interval: number | null
  spf_interval: number | null
  lsp_mtu: number | null
  /** set-overload-bit on-startup, seconds; null = off. */
  overload_on_startup: number | null
  /** spf-delay-ietf: all five or none. */
  spf_init_delay: number | null
  spf_short_delay: number | null
  spf_long_delay: number | null
  spf_holddown: number | null
  spf_time_to_learn: number | null
  log_adjacency_changes: boolean
  /** default-information originate, per family. */
  default_originate_ipv4: "" | "on" | "always"
  default_originate_ipv6: "" | "on" | "always"
  interfaces: ISISInterface[]
}

/** The L2VPN as a VTEP membership carries it: enough to name the VNI. */
export interface L2VPNBrief {
  id: string
  name: string
  slug: string
  type: L2VPNType
  identifier: number | null
  vrf: { id: string; name: string; rd: string; color: string } | null
}

export interface VTEPMembership {
  id: string
  l2vpn: L2VPNBrief
  vlan: VLANMini | null
  /** The VLAN the render resolves for this leaf (own, else the site's). */
  resolved_vlan: VLANMini | null
  /** The leaf's vxlan netdev, when it is an interface row. */
  interface: { id: string; name: string; device: DeviceMini } | null
  rd: string
  ingress_replication: boolean
  mcast_group: string
  extra: Record<string, unknown>
}

export interface VTEP {
  id: string
  numid: number | null
  device: DeviceMini
  site: { id: string; name: string } | null
  source_interface: { id: string; name: string; device: DeviceMini } | null
  source_ip: { id: string; ip_address: string; dns_name: string } | null
  anycast_ip: { id: string; ip_address: string; dns_name: string } | null
  anycast_gateway_mac: string
  arp_suppression: boolean
  memberships: VTEPMembership[]
  status: StatusMini | null
  description: string
  extra: Record<string, unknown>
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface EIGRPInterface {
  id: string
  /** The device's port, or `vm_interface` on a VM-owned instance. */
  interface: { id: string; name: string; device: DeviceMini } | null
  vm_interface: { id: string; name: string; vm: VMMini } | null
  /** Null = the instance's passive_by_default. */
  passive: boolean | null
  bfd: boolean
  bfd_profile: BFDProfileMini | null
  hello_interval: number | null
  hold_time: number | null
  bandwidth_percent: number | null
  /** Null = the platform default (on). */
  split_horizon: boolean | null
  summary_addresses: string[]
  authentication: "none" | "md5" | "hmac-sha-256"
  keychain: { id: string; name: string; algorithm: string } | null
  extra: Record<string, unknown>
}

export interface EIGRPInstance extends IGPInstanceBase {
  asn: number
  /** Named mode when set. */
  name: string
  router_id: string
  /** "K1 K2 K3 K4 K5"; blank = platform default. */
  k_values: string
  variance: number | null
  maximum_paths: number | null
  passive_by_default: boolean
  stub: boolean
  interfaces: EIGRPInterface[]
}

export interface StaticRoute {
  id: string
  numid: number | null
  device: DeviceMini | null
  virtual_machine: VMMini | null
  site: { id: string; name: string } | null
  vrf: { id: string; name: string; rd: string; color: string } | null
  prefix: string
  prefix_obj: PrefixMini | null
  kind: "nexthop" | "interface" | "blackhole" | "reject"
  kind_display: string
  next_hop: string
  next_hop_interface: { id: string; name: string; device: DeviceMini } | null
  next_hop_vm_interface: { id: string; name: string; vm: VMMini } | null
  next_hop_vrf: { id: string; name: string; rd: string; color: string } | null
  /** Kernel table number for policy routing; null = main or the VRF's. */
  table: number | null
  distance: number | null
  metric: number | null
  tag: number | null
  bfd: boolean
  status: StatusMini | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

/** An `ip rule` on a device or VM (`/api/routing/ip-rules/`). */
export interface PolicyRule {
  id: string
  numid: number | null
  device: DeviceMini | null
  virtual_machine: VMMini | null
  site: { id: string; name: string } | null
  family: "ipv4" | "ipv6"
  priority: number
  action: "lookup" | "blackhole" | "unreachable" | "prohibit"
  action_display: string
  table: number | null
  vrf: { id: string; name: string; rd: string; color: string } | null
  from_prefix: string
  to_prefix: string
  iif: { id: string; name: string; device: DeviceMini } | null
  oif: { id: string; name: string; device: DeviceMini } | null
  vm_iif: { id: string; name: string; vm: VMMini } | null
  vm_oif: { id: string; name: string; vm: VMMini } | null
  fwmark: number | null
  invert: boolean
  status: StatusMini | null
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface Service {
  id: string
  numid: number | null
  name: string
  protocol: ServiceProtocol
  protocol_display: string
  ports: number[]
  protocol_ports?: ProtocolPorts
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  ip_address: { id: string; ip_address: string } | null
  /** Source of truth for whether this service is watched. */
  monitored: boolean
  /** Ports actually scheduled now. 0 with monitored=true → no target IP yet. */
  check_count: number
  /** What its checks found; null while nothing is scheduled for it. */
  check_state: {
    status: AddressState
    ports: {
      protocol: string
      port: number
      status: AddressState
      since: string | null
      last_checked: string | null
      latency_ms: number | null
    }[]
  } | null
  /** What answers on it. */
  software: { id: string; name: string; version: string }[]
  /** Where it came from and when a scan last saw its port. `closed`: the
   * last scan did not find the port open. */
  seen: {
    source: "manual" | "discovery"
    last_seen: string | null
    closed: boolean
  }
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface ServiceWritePayload {
  name: string
  protocol?: ServiceProtocol
  ports?: number[]
  protocol_ports?: ProtocolPorts
  device_id?: string | null
  virtual_machine_id?: string | null
  ip_address_id?: string | null
  monitored?: boolean
  description?: string
  tag_ids?: number[]
}

/** POST /api/services/{id}/monitor/ - spawns TCP/UDP checks per port. */
export interface ServiceMonitorResponse {
  monitored: number
  ip: string
}

// ─── Device-type service templates (materialise onto new devices) ─────────

export interface DeviceTypeService {
  id: string
  name: string
  protocol: ServiceProtocol
  protocol_display: string
  ports: number[]
  protocol_ports?: ProtocolPorts
  monitor: boolean
  description: string
  created_at: string
  updated_at: string
}

export interface DeviceTypeServiceWritePayload {
  device_type_id: string
  name: string
  protocol: ServiceProtocol
  ports: number[]
  protocol_ports?: ProtocolPorts
  monitor: boolean
  description: string
}

// ─── Sync a device to its device type's component templates ───────────────

export interface DeviceSyncDiffEntry {
  add: string[]
  extra: string[]
}

/** POST /api/devices/{id}/sync-from-type/ - dry-run when apply omitted. */
export interface DeviceSyncResponse {
  applied: boolean
  diff: Record<string, DeviceSyncDiffEntry>
  risk: { interfaces_with_ips: number }
  result?: {
    added: Record<string, number>
    removed: Record<string, number>
  }
}

// ─── Service templates (reusable service definitions) ────────────────────

export interface ServiceTemplate {
  id: string
  custom_fields: Record<string, unknown>
  numid: number | null
  name: string
  slug: string
  protocol: ServiceProtocol
  protocol_display: string
  ports: number[]
  protocol_ports?: ProtocolPorts
  /** The software behind the service (#436). */
  application?: { id: string; name: string } | null
  description: string
  service_count?: number
  created_at: string
  updated_at: string
}

export interface ServiceTemplateWritePayload {
  name: string
  protocol: ServiceProtocol
  ports: number[]
  protocol_ports?: ProtocolPorts
  application_id?: string | null
  description: string
}

// ─── Tenant (full read+write + switch) ───────────────────────────────────

/** `ground` is the tile it reads on, in light mode and dark. */
export interface TenantPicture {
  url: string
  ground: "light" | "dark"
}

export interface Tenant {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  name: string
  slug: string
  color: string
  picture?: TenantPicture | null
  description: string
  is_active: boolean
  /** A background run is deleting it: nobody can work in it. */
  deleting?: boolean
  /** By your rights in this tenant, not in the one you work in. */
  permissions?: ObjectPerms
  group: { id: string; name: string; slug: string } | null
  site_count: number
  prefix_count: number
  vlan_count: number
  ip_count: number
  created_at: string
  updated_at: string
}

export interface TenantPicker {
  id: string
  name: string
  slug: string
  color: string
  picture?: TenantPicture | null
  is_active: boolean
}

export interface TenantWritePayload {
  name: string
  slug: string
  color?: string
  description?: string
  is_active?: boolean
  group_id?: string | null
}

export interface TenantGroup {
  id: string
  name: string
  slug: string
  parent: { id: string; name: string; slug: string } | null
  description: string
  tenant_count: number
  child_count: number
  created_at: string
  updated_at: string
}

export interface TenantGroupWritePayload {
  name: string
  slug?: string
  parent_id?: string | null
  description?: string
}

export interface SiteBulkUpdateFields {
  gateway_policy?: SiteGatewayPolicy
  location?: string
  /** Map marker colour and icon (#183); "" clears. */
  color?: string
  icon?: string
  add_tag_ids?: number[]
  remove_tag_ids?: number[]
}

/** `POST /api/virtual-chassis/bulk-update/` - name and master stay
 * single-edit (#252). */
export interface VirtualChassisBulkUpdateFields {
  domain?: string
  description?: string
  add_tag_ids?: number[]
  remove_tag_ids?: number[]
}

// ─── Custom field definitions ──────────────────────────────────────────────

export type CustomFieldType =
  | "text"
  | "textarea"
  | "integer"
  | "decimal"
  | "boolean"
  | "date"
  | "url"
  | "select"
  | "multiselect"
  | "object"

export interface CustomField {
  id: string
  key: string
  label: string
  type: CustomFieldType
  /** Model slugs this field attaches to (see lib/custom-fields.ts). */
  applies_to: string[]
  /** Allowed options for select / multiselect. */
  choices: string[]
  /** Object fields: the reference-model slug the value points at. */
  related_model: string
  scope_rules: CustomFieldScopeRules
  required: boolean
  /** Value kept and searchable, but no card, table or form shows it. */
  hidden: boolean
  default: string
  description: string
  weight: number
  /** Optional section this field belongs to (CustomFieldGroup id), or null. */
  group: string | null
  /** Read-only group attributes, so sections render from the field list alone. */
  group_name: string | null
  group_weight: number | null
  group_collapsed: boolean | null
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface CustomFieldScopeRule {
  include?: string[]
  exclude?: string[]
}

export type CustomFieldScopeRules = Partial<
  Record<
    | "models"
    | "device_types"
    | "device_roles"
    | "tags"
    | "vlan_ranges"
    | "ip_ranges"
    | "prefix_ranges"
    | "name_patterns",
    CustomFieldScopeRule
  >
>

export interface CustomFieldWritePayload {
  related_model?: string
  key: string
  label: string
  type: CustomFieldType
  applies_to: string[]
  choices: string[]
  scope_rules?: CustomFieldScopeRules
  required: boolean
  hidden?: boolean
  default?: string
  description?: string
  weight?: number
  group?: string | null
}

export interface CustomFieldGroup {
  id: string
  name: string
  slug: string
  description: string
  weight: number
  collapsed: boolean
  field_count: number
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface CustomFieldGroupWritePayload {
  name: string
  slug?: string
  description?: string
  weight?: number
  collapsed?: boolean
}

// ─── Global search ───────────────────────────────────────────────────────

export interface SearchHit {
  /** Object-type slug, e.g. "device". */
  type: string
  type_label: string
  id: string
  title: string
  subtitle: string
  url: string
  score: number
  numid: number | null
  /** Display context: site, location, rack, role, device, VRF, … and a
   * status pill. Keys vary per type. */
  context: Record<string, string | SearchStatus>
}

export interface SearchStatus {
  name: string
  color: string
  text_color: string
}

export interface SearchResponse {
  q: string
  /** Ranked candidates the caller may view (capped server-side). */
  total: number
  hits: SearchHit[]
  facets: { types: { type: string; label: string; count: number }[] }
  /** Offset for the next page, or null on the last one. */
  next_cursor: number | null
  /** The canonical form of a MAC-shaped query (any notation), for the
   * palette's "Look up MAC …" row (#284). */
  mac?: string
}

// ─── Monitoring / check engine ─────────────────────────────────────────────

export type CheckKind =
  | "icmp"
  | "tcp"
  | "udp"
  | "http"
  | "snmp"
  | "ssh"
  | "telnet"
  | "exec"
  | "tls_cert"
export type CheckStatus =
  "up" | "down" | "degraded" | "unknown" | "stale" | "skipped"
export type ScheduleMode = "follow_global" | "custom_on" | "custom_off"

export interface CheckTemplate {
  id: string
  name: string
  slug: string
  kind: CheckKind
  params: Record<string, unknown>
  has_secrets: boolean
  usage_count: number
  /** The normal cadence - and the fallback when `interval_ms` is set but no
   * fast lane can run the check (lane down, older Outpost). */
  interval_seconds: number
  /** Fast lane: probe every this many milliseconds (200-59999); null = the
   * minute beat. Status changes are recorded at once, the rest once per
   * `record_every_seconds` as an aggregate. */
  interval_ms: number | null
  record_every_seconds: number
  timeout_ms: number
  retries: number
  rise: number
  fall: number
  degraded_enabled: boolean
  enabled: boolean
  created_at: string
  updated_at: string
}

/** A bare TLS endpoint (host:port + SNI) watched on a schedule, no device. */
export interface WatchedEndpoint {
  id: string
  host: string
  port: number
  server_name: string
  interval_seconds: number
  enabled: boolean
  allow_self_signed: boolean
  last_run_at: string | null
  last_status: "" | "up" | "degraded" | "down" | "unknown"
  last_detail: Record<string, unknown>
  last_certificate: string | null
  last_certificate_fingerprint: string | null
  last_certificate_subject_cn: string | null
  created_at: string
  updated_at: string
}

/** Who answered a check: the core's own workers, an Outpost, or a driver
 * such as Zabbix. `engine` is null for local - and for every row written
 * before attribution existed, which the UI reads as local. */
export type CheckSource = "local" | "outpost" | (string & {})

export interface EngineRef {
  id: string
  name: string
}

export interface CheckResultRow {
  id: number
  template: string | null
  template_name: string | null
  kind: CheckKind
  status: CheckStatus
  latency_ms: number | null
  detail: Record<string, unknown>
  timestamp: string
  engine: EngineRef | null
  source: CheckSource
}

export interface EffectiveCheckState {
  status: CheckStatus
  since: string | null
  last_checked: string | null
  last_latency_ms: number | null
  /** What the last run found. An externally-answered check carries its open
   * problems here, and which protocols that system cannot reach the host on. */
  last_detail?: ExternalDetail
  consecutive_success: number
  consecutive_fail: number
  next_run: string | null
  /** Flapping is a state: set by the sweep, cleared by an operator's
   * confirmation (or by itself when the tenant allows). */
  flapping_since: string | null
  flap_count: number
  flap_cleared_at: string | null
}

/** The parts of a check result an external monitoring system fills in. */
export interface ExternalDetail {
  zabbix_host?: string
  zabbix_url?: string
  hostid?: string
  problem_count?: number
  problems?: { name?: string; severity?: string }[]
  availability?: Record<string, { state: string; error?: string }>
  [key: string]: unknown
}

export interface EffectiveCheck {
  template_id: string
  template_name: string
  kind: CheckKind
  /** "policy" = configured on a Monitoring → Configuration policy, not per-IP. */
  source: "direct" | "inherited" | "policy"
  prefix_id: string | null
  /** Null for policy-sourced checks (no per-IP CheckAssignment). */
  assignment_id: string | null
  interval_seconds: number
  /** Set when the check runs on the fast lane. */
  interval_ms: number | null
  record_every_seconds: number
  degraded_enabled: boolean
  params: Record<string, unknown>
  enabled: boolean
  schedule_mode: ScheduleMode | null
  overrides: AssignmentOverrides
  template_defaults: { interval_seconds: number; rise: number; fall: number }
  state: EffectiveCheckState | null
}

export interface IpChecksResponse extends ExternalRollup {
  ip_id: string
  ip_address: string
  checks: EffectiveCheck[]
  /** How many of the address's checks are flagged as flapping. */
  flapping?: number
  /** Excluded from monitoring, and the availability reset - who and why. */
  monitoring?: IpMonitoringInfo
}

/** An address's exclusion and availability reset, from its own columns. */
export interface IpMonitoringInfo {
  excluded: boolean
  excluded_at: string | null
  excluded_by: string | null
  excluded_reason: string | null
  /** Availability counts from here; null = all history counts. */
  counts_from: string | null
  reset_at: string | null
  reset_by: string | null
  reset_reason: string | null
  /** The earliest day a reset may count from. */
  created_at: string
}

export interface CheckNowResult {
  template_id: string
  template_name: string
  kind: CheckKind
  source: string
  prefix_id: string | null
  status: CheckStatus
  latency_ms: number | null
  detail: Record<string, unknown>
}

export interface CheckNowResponse {
  ip_id: string
  ip_address: string
  count: number
  results: CheckNowResult[]
}

// ─── Monitoring - prefix rollup + bulk status ──────────────────────────────

export interface AssignmentOverrides {
  interval_seconds?: number
  rise?: number
  fall?: number
  degraded_enabled?: boolean
  params?: Record<string, unknown>
}

export interface PrefixCheckAssignment {
  id: string
  template: {
    id: string
    name: string
    kind: CheckKind
    interval_seconds: number
    rise: number
    fall: number
  }
  enabled: boolean
  apply_to_children: boolean
  schedule_mode: ScheduleMode
  overrides: AssignmentOverrides
  interval_seconds: number
  /** Seconds between two runs as they are; null: it doesn't run. */
  runs_every: number | null
  exclusions: string[]
}

export interface PrefixRollup {
  status: CheckStatus | null
  counts: Partial<Record<CheckStatus, number>>
  monitored_ips: number
  total_ips: number
  /** Checks flagged as flapping across the roll-up; absent at zero. */
  flapping?: number
}

export interface PrefixIpStatus extends ExternalRollup {
  id: string
  ip_address: string
  status: CheckStatus | null
  checks: number
  counts?: Partial<Record<CheckStatus, number>>
  /** Excluded from monitoring - shown, but not in the roll-up. */
  excluded?: boolean
}

/** A check's state, or why an address has none. */
export type AddressState =
  CheckStatus | "excluded" | "not_monitored" | "flapping"

/** One address of a prefix, device or VM with what its checks say. */
export interface MonitoredAddress extends ExternalRollup {
  id: string
  ip_address: string
  dns_name: string
  description: string
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  /** The worst of its checks. */
  status: AddressState
  excluded: boolean
  /** Of the check that decides the status. */
  since: string | null
  last_latency_ms: number | null
  last_checked: string | null
  /** By name, as in every other row. */
  checks: (Pick<
    CheckListRow,
    | "id"
    | "template"
    | "kind"
    | "status"
    | "last_latency_ms"
    | "last_checked"
    | "since"
  > & { last_detail: Record<string, unknown> })[]
  segments: StatusSegment[]
}

export interface MonitoredAddresses {
  /** Over every address, whatever the filter. One with two troubles is in
   * both. */
  counts: Partial<Record<AddressState, number>>
  total: number
  /** Matching the filter. */
  count: number
  page: number
  since: string
  until: string
  results: MonitoredAddress[]
}

/** What is wrong in a prefix, for the band over its table. */
export interface AddressProblems {
  /** The worst first, and of those the newest: five at most. */
  problems: {
    id: string
    ip_address: string
    name: string
    status: AddressState
    since: string | null
  }[]
  problem_count: number
  /** Addresses that have a check, how many of them are up, and all there are. */
  checked: number
  up: number
  total: number
  /** With no problem: when the last change was. */
  fine_since: string | null
  /** Per state, as over the table. */
  counts: Partial<Record<AddressState, number>>
  /** Asked for at a glance: why auto-discovery is on and can't run. */
  discovery?: { why: DiscoveryWhy; engine: string | null } | null
}

/** The squares over the table: each address of a small prefix, each /24 or
 * child prefix of a larger one, or none when neither fits. */
export type MonitoringBoard = AddressProblems &
  (
    | { kind: "none" }
    | {
        kind: "addresses"
        network: string
        size: number
        /** The recorded ones: place, id, status, name, since, and every state
         * it is counted under. */
        cells: [
          number,
          string,
          AddressState,
          string,
          string | null,
          AddressState[],
        ][]
      }
    | {
        kind: "blocks"
        cells: {
          cidr: string
          id: string | null
          status: AddressState | null
          counts: Partial<Record<AddressState, number>>
        }[]
      }
  )

/** A check that runs in a prefix and is not the prefix's own. */
export interface InheritedCheck {
  id: string
  template: { id: string; name: string; kind: CheckKind }
  /** Seconds between two runs; null: it doesn't run, or see `varies`. */
  runs_every: number | null
  interval_ms: number | null
  schedule_mode: ScheduleMode | null
  /** What differs between the addresses it is set on. */
  varies: ("interval" | "schedule")[]
  source: "prefix" | "policy" | "address"
  prefix: { id: string; cidr: string } | null
  addresses: number
  /** The one address it is set on. */
  address: string | null
}

/** Why a prefix can't be discovered. */
export interface DiscoveryWhy {
  code:
    | "off"
    | "no_addresses"
    | "too_large"
    | "denied"
    | "outpost_down"
    | "outpost_ssh"
    | "outpost_old"
    | "scheduler_down"
    | "job_off"
    | "job_switched"
    | "failing"
  at?: string | null
  length?: number
  limit?: number
  /** Whether the limit is a setting. IPv6 has a fixed one. */
  limit_is_set?: boolean
  /** Of the Outpost that is too old. */
  release?: string
  /** For what is mended on the server, and only to its administrators: the
   * command, and whether Settings can restart the services too. */
  restart?: string
  services?: boolean
}

/** When discovery sweeps a prefix next, or why it doesn't. */
export interface PrefixDiscovery {
  /** The server's clock, to count down on ours. */
  now: string
  /** The prefix's own switch. */
  on: boolean
  /** What has discovery on for it; null: nothing. */
  through: {
    by: "prefix" | "all" | "parent"
    id?: string
    cidr?: string
  } | null
  /** Discover now: why it can't, or that its Outpost has yet to come for it. */
  by_hand: {
    why: DiscoveryWhy | null
    asked: boolean
    /** When the Outpost comes, as far as that is known. */
    contact_at?: string | null
  }
  state: "off" | "blocked" | "running" | "waiting" | "planned"
  next_at: string | null
  why: DiscoveryWhy | null
  every_minutes: number
  /** The Outpost that scans it. */
  engine?: string
  last: {
    at: string
    took?: number
    hosts?: number
    responders?: number
    new?: number
    gone?: number
  } | null
}

export interface PrefixChecksResponse {
  prefix_id: string
  cidr: string
  /** Which engine monitors this prefix - an Outpost, or the built-in local. */
  engine: { id: string; name: string; is_local: boolean }
  /** Last time this prefix was ICMP-swept (ISO), or null. */
  last_discovered_at: string | null
  /** For checks that follow the tenant. */
  tenant_interval: number
  assignments: PrefixCheckAssignment[]
  inherited: InheritedCheck[]
  rollup: PrefixRollup
  ips: PrefixIpStatus[]
  truncated: boolean
}

// Device monitoring rolls up across the device's assigned IPs (a service's
// check lives on its IP, so service monitoring is included). Reuses the same
// rollup + per-IP grid shapes as prefixes.
export interface DeviceChecksResponse extends ExternalRollup {
  device_id: string
  name: string
  rollup: PrefixRollup
  ips: PrefixIpStatus[]
  truncated: boolean
}

/** What an external monitoring system said about a target, rolled up.
 *
 * One shape wherever it is shown. A list row and the target's own page
 * reading the same fields from the same server-side helper is what stops the
 * detail page quietly disagreeing with the list it was opened from. */
export interface ExternalRollup {
  /** Open problems an external monitoring system reports. Absent when none. */
  problems?: number
  /** The first few of them, name and Zabbix severity (0-5 as a string). */
  problem_names?: { name: string; severity: string }[]
  /** Protocols that system cannot reach the target on - "snmp", "agent". */
  unreachable?: string[]
  /** That system's own error per unreachable protocol. */
  unreachable_errors?: Record<string, string>
  /** Which system answered, and how to open the host there. */
  external?: { system: string; host: string; hostid: string; url: string }
  /** Checks flagged as flapping - a state, sticky until confirmed. Absent
   * at zero, so the pill renders only where there is something to say. */
  flapping?: number
}

export interface BulkStatusEntry extends ExternalRollup {
  status: CheckStatus | null
  checks?: number
  counts?: Partial<Record<CheckStatus, number>>
  monitored_ips?: number
  /** An address excluded from monitoring (IP rows only). */
  excluded?: boolean
  /** The checks behind a device's or VM's roll-up, worst first - only when
   * the request asked for `detail` (a detail page's monitoring bar). */
  items?: MonitoringCheckItem[]
}

/** One check behind a roll-up, for the monitoring bar's hover. */
export interface MonitoringCheckItem {
  id: string
  name: string
  kind: string
  ip_id: string
  address: string
  status: CheckStatus
  /** When it entered this state. */
  since: string | null
  /** The last run's error, when it was not up. */
  error?: string
}

/** An engine kind a driver registered - configured on its own page rather
 * than enrolled like an Outpost. */
export interface EngineKindInfo {
  kind: string
  label: string
  description: string
  configure_path: string
}

/** A tenant's own name and colour for one check state. */
export interface CheckStatusLabel {
  id: string
  name: string
  color: string
  text_color: string
}

export interface CheckStatusLabels {
  labels: Partial<Record<CheckStatus, CheckStatusLabel>>
}

export interface BulkStatusResponse {
  statuses: Record<string, BulkStatusEntry>
}

// ─── Monitoring - settings + global stats ──────────────────────────────────

export interface MonitoringSkipStatus {
  id: string
  name: string
  color: string
  text_color: string
}

export interface MonitoringSettings {
  /** Import interfaces SNMP reports as notPresent (pre-allocated ports). */
  snmp_import_not_present: boolean
  snmp_update_only: boolean
  snmp_skip_unrouted_vlans: boolean
  snmp_mac_from_fdb: boolean
  snmp_default_vrf: { id: string; name: string } | null
  snmp_default_vrf_id?: string | null
  /** Devices whose merged ARP tables feed switch-link suggestions. */
  arp_source_devices?: string[]
  arp_source_devices_detail?: { id: string; name: string }[]
  /** MAC tracking (#284): learned MACs listed per port before "+N more";
   * 0 = all (0-64). */
  mac_port_display_limit: number
  /** Certificate alerts: on, days of the warning and of critical, and after
   * how many days without seeing a certificate it counts as gone. */
  cert_expiry_alerts_enabled: boolean
  cert_expiry_warning_days: number
  cert_expiry_critical_days: number
  cert_binding_stale_days: number
  /** "Uplink above": more distinct learned MACs than this makes a port an
   * uplink; 0 turns the count rule off (0-4096). */
  mac_uplink_threshold: number
  /** An LLDP switch neighbour (not a phone) marks a port an uplink. */
  mac_uplink_lldp: boolean
  /** "Forget MACs unseen for" N days (1-365). */
  mac_retention_days: number
  /** "Poll devices every": scheduled SNMP polls from the core, in minutes;
   * 0 = off. One of 0, 15, 30, 60. */
  snmp_poll_interval_minutes: number
  global_enabled: boolean
  default_interval_seconds: number
  stale_after_scans: number
  stale_after_days: number
  skip_ip_statuses: string[]
  skip_ip_status_detail: MonitoringSkipStatus[]
  dns_sync_enabled: boolean
  /** Nameservers for PTR lookups, tried in order. Empty = the host's own. */
  dns_resolvers: string[]
  dns_clear_on_missing: boolean
  dns_preserve_if_alive: boolean
  renotify_enabled: boolean
  renotify_interval_minutes: number
  escalate_enabled: boolean
  escalate_after_minutes: number
  flap_threshold: number
  flap_window_minutes: number
  /** The list pages' Availability column window, unless a viewer picks. */
  availability_frame: AvailabilityFrame
  /** Off: a flapping state stays until an operator confirms the host is
   * fine. On: it clears itself after the settle time of quiet. */
  auto_clear_flapping: boolean
  auto_clear_flapping_after_minutes: number
  /** Sub-minute checks the fast lane runs for the tenant; 0 = none. Over
   * the cap they run on the minute beat at their fallback interval. */
  fast_lane_max_checks: number
  group_notifications: boolean
  group_threshold: number
  /** Root-cause alerting (#450): explain alerts behind a down upstream. */
  root_cause_enabled: boolean
  root_cause_hold_seconds: number
  root_cause_hold_mode: "smart" | "always"
  discovery_enabled: boolean
  discovery_min_prefix_length: number
  discovery_interval_minutes: number
  discovery_all_prefixes: boolean
  cleanup_enabled: boolean
  cleanup_after_days: number
  engine_offline_after_minutes: number
  flap_exclude_ip_statuses: string[]
  flap_exclude_ip_status_detail: MonitoringSkipStatus[]
  /** Tenant default monitoring engine (id) - null = the local built-in. */
  default_engine: string | null
  /** GitHub repo of the Outpost agent - powers the version dropdown. */
  outpost_repo_url: string
  outpost_repo_token_set: boolean
  updated_at: string
}

export interface MonitoringProfile {
  id: string
  name: string
  slug: string
  description: string
  enabled: boolean
  templates: string[]
  template_detail: { id: string; name: string; kind: CheckKind }[]
  created_at: string
  updated_at: string
}

// monitoring/policy_scopes.SCOPES, loosest first. The server is the registry;
// this mirrors it for the pickers.
export type MonitoringPolicyScope =
  | "global"
  | "region"
  | "site"
  | "vrf"
  | "platform"
  | "device_type"
  | "device_role"
  | "device"
  | "prefix"

export interface MonitoringPolicy {
  id: string
  scope: MonitoringPolicyScope
  vrf: string | null
  device_type: string | null
  device_role: string | null
  device: string | null
  prefix: string | null
  /** The site the policy is *about*. Not `site`: a field of that name is a
   * record's owning site everywhere else, and gets stamped automatically. */
  target_site: string | null
  region: string | null
  platform: string | null
  enabled: boolean
  inherit: boolean
  /** Tag slugs the device must carry - all of them. Empty matches any. */
  match_tags: string[]
  /** Glob the device name must match, e.g. "core-*". Empty matches any. */
  match_name: string
  /** Glob the address's interface name must match, e.g. "Gi0/0/*". Reads the
   * interface, not the device - an address bound to none never matches. */
  match_interface: string
  /** Glob at least one inventory item or installed module must match, by
   * name or part number, e.g. "*PSU*". Empty matches any. */
  match_hardware: string
  /** Which of the matched device's IPs the checks target. Honoured by every
   * scope that can name a device - site and region included. */
  target: "all" | "interfaces" | "primary" | "oob"
  /** Per-scope check frequency override, seconds. Null = global default. */
  interval_seconds: number | null
  profiles: string[]
  templates: string[]
  profile_detail: MonitoringProfile[]
  template_detail: { id: string; name: string; kind: CheckKind }[]
  created_at: string
  updated_at: string
}

export interface MonitoringDenySubnet {
  id: string
  vrf: string | null
  vrf_detail: { id: string; name: string; rd: string } | null
  cidr: string
  description: string
  created_at: string
  updated_at: string
}

/** A monitoring engine - the built-in `local` (core workers) or a remote
 * **Outpost** installed at a site. GET /api/monitoring/engines/. */
/** Time in which an engine could not look. */
export interface MonitoringGap {
  id: string
  starts_at: string
  /** Null while it lasts. */
  ends_at: string | null
  by_hand: boolean
  reason: string
  why: string
  created_by_name: string | null
}

export interface MonitoringEngine {
  id: string
  name: string
  slug: string
  description: string
  kind: string
  /** pull = Outpost dials out (HTTPS 443); ssh = Danbyte dials in (SSH 22). */
  transport: "pull" | "ssh"
  enabled: boolean
  token_set: boolean
  is_local: boolean
  poll_interval_seconds: number
  /** Self-update to the golden (default) release when the version differs. */
  auto_update: boolean
  /** This Outpost resolves PTR itself instead of the Danbyte server. */
  dns_resolve_locally: boolean
  /** Nameservers it asks; empty = the Outpost machine's own resolver. */
  dns_resolvers: string[]
  ssh_host: string
  ssh_port: number
  ssh_user: string
  ssh_host_key: string
  ssh_configured: boolean
  last_seen_at: string | null
  agent_version: string
  agent_hostname: string
  agent_ip: string
  /** What the agent said it can do in its last hello (read-only). `runtime`
   * (agent 0.10+) says whether it runs as root; absent = unknown. */
  agent_capabilities?: {
    discovery?: {
      kinds: string[]
      nmap: { version: string } | null
      nmap_reason: string
      protocol: number
    }
    runtime?: { root: boolean }
  }
  binding_count: number
  check_count: number
  created_at: string
  updated_at: string
}

export interface MonitoringEngineWritePayload {
  name: string
  description?: string
  transport?: "pull" | "ssh"
  enabled?: boolean
  poll_interval_seconds?: number
  ssh_host?: string
  ssh_port?: number
  ssh_user?: string
  ssh_host_key?: string
  ssh_credential?: { private_key?: string; password?: string }
}

/** One phase of the upgrade stage (scripts/upgrade/stage.sh). */
export interface UpgradeStep {
  name: string
  status: "ok" | "failed" | "skipped" | "running"
  /** Unix seconds. */
  started: number | null
  ended: number | null
  detail: string
}

/** How an upgrade ended. `code`: the new release runs ("new"), the previous
 * one runs again after a rollback ("restored"), nothing was changed
 * ("unchanged"), or the database could not be put back and Danbyte is
 * stopped ("restore_failed"). */
export interface UpgradeOutcome {
  code: "new" | "restored" | "unchanged" | "restore_failed"
  database: "migrated" | "unchanged" | "restored" | "restore_failed"
  services: "running" | "stopped" | "unhealthy"
  /** Id of the pre-upgrade backup, "" when it was skipped. */
  backup: string
}

/** GET /api/system/upgrade/status - progress of an in-flight upgrade. The
 * fields after `error` come from the upgrade stage (0.17 on); a status an
 * older upgrader wrote has none of them, unless it finished the upgrade to
 * 0.17 and the migrate bridge filled them in (`legacy`). */
export interface SystemUpgradeStatus {
  state: "idle" | "running" | "done" | "failed"
  step?: string
  pct?: number
  version_to?: string
  version_from?: string
  error?: string
  stage_api?: number
  /** Run by an upgrader from before 0.17; the bridge added the fields below. */
  legacy?: boolean
  kind?: "git" | "bundle"
  trigger?: "button" | "upload" | "auto" | "admin" | "installer" | "manual"
  attempt?: number
  /** It runs now. Not in the status of an older release. */
  active?: boolean
  /** Bytes, in the step "download". `retrying`: the connection was lost. */
  download?: { done: number; total: number; retrying?: boolean } | null
  /** Only a download can be cancelled. */
  can_cancel?: boolean
  cancelled?: boolean
  /** Unix seconds. */
  started_at?: number | null
  finished_at?: number | null
  steps?: UpgradeStep[]
  outcome?: UpgradeOutcome | null
  warnings?: string[]
  /** A failure before any service stopped: the timer tries again later. */
  retryable?: boolean
  /** The last lines the failing step printed. */
  error_tail?: string
  log?: string
}

/** GET /api/system/info - instant, network-free runtime + version facts. */
export interface SystemInfo {
  version: string
  commit: string
  tag: string
  git_install: boolean
  python: string
  django: string
  postgres: string
  redis: string
  platform: string
  /** "docker" or "systemd" - decides whether in-app upgrade can work. */
  deployment: string
  /** False in a container: self-upgrade is refused, use the compose commands. */
  self_upgrade_supported: boolean
  /** Applied migrations this process's code does not ship - a half-finished
   * upgrade (the DB is ahead; restart the app onto the new code). */
  migration_drift: string[]
  /** Migrations this code ships that the database has not run - new code on
   * an old schema (the DB is behind; run migrate). */
  pending_migrations: string[]
  /** Danbyte's own SBOM ships with this install: GET /api/system/sbom/. */
  sbom_available: boolean
}

/** GET /api/system/updates - current version + the release repo's versions. */
/** One operator step the running version needs after upgrading. */
export interface UpgradeNote {
  id: string
  version: string
  title: string
  body: string
  snippet: string
  docs: string
  page?: string
  page_label?: string
  /** Pages to go through one by one, and how many more there are. */
  links?: { page: string; label: string }[]
  more?: number
  platforms: string[]
  /** The combined root-steps card: the steps its one command covers, each
   * with its by-hand snippet. */
  parts?: UpgradeNote[]
}

export interface UpgradeNotes {
  version: string
  deployment: string
  pending: UpgradeNote[]
  done: string[]
}

export interface SystemUpdates {
  current: { version: string; commit: string }
  repo_url: string
  update_available: boolean
  /** The admin has hidden the top-bar "update available" badge. */
  badge_hidden?: boolean
  releases: {
    tag: string
    name: string
    body: string
    published_at: string | null
    prerelease: boolean
    has_binary: boolean
    is_current: boolean
    /** There is no way back to it. */
    is_older?: boolean
  }[]
  /** The newest one after the running release, or "". */
  newest?: string
  /** This server has no internet access. */
  disabled?: boolean
  error?: string
  /** No release list cached yet; a background refresh is on its way. */
  checking?: boolean
  /** When the cached list was fetched (ISO). */
  checked_at?: string | null
  /** Published security problems the running version has, worst first. */
  advisories?: DanbyteAdvisory[]
}

export interface DanbyteAdvisory {
  /** GHSA-… */
  id: string
  cve: string
  title: string
  severity: "" | "critical" | "high" | "medium" | "low"
  url: string
  published_at: string | null
  /** The release that fixes it, or "" when none is named. */
  fixed_in: string
}

/** Releases available in the configured Outpost repo (for the version dropdown). */
export interface OutpostAvailable {
  repo_url: string
  versions: {
    tag: string
    name: string
    has_binary: boolean
    imported?: boolean
  }[]
  error?: string
}

/** A stored Outpost build (the package store). GET /api/monitoring/outpost-releases/. */
export interface OutpostRelease {
  id: string
  version: string
  source: "file" | "git"
  git_url: string
  git_ref: string
  description: string
  is_default: boolean
  size_bytes: number
  has_artifact: boolean
  created_at: string
}

export interface MonitoringEngineStats {
  total_checks: number
  is_default: boolean
  by_status: Record<string, number>
  sites: { id: string; name: string }[]
  locations: { id: string; name: string }[]
  recent: {
    ip: string | null
    from_status: string
    to_status: string
    at: string
  }[]
}

export interface FlappingRow {
  state_id: string
  ip_id: string
  ip_address: string
  dns_name: string | null
  template_id: string | null
  template_name: string | null
  kind: CheckKind
  flap_count: number
  window_minutes: number
  flapping_since: string
  last_at: string
}

export interface CheckListRow {
  id: string
  target_ip: { id: string; ip_address: string; dns_name: string }
  template: { id: string; name: string }
  kind: CheckKind
  status: CheckStatus
  last_latency_ms: number | null
  last_checked: string | null
  since: string | null
  consecutive_fail: number
  /** Who runs it - the executor, not the binding. */
  source: CheckSource
  engine: EngineRef | null
  /** Set while the check is flagged as flapping - sticky until confirmed. */
  flapping_since: string | null
  flap_count: number
  /** Set when the check runs on the fast lane. */
  interval_ms: number | null
  /** Parked because its address is excluded from monitoring. */
  excluded?: boolean
  device: { id: string; name: string } | null
  /** The address's own site, else its prefix's, else its device's. */
  site: { id: string; name: string } | null
  prefix: { id: string; cidr: string } | null
  /** Present when the list was asked for `?strip=<days>`. */
  segments?: StatusSegment[]
  /** Present when the list was asked for `?with=figures`. */
  figures?: CheckFigures
  /** The check's usual latency: the median of its hourly p50 over a week. */
  baseline_ms?: number | null
}

/** What a window of rollups says about one check or a group of them.
 * Percentages are 0-100; `availability` is null when nothing was measured. */
export interface CheckFigures {
  availability: number | null
  /** Measured time over all time in the window. */
  coverage: number | null
  up_s: number
  down_s: number
  unmeasured_s: number
  incidents: number
  mttr_s: number | null
  samples: number
  spikes: number
  p50: number | null
  p95: number | null
  p99: number | null
  max: number | null
}

export interface FiguresWindow {
  since: string
  until: string
  /** Daily points (a days window) or hourly (an hours window). */
  daily: boolean
}

export interface CheckDetail extends CheckListRow {
  template_kind: string
  window: FiguresWindow
  figures: CheckFigures
  series: (CheckFigures & { t: string })[]
  baseline_ms: number | null
  spike_threshold_ms: number | null
}

export type ExploreDimension =
  | "site"
  | "role"
  | "device_type"
  | "platform"
  | "device"
  | "prefix"
  | "vrf"
  | "template"
  | "kind"

export interface ExploreRow extends CheckFigures {
  /** The group's id (or kind); null for checks with no value, e.g. no site. */
  key: string | null
  name: string | null
  color: string | null
  checks: number
  /** Latency per check kind - never averaged across kinds. */
  latency: {
    kind: string
    samples: number
    p50: number | null
    p95: number | null
    spikes: number
  }[]
}

export interface ExploreResponse {
  group_by: ExploreDimension
  window: FiguresWindow
  rows: ExploreRow[]
}

export interface LatencyOffender extends CheckListRow {
  figures: CheckFigures
  baseline_ms: number | null
  /** Window p95 over the baseline; 1.0 is normal. */
  ratio: number | null
}

export interface LatencyPageResponse {
  window: FiguresWindow
  kinds: {
    kind: string
    samples: number
    p50: number | null
    p95: number | null
    p99: number | null
    max: number | null
    spikes: number
  }[]
  kind: string | null
  series: (CheckFigures & { t: string })[]
  slowest: LatencyOffender[]
  spikiest: LatencyOffender[]
}

export interface CheckListResponse {
  count: number
  page: number
  page_size: number
  /** Per status before any filter - the quick tabs and the dashboard donut. */
  status_counts: Partial<Record<CheckStatus | "all", number>>
  source_counts: Partial<Record<CheckSource, number>>
  /** Checks flagged as flapping under every filter but `flapping` itself. */
  flapping_count: number
  facets: Partial<
    Record<TransitionFacet | "status" | "flapping" | "excluded", FacetBucket[]>
  >
  /** The strip window, when `?strip=` was asked for. */
  since?: string
  until?: string
  results: CheckListRow[]
}

export interface MonitoringSeriesPoint {
  t: string
  up: number
  degraded: number
  down: number
}

/** The results-chart windows the stats endpoint offers. 720 h is the
 * result-retention ceiling - older rows are pruned. */
export type StatsHours = 24 | 168 | 720

/** One check kind's latency over a window, per bucket. */
export interface LatencyByKind {
  kind: string
  samples: number
  series: { t: string; p50: number | null; p95: number | null }[]
}

export interface MonitoringStats {
  by_status: Partial<Record<CheckStatus, number>>
  by_kind: Partial<Record<CheckKind, number>>
  total_checks: number
  monitored_ips: number
  templates: number
  channels: number
  series: MonitoringSeriesPoint[]
  series_hours: StatsHours
  series_bucket: "hour" | "day"
  /** Up over up-plus-down across the window's results; null with none. */
  availability_pct: number | null
  /** The estate's p50/p95 latency per bucket over the window. */
  latency_series: { t: string; p50: number | null; p95: number | null }[]
  /** The same per check kind, the busiest kind first. */
  latency_by_kind: LatencyByKind[]
  /** Alerts opened against resolved, per day. */
  alerts_series: { t: string; opened: number; resolved: number }[]
  /** Sub-minute checks in view, and the lane's own pulse. */
  fast_lane: {
    fast_checks: number
    alive: boolean
    checks: number
    probes_per_s: number
  }
  recent_transitions: Array<{
    id: number
    target_ip: { id: string; ip_address: string } | null
    template: string | null
    template_name: string | null
    kind: CheckKind
    from_status: CheckStatus
    to_status: CheckStatus
    at: string
    detail: Record<string, unknown>
    engine: EngineRef | null
    source: CheckSource
  }>
}

/** What Zabbix says about one of a device's hosts - `/api/zabbix/host-status/`.
 * Beside Danbyte's status, never folded into it unless a Zabbix check exists. */
export interface ZabbixHostStatus {
  connection: {
    id: string
    name: string
    url: string
    read_host_status: boolean
  }
  host: { hostid: string; name: string }
  link: { matched_by: string; created_here: boolean }
  status: {
    problems: {
      name: string
      severity: string
      since: string | null
      eventid: string
    }[]
    problem_count: number
    worst_severity: string
    /** The worst open problem through the connection's severity map; `up`
     * when read and clean; null until the first read. */
    worst_status: CheckStatus | null
    availability: Record<string, { state: string; error?: string }>
    maintenance: boolean
    disabled: boolean
    polled_at: string | null
  }
}

// ─── Status history ──────────────────────────────────────────────────────
//
// The transition log read back: filtered by anything an address is, with the
// facet counts and the bucketed series that feed a rail and a chart in the
// same answer. Timelines are the same log as `{start, end, status}` runs.

/** A run of one status over `[start, end)`. */
export interface StatusSegment {
  start: string
  end: string
  status: CheckStatus
  /** Why it is not counted: before an availability reset, while the address
   * was excluded from monitoring, or when nobody could look (`why`). */
  note?: "not_counted" | "excluded" | "away"
  why?: string
}

export interface TransitionRow {
  id: number
  at: string
  kind: CheckKind
  from_status: CheckStatus
  to_status: CheckStatus
  detail: Record<string, unknown>
  template: { id: string; name: string } | null
  target_ip: { id: string; ip_address: string; dns_name: string } | null
  device: { id: string; name: string } | null
  site: { id: string; name: string } | null
  source: CheckSource
  engine: EngineRef | null
  /** The check behind it is flagged as flapping right now. */
  flapping: boolean
}

export interface FacetBucket {
  value: string
  label: string
  count: number
}

export type TransitionFacet =
  | "to_status"
  | "from_status"
  | "kind"
  | "source"
  | "site"
  | "device_type"
  | "role"
  | "platform"
  | "template"
  | "engine"

/** Counts per bucket per status the change went *to*. */
export type TransitionSeriesPoint = { t: string } & Partial<
  Record<CheckStatus, number>
>

/** One cell of the when-things-break heatmap; `dow` 0 = Monday, in the
 * viewer's timezone. */
export interface HeatCell {
  dow: number
  hour: number
  n: number
}

export interface TopChanger {
  ip_id: string
  ip_address: string
  dns_name: string | null
  template_id: string | null
  template_name: string
  changes: number
  /** Of which went to a bad state. */
  bad: number
}

export interface TransitionsResponse {
  count: number
  page: number
  page_size: number
  since: string
  until: string
  bucket: "hour" | "day"
  facets: Partial<Record<TransitionFacet, FacetBucket[]>>
  series: TransitionSeriesPoint[]
  heatmap: HeatCell[]
  top: TopChanger[]
  results: TransitionRow[]
}

/** The query keys `/api/monitoring/transitions/` understands. Lists are
 * comma-separated and mean any-of; `tag` means every tag named. */
export interface TransitionFilters {
  days?: number
  /** Wins over `days`; an hour up to a year. */
  hours?: number
  since?: string
  until?: string
  to_status?: string
  from_status?: string
  kind?: string
  template?: string
  source?: string
  engine?: string
  ip?: string
  site?: string
  region?: string
  device?: string
  device_type?: string
  role?: string
  platform?: string
  prefix?: string
  vrf?: string
  vlan?: string
  port?: string
  tag?: string
  search?: string
  /** `1` = only the changes behind checks flagged as flapping right now. */
  flapping?: string
  /** One cell of the viewer's week: weekday (0 = Monday) and hour. */
  dow?: string
  hour?: string
  ordering?: "at" | "-at" | "ip" | "-ip"
  page?: number
  page_size?: number
}

export function transitionsQuery(f: TransitionFilters): string {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) {
    if (v === undefined || v === null || v === "") continue
    p.set(k, String(v))
  }
  const qs = p.toString()
  return qs ? `?${qs}` : ""
}

/** The window's figures from a run of segments - the same arithmetic as
 * the uptime report. `uptime_pct` is null when nothing was measured. */
export interface WindowSummary {
  uptime_pct: number | null
  incidents: number
  down_seconds: number
  mttr_seconds: number | null
}

export interface TimelineCheck extends WindowSummary {
  state_id: string
  target_ip: { id: string; ip_address: string }
  template_id: string
  template_name: string | null
  kind: CheckKind
  source: CheckSource
  segments: StatusSegment[]
}

/** One calendar day of availability (the viewer's timezone). `uptime_pct`
 * is null when nothing was measured that day. */
export interface DayAvailability {
  date: string
  uptime_pct: number | null
  up_s: number
  down_s: number
  incidents: number
}

export interface IpTimeline {
  since: string
  until: string
  rollup: StatusSegment[]
  checks: TimelineCheck[]
  summary: WindowSummary
  days: DayAvailability[]
  /** Where an availability reset cuts the window, if it does. */
  counts_from?: string | null
}

/** A bucket of latency for one check: sample-weighted average with the
 * bucket's min/max band and loss. */
export interface LatencyPoint {
  t: string
  avg: number | null
  min: number | null
  max: number | null
  loss: number
  samples: number
}

export interface LatencyResponse {
  since: string
  until: string
  bucket_seconds: number
  points: LatencyPoint[]
}

export interface DeviceTimeline extends IpTimeline {
  ips: ({
    id: string
    ip_address: string
    rollup: StatusSegment[]
  } & WindowSummary)[]
}

export interface TimelineBatch {
  since: string
  until: string
  segments: Record<string, StatusSegment[]>
}

// ─── Certificates ────────────────────────────────────────────────────────
//
// X.509 certificates, the endpoints that served them, and the assignments that
// declare which object should present which certificate (the source of truth a
// drift check compares against). A certificate's intrinsic facts
// (subject/issuer/serial/fingerprint/validity/key) are read-only - they are
// properties of the exact DER bytes - and the field names mirror
// CertificateSerializer / CertificateBindingSerializer / the assignment
// serializer exactly. Only `name`/`notes` are writable (PATCH), and a
// certificate is authored solely by uploading a public PEM (never a key).

export type PublicKeyAlgorithm =
  "rsa" | "ec" | "ed25519" | "ed448" | "dsa" | "unknown"

/** How the row came to exist: seen on the wire, uploaded by an operator, or
 * both (an uploaded cert later observed being served - one row, by fingerprint). */
export type CertificateOrigin = "observed" | "uploaded" | "both"

export interface Certificate {
  id: string
  fingerprint_sha256: string
  subject: string
  subject_cn: string
  issuer: string
  issuer_cn: string
  serial: string
  san_dns: string[]
  san_ip: string[]
  not_before: string
  not_after: string
  /** Derived at read time - a stale row can't report itself healthy. */
  is_expired: boolean
  /** Derived at read time; negative once expired. Sort key for urgency. */
  days_until_expiry: number
  public_key_algorithm: PublicKeyAlgorithm
  public_key_bits: number | null
  signature_algorithm: string
  self_signed: boolean
  /** basicConstraints CA:TRUE - this cert may sign other certs. */
  is_ca: boolean
  /** RFC 5280 Subject Key Identifier (hex) - a CA's identity for chaining. */
  subject_key_id: string
  /** RFC 5280 Authority Key Identifier (hex) - points at the issuer's SKI. */
  authority_key_id: string
  /** The resolved parent CA cert in this tenant's inventory, or null (root/unknown). */
  issuer_certificate: string | null
  /** The parent CA's subject CN, for "issued by <CA>" without a lookup. */
  issuer_certificate_subject_cn: string | null
  last_seen: string | null
  /** Endpoints on record as having served this cert - the blast radius. */
  binding_count: number
  /** Objects declared to present this cert (the source-of-truth intent). */
  assignment_count: number
  /** Derived from the flags below; how the row came to exist. */
  origin: CertificateOrigin
  /** Seen on the wire at least once. */
  observed: boolean
  /** Authored by an operator (a public PEM was uploaded). */
  uploaded: boolean
  /** The stored **public** PEM - present only for uploaded rows, else "". */
  pem: string
  /** Operator-authored label; editable. */
  name: string
  /** Operator-authored notes; editable. */
  notes: string
  created_at: string
  updated_at: string
}

/** Declares that an object (device / VM / IP / …) should present a certificate.
 * A generic `(object_type, object_id)` target, like ContactAssignment. */
export interface CertificateAssignment {
  id: string
  certificate: string
  certificate_subject_cn: string | null
  certificate_fingerprint: string | null
  certificate_not_after: string | null
  /** `app.model` label, e.g. `api.device`, `api.ipaddress`, `api.virtualmachine`. */
  object_type: string
  object_id: string
  /** Server-resolved human label for the target (IP address, device name). */
  object_label: string
  /** Human type name, e.g. "Ip Address", "Device". */
  object_type_label: string
  /** Short disambiguator: an IP's VRF ("Global"), a device/VM's site. */
  object_context: string
  notes: string
  created_at: string
  updated_at: string
}

export type CertKeySpec =
  "rsa-2048" | "rsa-3072" | "rsa-4096" | "ec-p256" | "ec-p384" | "ed25519"
export type CertRequestStatus = "generated" | "issued" | "cancelled"

/** A certificate signing request Danbyte generated (key held in the secret store). */
export interface CertificateRequest {
  id: string
  common_name: string
  organization: string
  organizational_unit: string
  country: string
  state: string
  locality: string
  san_dns: string[]
  san_ip: string[]
  key_spec: CertKeySpec
  key_spec_display: string
  status: CertRequestStatus
  status_display: string
  /** Public CSR PEM (safe to store/download). The private key is never here. */
  csr_pem: string
  issued_certificate: string | null
  issued_certificate_subject_cn: string | null
  created_by_name: string | null
  notes: string
  created_at: string
  updated_at: string
}

/** Create response - carries the private key ONCE (never returned again). */
export interface CertificateRequestCreated extends CertificateRequest {
  private_key: string
}

/** DNS-01 auto-publish backend for an issuer. "" = manual (operator publishes). */
export type DnsProvider = "" | "rfc2136" | "gss-tsig"

/** An external CA connector (ACME directory). Secrets are write-only. */
export interface Issuer {
  id: string
  name: string
  kind: "acme"
  enabled: boolean
  directory_url: string
  contact_email: string
  eab_kid: string
  eab_hmac_set: boolean
  verify_tls: boolean
  /** PEM of the private CA's root(s), trusted on top of the server's store. */
  ca_certificate: string
  /** What is stored in `ca_certificate`, one entry per certificate. */
  ca_certificate_info: IssuerCaCertificate[]
  dns_provider: DnsProvider
  dns_settings: Record<string, string | number>
  tsig_secret_set: boolean
  account_registered: boolean
  created_at: string
  updated_at: string
}

export interface IssuerCaCertificate {
  subject: string
  subject_cn: string
  issuer: string
  not_after: string
  days_left: number
  fingerprint_sha256: string
  self_signed: boolean
}

export type AcmeOrderStatus =
  "pending" | "ready" | "processing" | "valid" | "invalid" | "errored"

/** One challenge record the order must satisfy (DNS-01 TXT or HTTP-01 token). */
export interface AcmeChallenge {
  identifier: string
  type: "dns-01" | "http-01"
  status: string
  record_name?: string
  record_value?: string
  token?: string
  path?: string
  content?: string
}

/** An ACME issuance order fulfilling a certificate request against an issuer. */
export interface AcmeOrder {
  id: string
  issuer: string
  issuer_name: string
  request: string | null
  request_common_name: string | null
  status: AcmeOrderStatus
  status_display: string
  challenge_type: "dns-01" | "http-01"
  identifiers: string[]
  challenges: AcmeChallenge[]
  error: string
  issued_certificate: string | null
  issued_certificate_subject_cn: string | null
  created_at: string
  updated_at: string
}

/** A printable label template - Jinja2 HTML + QR, sized in mm (#9). */
export interface LabelTemplate {
  id: string
  name: string
  object_type: string
  object_type_label: string
  description: string
  width_mm: number
  height_mm: number
  margin_mm: number
  template_html: string
  css: string
  qr_enabled: boolean
  qr_content: string
  qr_size_mm: number
  is_default: boolean
  /** Optional targeting: empty = applies to every object of the type. */
  device_type_ids: string[]
  role_ids: string[]
  device_types_detail: { id: string; name: string }[]
  roles_detail: { id: string; name: string }[]
  /** Local to this site under enhanced site separation; null = global. */
  owning_site?: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

/** Token reference for the label editor (`/label-templates/fields/`). */
export interface LabelFields {
  object: string
  tokens: string[]
  special: string[]
}

/** One rendered label from the print/preview endpoints. */
export interface RenderedLabel {
  id?: string
  html: string
  qr: string
}

export type SSHKeyOrigin = "observed" | "uploaded" | "both"

export interface SSHHostKey {
  id: string
  device: string
  device_name: string | null
  key_type: string
  public_key: string
  fingerprint_sha256: string
  comment: string
  bits: number | null
  origin: SSHKeyOrigin
  observed: boolean
  uploaded: boolean
  /** Accepted for the address and ports the machine is reached at now. */
  accepted_here: boolean
  accepted_for: string[]
  first_seen: string | null
  last_seen: string | null
  created_at: string
  updated_at: string
}

export interface CertificateBinding {
  id: string
  certificate: string
  certificate_subject_cn: string | null
  certificate_not_after: string | null
  fingerprint_sha256: string | null
  target_ip: string | null
  target_ip_address: string | null
  port: number
  server_name: string
  /** Human-readable endpoint, e.g. `192.0.2.10:443 (www.example.com)`. */
  endpoint: string
  endpoint_key: string
  /** 0 = end-entity (leaf), 1 = its issuer, … - this endpoint's chain. */
  chain_depth: number
  /** Did the chain THIS endpoint presented verify? null = not known. */
  chain_verified: boolean | null
  first_seen: string
  last_seen: string
  created_at: string
  updated_at: string
}

// ─── Alerting ──────────────────────────────────────────────────────────────

export type AlertSeverity = "critical" | "warning" | "info"
export type AlertLifecycle = "firing" | "resolved"

export interface MonitoringAlert {
  id: string
  /** Null for a watched endpoint, which has a host name and no address. */
  target_ip: { id: string; ip_address: string } | null
  watched_endpoint: string | null
  /** The address, or the endpoint as host:port. */
  where: string
  template: { id: string; name: string; kind: CheckKind } | null
  rule_name: string | null
  kind: CheckKind
  severity: AlertSeverity
  status: AlertLifecycle
  check_status: CheckStatus
  opened_at: string
  last_status_at: string
  resolved_at: string | null
  detail: Record<string, unknown>
  acknowledged: boolean
  acknowledged_at: string | null
  acknowledged_by_name: string | null
  /** Set when a contact did it, with the link in an on-call mail. No id when
   * the reader may not see that person. */
  acknowledged_by_contact?: { id: string | null; name: string } | null
  /** The steps of the on-call mails (#245); null when there are none, and once
   * it is resolved. */
  oncall?: OnCallProgress | null
  ack_note: string
  silenced: boolean
  flapping: boolean
  escalated: boolean
  notify_count: number
  /** #450: sent as usual, held for its upstreams, explained by a down
   * upstream, or withheld (cleared while held). */
  notify_state: AlertNotifyState
  notify_after: string | null
  root_cause: AlertRootCause | null
}

/** How far the on-call mails of an alert are. */
export interface OnCallProgress {
  state: "waiting" | "acknowledged" | "stopped" | "done"
  next_at: string | null
  next_contact: {
    id: string | null
    name: string
    avatar?: UserAvatarInfo | null
  } | null
}

export type AlertNotifyState = "sent" | "held" | "explained" | "withheld"

export interface AlertRootCause {
  id: string
  status: RootCauseStatus
  device: { id: string; name: string }
}

export interface AlertsResponse {
  counts: Partial<
    Record<
      AlertSeverity | AlertLifecycle | "acknowledged" | "explained" | "held",
      number
    >
  >
  results: MonitoringAlert[]
}

export type RootCauseStatus = "open" | "recovering" | "resolved"

/** One down device explaining the alerts behind it (#450). */
export interface RootCauseIncident {
  id: string
  device: { id: string; name: string }
  status: RootCauseStatus
  opened_at: string
  recovering_since: string | null
  resolved_at: string | null
  announced_at: string | null
  recovery_announced_at: string | null
  explained_count: number
  already_alerted_count: number
  reduced_count: number
  merged_into: { id: string; device: { id: string; name: string } } | null
  acknowledged: boolean
  acknowledged_at: string | null
  acknowledged_by_name: string | null
  acknowledged_by_id: number | null
  ack_note: string
  detail: {
    silenced?: boolean
    recovered?: number
    total?: number
    still_down?: number
  } & Record<string, unknown>
}

export interface RootCausesResponse {
  counts: Partial<Record<"open" | "resolved", number>>
  results: RootCauseIncident[]
}

export interface RootCauseDetail {
  incident: RootCauseIncident
  alerts: MonitoringAlert[]
  root_alerts: MonitoringAlert[]
}

export interface Silence {
  id: string
  reason: string
  match_kinds: string[]
  match_statuses: CheckStatus[]
  match_tag_slugs: string[]
  match_prefix: string | null
  match_prefix_cidr: string | null
  match_ip: string | null
  match_ip_address: string | null
  starts_at: string
  ends_at: string
  created_by_name: string | null
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface AlertRule {
  id: string
  name: string
  enabled: boolean
  weight: number
  match_kinds: string[]
  match_statuses: CheckStatus[]
  match_tag_slugs: string[]
  match_prefix: string | null
  match_prefix_cidr: string | null
  severity: AlertSeverity
  alert_count: number
  created_at: string
  updated_at: string
}

export interface UptimeCheck {
  template_id: string
  template_name: string | null
  kind: CheckKind
  current_status: CheckStatus
  uptime_pct: number | null
  up_seconds: number
  down_seconds: number
  excluded_seconds: number
  incidents: number
  mttr_seconds: number | null
}

export interface IpUptime {
  days: number
  overall_uptime_pct: number | null
  total_incidents: number
  measured_checks: number
  checks: UptimeCheck[]
}

export interface DashDist {
  /** Machine value for the bucket (id/slug) - drives deep-link filters; null
   * for an "unset"/"-" bucket. `name` is only the display label. */
  key?: string | null
  name: string
  count: number
  color: string
}
export interface DashTopPrefix {
  id: string
  cidr: string
  ip_count: number
  utilisation_pct: number | null
}
export interface DashActivity {
  ip_id: string | null
  ip: string
  kind: CheckKind
  from_status: CheckStatus
  to_status: CheckStatus
  at: string
}
export interface DashRecentPrefix {
  id: string
  cidr: string
  status: string
  site: string | null
  ip_count: number
}
export interface DashRecentDevice {
  id: string
  name: string
  status: string
  type: string | null
  site: string | null
}
export interface DashRecentIp {
  id: string
  ip: string
  status: string | null
  status_color: string | null
  dns: string | null
}
export interface DashboardData {
  counts: Record<string, number>
  /** The tenant's new-user layout: {v: 2, items} or a legacy id list. */
  default_widgets?: unknown
  /** The scope and frame a named dashboard asked for (echoed back). */
  scope?: Partial<Record<DashboardScopeKey, string[]>>
  frame_hours?: number
  recent_activity: DashActivity[]
  recent_prefixes: DashRecentPrefix[]
  recent_devices: DashRecentDevice[]
  recent_ips: DashRecentIp[]
  ip_by_status: DashDist[]
  ip_by_role: DashDist[]
  ip_by_scope: DashDist[]
  prefix_by_family: DashDist[]
  prefix_by_status: DashDist[]
  top_prefixes: DashTopPrefix[]
  device_by_status: DashDist[]
  device_by_type: DashDist[]
  device_by_site: DashDist[]
  device_by_manufacturer: DashDist[]
  check_by_status: DashDist[]
  alerts_by_severity: DashDist[]
  /** Firing alerts a down upstream explains (#450), not in the above. */
  alerts_explained?: number
  reachable_pct: number | null
  /** Checks currently flagged as flapping, noisiest first (top 8). */
  flapping: FlappingRow[]
  /** Seven days: availability, alerts per day, the estate's latency. */
  availability_7d: number | null
  alerts_per_day: { t: string; opened: number; resolved: number }[]
  latency_series: { t: string; p50: number | null; p95: number | null }[]
  latency_by_kind: LatencyByKind[]
}

export type ComplianceCheck =
  | "required"
  | "forbidden"
  | "regex"
  | "required_tag"
  | "required_cf"
  | "eol_status"
  | "coverage"
  | "software_target"
  | "vulnerabilities"
  | "uplinks"
  | "power_feeds"
  | "single_point"
  | "config"
  | "expression"
export type ComplianceSeverity = "critical" | "warning" | "info"

/** A compliance rule's scope or conditions: the advanced filter's AST, with
 * catalog rows named by id. */
export type ComplianceExpr = Expr

/** A row a rule's scope or conditions name, as the reader may see it. */
export interface ComplianceRef {
  model?: string
  name: string | null
  color?: string
  /** The row is gone: the rule shows as Broken. */
  missing?: boolean
  /** The reader may not view the row. */
  hidden?: boolean
}

/** One thing a condition on what a host has can say: its name, its version. */
export interface HasPart {
  key: string
  label: string
  kind:
    | "names"
    | "text"
    | "version"
    | "days"
    | "ports"
    | "vlans"
    | "networks"
    | "speeds"
    | "choice"
    | "choices"
    | "bool"
    | "ref"
  ref: ComplianceField["ref"]
  choices: { value: string; label: string }[]
}

/** One field of GET /api/compliance/fields/. */
export interface ComplianceField {
  key: string
  label: string
  kind:
    | "string"
    | "number"
    | "date"
    | "bool"
    | "choice"
    | "ref"
    | "tags"
    | "type"
    | "has"
  /** What a `has` field can ask for, and how its two operators read. */
  parts?: HasPart[]
  op_labels?: Partial<Record<BuilderOp, string>>
  /** A host has several of it: a number of them, or every one, can be asked. */
  many?: boolean
  /** The chosen object types that have it. */
  types: string[]
  ops: BuilderOp[]
  ref: {
    model: string
    api: string
    badge: "status" | "color" | ""
    noun: string
  } | null
  choices: { value: string; label: string }[]
  /** What the (i) beside the field says. */
  help?: string
}

/** Response of POST /api/compliance-rules/preview/. */
export interface CompliancePreview {
  by_type: Record<
    string,
    {
      in_scope: number
      failing: number
      /** Connection checks: objects too little is documented about. */
      unknown?: number
      /** A configuration check: how many have one, and the first of them. */
      with_config?: number
      first?: { id: string; repr: string } | null
      sample: {
        id: string
        repr: string
        site_name: string
        /** What was found on it, for a rule on software or services. */
        detail?: string
      }[]
      /** Worth knowing before saving: "12 devices have no interface named …" */
      notes?: string[]
    }
  >
  error: string | null
  /** Why there is nothing to judge on yet, or null. */
  not_checked?: string | null
}

/** One pack of GET /api/compliance/packs/. */
export interface CompliancePackMini {
  key: string
  name: string
  description: string
  /** Rules in the pack, and how many of them are added. */
  rules: number
  added: number
  /** Rules changed in the pack since they were added, or new in it. */
  updates: number
}

/** One rule of a pack as the tenant has it. */
export interface CompliancePackRule {
  key: string
  name: string
  description: string
  severity: ComplianceSeverity
  object_types: string[]
  object_type_label: string
  /** `skipped`: left out before. `removed`: added once and deleted. */
  state: "new" | "skipped" | "added" | "removed"
  /** Ticked when the pack is first shown. */
  suggested?: boolean
  rule_id: string | null
  /** What an update changes, and which edits made here it keeps. */
  update: { take: string[]; keep: string[] } | null
  /** Counts over what the reader may view; null once added. */
  in_scope: number | null
  failing: number | null
  unknown?: number | null
  not_checked: string | null
  /** Why it cannot be added, or null. */
  error: string | null
  /** The places it needs that the user has said nothing about yet. */
  needs?: string[]
  /** The places it needs that a user says something about. */
  places?: string[]
}

/** What rule packs need to know about the tenant's own catalogs, such as which
 * roles are access switches (compliance/places.py). */
export interface CompliancePlace {
  key: string
  name: string
  about: string
  ref: {
    model: string
    api: string
    badge: "" | "color" | "status"
    noun: string
  }
  ask: boolean
  /** "I don't have this" is an answer. */
  can_lack: boolean
  /** `used`: from rules already added. `guess`: by name, only filled in. */
  state: "chosen" | "none" | "used" | "guess" | "missing"
  ids: string[]
  refs: Record<string, ComplianceRef>
  count: { n: number; of: "device" | "address" } | null
  /** The packs' rules that need it; `id` once added. */
  rules: { key: string; name: string; id: string | null }[]
}

export type CompliancePlaceChoice = { ids: string[]; none: boolean }

/** Response of PUT /api/compliance/places/. */
export interface CompliancePlacesResult {
  places: CompliancePlace[]
  changes: {
    id: string
    name: string
    changed: boolean
    /** Parts edited here, which stay. */
    kept: string[]
    /** Why the rule stays as it is, or "". */
    reason: string
  }[]
  clashes: Partial<Record<string, string>>
}

/** Response of GET /api/compliance/packs/<key>/. */
export interface CompliancePack {
  key: string
  name: string
  description: string
  rules: CompliancePackRule[]
}

export interface ComplianceRule {
  id: string
  name: string
  description: string
  /** Markdown "how to fix" guide, shown alongside the rule's violations. */
  remediation: string
  enabled: boolean
  severity: ComplianceSeverity
  /** The first of `object_types`. */
  object_type: string
  object_types: string[]
  object_type_label: string
  /** Which objects the rule judges; null = every object of its types. */
  scope: ComplianceExpr | null
  /** What a Conditions check requires of each object in scope. */
  condition: ComplianceExpr | null
  /** The rows the scope and conditions name, by id. */
  refs: Record<string, ComplianceRef>
  check_type: ComplianceCheck
  check_type_display: string
  field: string
  pattern: string
  tag: string
  cf_key: string
  /** eol_status checks: eol | ending | unknown. */
  eol_fail_on?: "" | "eol" | "ending" | "unknown"
  /** coverage checks (#421): expired | expiring | lapsed. */
  coverage_fail_on?: "" | "expired" | "expiring" | "lapsed"
  /** software_target checks (#395): a blank software version fails too. */
  fail_on_unknown?: boolean
  /** eol_status checks (#436): installed software counts too. */
  include_software?: boolean
  /** vulnerabilities checks (#451): kev | fix_first | high | cvss. */
  vuln_fail_on?: VulnFailOn
  /** vulnerabilities checks failing on cvss: the score, 0.1 - 10. */
  cvss_min?: DecimalValue | null
  /** vulnerabilities checks: also on a match by a banner's version alone. */
  vuln_version_only?: boolean
  /** uplinks checks: how many devices, of which roles. */
  /** A configuration check: the lines, as they were pasted. */
  config_has?: string
  config_has_not?: string
  config_block?: string
  config_block_if?: string
  config_regex?: boolean
  min_count?: number | null
  uplink_roles?: string[]
  /** uplinks checks: members of one stack count as devices of their own. */
  count_members?: boolean
  /** When a connection check last ran. */
  checked_at?: string | null
  /** A change set that would newly fail it is not merged. */
  blocks?: boolean
  /** Set on a device or VM while it fails the rule. */
  fail_tags?: Tag[]
  /** Set while it was checked and passes. */
  pass_tags?: Tag[]
  /** Hosts with the tag for failing, and with the one for passing; null when it
   * has no such tag. */
  fail_tagged?: number | null
  pass_tagged?: number | null
  /** The tag rule it was made from with "Also not allowed". */
  made_from?: { id: string; name: string } | null
  /** The pack it was added from, and the parts edited since. */
  pack?: { key: string; name: string; edited: string[] } | null
  created_at: string
  updated_at: string
}
export type VulnFailOn = "" | "kev" | "fix_first" | "high" | "cvss"
export interface ComplianceViolation {
  rule_id: string
  rule_name: string
  severity: ComplianceSeverity
  object_type: string
  object_type_label: string
  object_route: string | null
  object_id: string
  object_repr: string
  /** Why it fails, where the check says (software_target). */
  detail?: string
  /** Where the fix is looked up, an SPA path (vulnerabilities checks). */
  link?: string
  /** The object's site (a site's own id), or null. */
  site_id?: string | null
  site_name?: string
  /** The object's tag slugs. */
  tags?: string[]
  /** Triage: open until someone acknowledges or snoozes it. */
  state?: ComplianceTriageState
  acknowledged_at?: string | null
  acknowledged_by?: string
  /** When the acknowledgement ends; null = no end date. */
  acknowledged_until?: string | null
  /** Set only while the snooze runs. */
  snoozed_until?: string | null
  note?: string
}
export type ComplianceTriageState = "open" | "acknowledged" | "snoozed"
/** One rule's result: whole counts, whatever the caller may view. */
export interface ComplianceRuleResult {
  id: string
  name: string
  object_type: string
  object_types?: string[]
  object_type_label?: string
  /** Failing objects per object type. */
  by_type?: Record<string, number>
  /** Why the rule could not be judged (Broken), or null. */
  error?: string | null
  /** Why there is nothing to judge it on: it neither passes nor fails. */
  not_checked?: string | null
  /** How many objects the check got through, when not all of them. */
  judged?: number | null
  /** Connection checks: objects too little is documented about - neither
   * failed nor passed. */
  /** A rule on what hosts have: `unknown` counts the hosts nobody read. */
  asks_hosts?: boolean
  check_type?: string
  unknown?: number
  /** When a connection check last ran. */
  checked_at?: string | null
  severity: ComplianceSeverity
  violations: number
  open?: number
  acknowledged?: number
  snoozed?: number
}
export interface ComplianceFacet {
  value: string
  label: string
  count: number
  /** Tags: the tag's id and colours. */
  id?: number
  color?: string
  text_color?: string
}
export interface ComplianceEvaluation {
  evaluated_at?: string
  rules: ComplianceRuleResult[]
  violations: ComplianceViolation[]
  total_violations: number
  objects_in_violation?: number
  /** Counts over the violations the caller may see, before the URL filters. */
  facets?: Record<
    "severity" | "state" | "rule" | "object_type" | "site" | "tag",
    ComplianceFacet[]
  >
}

/** Response of GET /api/compliance/summary/ - the Overview tab. */
export interface ComplianceSummary {
  evaluated_at: string
  totals: {
    rules: number
    disabled_rules: number
    passing: number
    failing: number
    not_checked?: number
    broken?: number
    /** Rules nothing fails but some objects are unknown for. */
    unknown?: number
    violations: number
    open: number
    acknowledged: number
    snoozed: number
    objects_in_violation: number
  }
  by_severity: Record<
    ComplianceSeverity,
    { rules: number; failing_rules: number; violations: number; open: number }
  >
  /** Enabled rules (and config drift), worst first. */
  rules: (ComplianceRuleResult &
    Required<
      Pick<
        ComplianceRuleResult,
        "open" | "acknowledged" | "snoozed" | "object_type_label"
      >
    > &
    Pick<
      ComplianceRule,
      | "check_type"
      | "field"
      | "pattern"
      | "tag"
      | "cf_key"
      | "eol_fail_on"
      | "coverage_fail_on"
      | "fail_on_unknown"
    > &
    Partial<
      Pick<
        ComplianceRule,
        | "scope"
        | "condition"
        | "refs"
        | "min_count"
        | "uplink_roles"
        | "count_members"
        | "config_has"
        | "config_has_not"
        | "config_block"
        | "config_block_if"
        | "config_regex"
      >
    >)[]
  /** The background run of the connection checks; null without such a rule. */
  run?: ComplianceRunState | null
  /** The visible objects failing the most rules. */
  top_offenders: ComplianceOffender[]
}
/** GET /api/compliance/run/. */
export interface ComplianceRunState {
  status: "idle" | "queued" | "running" | "ok" | "failed"
  finished_at: string | null
  error: string
}
export type ConnectionState = "failed" | "unknown" | "passed"
/** GET /api/compliance-rules/<id>/results/: one page of one state. */
export interface ComplianceConnectionResults {
  count: number
  counts: Record<ConnectionState, number>
  /** A configuration rule: how many wait to be checked. */
  waiting?: number
  checked_at: string | null
  results: ComplianceConnectionResult[]
}
/** A line of a configuration, and the ones it stands under. */
export interface ConfigLine {
  in: string[]
  line: string
  /** Its number in the configuration. */
  n?: number
  /** A missing line: the one that is there with another value, at line `n`. */
  now?: string
}
/** What a configuration rule found on one object: config-lines, and
 * try-config of a rule that isn't saved. */
export interface ConfigFound {
  state: ConnectionState
  detail: string
  /** oxidized, report or stored; empty when there was none. */
  source: string
  config_at: string | null
  missing: ConfigLine[]
  missing_count: number
  extra: ConfigLine[]
  extra_count: number
  absent: ConfigLine[]
  blocks: { of: number; failed: number } | null
  /** Only of try-config. */
  present?: ConfigLine[]
  present_count?: number
  in_scope?: boolean
}
/** One rule that fails on a configuration, by the numbers of its lines. */
export interface ConfigMarkRule {
  id: string
  name: string
  severity: ComplianceSeverity
  /** Lines that aren't allowed. */
  extra: number[]
  /** Lines with something missing under them: which of `texts`. */
  under: [number, number[]][]
  /** Lines with another value: which of `texts` they must be. */
  other: [number, number[]][]
  /** Missing with no line they belong under: which of `texts`. */
  top: number[]
  texts: ConfigLine[]
  /** Not every line is here. */
  more: boolean
}
/** Where the configuration rules fail: the numbers are for the text with this
 * `text_id`, and for no other. */
export interface ConfigMarks {
  text_id: string
  /** The source whose newest text the rules are for; empty without a rule. */
  source: string
  why: string
  rules: ConfigMarkRule[]
  /** Rules nobody can tell of. */
  unknown: number
}
export interface ComplianceConnectionResult {
  object_type: string
  object_id: string
  object_repr: string
  site_id: string | null
  site_name: string
  state: ConnectionState
  detail: string
  link: string
  /** A configuration rule: where it was read, and from when it is. */
  source?: string
  config_at?: string | null
}
export interface ComplianceOffender {
  object_type: string
  object_type_label: string
  object_id: string
  object_repr: string
  site_name: string
  violations: number
  open: number
  worst_severity: ComplianceSeverity
  rules: string[]
}

/** Response of GET /api/compliance-rules/<id>/violations/ - the objects one
 * rule currently fails, for its detail page. */
export interface ComplianceRuleViolations {
  rule: {
    id: string
    name: string
    severity: ComplianceSeverity
    object_type: string
    object_types?: string[]
    object_type_label: string
    enabled: boolean
  }
  violations: ComplianceViolation[]
  /** Failing rows serialized with the type's real serializer - feeds the
   * genuine per-type table on the rule detail page. Single-type rules. */
  objects: Record<string, unknown>[]
  /** The same, per object type - every rule. */
  objects_by_type?: Record<string, Record<string, unknown>[]>
  total: number
  /** The rule's whole counts, triage included; null when it is disabled. */
  result?: ComplianceRuleResult | null
  evaluated_at?: string
}

/** One failed rule on the per-device compliance status page. */
export interface DeviceComplianceViolation {
  rule_id: string
  rule_name: string
  severity: ComplianceSeverity
  description: string
  /** Markdown "how to fix" guide (may be empty). */
  remediation: string
  check_type: string
  field: string
  pattern: string
  tag: string
  cf_key: string
  eol_fail_on?: string
  coverage_fail_on?: string
  fail_on_unknown?: boolean
  scope?: ComplianceExpr | null
  condition?: ComplianceExpr | null
  refs?: Record<string, ComplianceRef>
  detail?: string
  vuln_fail_on?: string
  cvss_min?: DecimalValue | null
  vuln_version_only?: boolean
  config_has?: string
  config_has_not?: string
  config_block?: string
  config_regex?: boolean
  /** Where the fix is looked up, an SPA path (vulnerabilities checks). */
  link?: string
}

/** Response of GET /api/compliance/objects/<type>/<id>/ - one object's compliance
 * status: all-clear, or the rules it currently fails (grouped per rule). */
export interface ObjectComplianceStatus {
  object: { id: string; name: string; object_type: string }
  all_clear: boolean
  total: number
  violations: DeviceComplianceViolation[]
  /** Enabled rules for its type with nothing to judge on yet. */
  not_checked?: { rule_id: string; rule_name: string; reason: string }[]
  /** Connection rules too little is documented to answer. */
  unknown?: {
    rule_id: string
    rule_name: string
    check_type?: string
    detail: string
  }[]
}

/** Live progress for a fanned-out discovery run (polled while shards drain). */
export interface DiscoverRun {
  run_id: string
  found?: boolean
  cidr: string
  shards_total: number
  shards_done: number
  hosts_total: number
  hosts_done: number
  responders: number
  created: number
  done: boolean
  percent: number
}

/** Live progress for a bulk Check-now run (polled while checks drain). */
export interface CheckRun {
  run_id: string
  found?: boolean
  total: number
  done_count: number
  pending: number
  done: boolean
  percent: number
}

/** A per-user saved page link (dashboard Bookmarks + topbar star). */
export interface Bookmark {
  id: string
  label: string
  url: string
  folder: string | null
  folder_name: string | null
  weight: number
  created_at: string
}

export interface BookmarkFolder {
  id: string
  name: string
  parent: string | null
  weight: number
  created_at: string
  updated_at: string
}

export type JournalKind = "info" | "success" | "warning" | "danger"
/** A free-form, user-authored note attached to an object (a journal-style note). */
export interface JournalEntry {
  id: string
  object_type: string
  object_id: string
  kind: JournalKind
  kind_display: string
  comments: string
  author_name: string
  author_avatar?: UserAvatarInfo | null
  created_at: string
  updated_at: string
  can_edit: boolean
}

export type ChangeAction =
  | "create"
  | "update"
  | "delete"
  | "reveal"
  | "connect"
  | "disconnect"
  | "provision"
/** Something an entry says that is no before and after: the host of a
 * terminal session, which key was shown. */
export interface ChangeFact {
  key: string
  label: string
  value: string
}
/** One field's before/after. FK fields also carry a resolved `*_label`
 * (e.g. the VLAN name) so the UI can show a name beside the raw UUID. */
export interface FieldChange {
  old: unknown
  new: unknown
  old_label?: string
  new_label?: string
  /** The related row is one the caller may not view: the value is null and
   * no label is given. */
  old_hidden?: boolean
  new_hidden?: boolean
}
export interface ChangeLogEntry {
  id: string
  timestamp: string
  user_name: string
  user_avatar?: UserAvatarInfo | null
  action: ChangeAction
  action_display: string
  object_type: string
  object_label: string
  object_id: string
  object_repr: string
  /** The target row still exists - links render only while true. */
  object_exists: boolean
  changes: Record<string, FieldChange>
  facts?: ChangeFact[]
  change_count: number
  request_id: string
  /** How the change arrived: "ui", "api", "system", or "" on old rows. */
  via: string
  /** Why a derived write happened ("Requirement 'WMS to Broker': install
   * added on wms-07"); blank for ordinary edits. */
  cause?: string
  /** A sync or a poll: nothing changed on the object itself. */
  routine?: boolean
  /** Full row snapshots - only present on the detail endpoint. Pre is null
   * for a create, post is null for a delete. */
  pre_change?: Record<string, unknown> | null
  post_change?: Record<string, unknown> | null
  /** `{uuid: human label}` for every resolvable FK value in this entry
   * (changes + snapshots) - detail endpoint only. Lets the UI show the
   * related object's name wherever its UUID appears. */
  related_labels?: Record<string, string>
  /** Snapshot keys whose related row the caller may not view; their values
   * are null - detail endpoint only. */
  hidden_related?: { pre_change: string[]; post_change: string[] }
}

export type SmtpSecurity = "none" | "starttls" | "ssl"

// ─── SNMP discovery (Phase 1: observed facts) ──────────────────────────────

export interface SnmpProfileOption {
  id: string
  name: string
  slug: string
  version: string
  is_default: boolean
  has_secrets: boolean
  params?: SnmpProfileParams
}

/** An SNMP profile's non-secret `params`. */
export interface SnmpProfileParams extends SnmpMacParams {
  username?: string
  auth_proto?: string
  priv_proto?: string
  /** Anything else the API carries (a port, …) - kept as it is on save. */
  [key: string]: unknown
}

export interface SnmpInterface {
  if_index: string
  name: string
  descr: string
  alias: string
  type: string
  type_name: string
  mtu: string
  mac: string
  admin_status: string
  oper_status: string
  speed_mbps: string
  // OSI hints from SNMP: L3 if the interface has an IP (ipAddrTable), else L2.
  layer: "L2" | "L3" | ""
  /** Absent on rows from an agent that never looked. */
  ip_addresses?: string[]
  // Access (PVID) VLAN from Q-BRIDGE-MIB, when the device is a switch.
  vlan: string
  vlan_name: string
}

export interface SnmpBinding {
  scope: "device" | "device_role" | "device_type" | "location" | "site"
  object_id: string
  profile_id: string | null
  profile_name: string | null
  effective: {
    profile_id: string | null
    profile_name: string | null
    source:
      | "device"
      | "device_role"
      | "device_type"
      | "location"
      | "site"
      | "tenant_default"
      | null
  } | null
}

type SnmpDriftItemShape =
  | {
      kind: "device_field"
      field: string
      label: string
      intended: string
      observed: string
    }
  | {
      kind: "interface_missing"
      name: string
      if_index: string
      /** `type_name` "lag" = the device reports an aggregate; accepting
       * creates it typed LAG. */
      observed: { mac: string; admin_status: string; type_name?: string }
    }
  | {
      kind: "interface_mismatch"
      interface_id: string
      name: string
      field: string
      intended: string | boolean
      observed: string | boolean
    }
  | { kind: "interface_stale"; interface_id: string; name: string }
  | {
      /** A part's set status disagrees with what the sensor/BMC reported. */
      kind: "part_status"
      part_id: string
      name: string
      sensor: string
      intended: string
      observed: string
      raw: string
    }
  | {
      /** Health reported for a part Danbyte has no record of. */
      kind: "part_missing"
      name: string
      part_kind: string
      sensor: string
      observed: string
      raw: string
    }
  | {
      kind: "ip_missing"
      interface_id: string
      name: string
      ip: string
      observed: string
      has_prefix: boolean
      suggested_prefix: string
    }
  | {
      kind: "switch_link_suggested"
      ip_id: string
      ip: string
      interface_id: string
      name: string
      intended: string
      observed: string
    }
  | {
      /** Bundle membership: the aggregate the port reports itself under
       * ("-" = none) versus its `lag` here. `lag_interface_id` is the
       * matching aggregate in Danbyte - null until it is accepted. */
      kind: "lag_membership"
      interface_id: string
      name: string
      intended: string
      observed: string
      lag_interface_id: string | null
    }

/** Which observation raised a difference. Absent means Danbyte's own poll,
 * which outranks every integration - so a source chip is shown only when
 * something other than the device itself said it. */
export type SnmpDriftItem = SnmpDriftItemShape & { source?: string }

/** Which device a neighbour is: none, more than one fits, one, or one the
 * reader may not view. */
export type NeighborState = "unknown" | "ambiguous" | "known" | "hidden"

interface NeighborBase {
  id: string
  /** The switch that reports it and its port. */
  device: { id: string; name: string }
  interface: { id: string; name: string } | null
  port_name: string
  /** Found by following: the unknown box whose port it is on. `device` is
   * then where the way there started. */
  seen_by: { id: string; label: string } | null
  first_seen: string
  last_seen: string
  gone_at: string | null
  ignored: boolean
}

export interface KnownNeighbor extends NeighborBase {
  state: "unknown" | "ambiguous" | "known"
  /** Its name, else its address or MAC. */
  label: string
  name: string
  mac: string
  vendor: MacVendor | null
  address: string | null
  addresses: string[]
  remote_port: string
  platform: string
  serial: string
  description: string
  capabilities: string[]
  kind: "switch" | "ap" | "phone" | "other"
  kind_label: string
  protocols: ("lldp" | "cdp")[]
  matched_device: { id: string; name: string } | null
  matched_by: "" | "mac" | "address" | "name" | "user"
  candidates: { id: string; name: string }[]
}

/** One neighbour on one port (`GET /api/monitoring/neighbors/`, #581). A
 * hidden one is a device the reader can't view: its port, and no more. */
export type Neighbor = KnownNeighbor | (NeighborBase & { state: "hidden" })

export interface NeighborPage {
  count: number
  page: number
  page_size: number
  num_pages: number
  results: Neighbor[]
}

/** What the device form starts from. */
export interface NeighborPrefill {
  name: string
  site_id: string | null
  device_type_id: string | null
  serial: string
  address: string
  address_note: string
  local_port: { name: string; exists: boolean }
  port: string
  cable: boolean
  cable_note: string
}

export type NeighborDetail = Neighbor & { prefill?: NeighborPrefill }

export interface SnmpNeighbor {
  local_port: string
  remote_device: string
  state?: NeighborState
  matched_device?: { id: string; name: string } | null
  /** The row that remembers it, once a poll has stored one. */
  neighbor_id?: string | null
  remote_port: string
  /** The local port as an ifIndex, from an agent that resolved it (#284). */
  local_if_index?: string
  /** The neighbour's announced LLDP capabilities, e.g. ["bridge"]. */
  remote_caps?: string[] | string
}
export interface SnmpArpEntry {
  ip: string
  mac: string
  if_index: string
  /** ipNetToMediaType from a current agent: dynamic, static, other. */
  type?: string
}

export interface DeviceSnmp {
  device: string | null
  /** Set instead of `device` when the SNMP target is a VM (virtual router). */
  vm?: string | null
  /** A stack member reads the stack owner's observation (#148). */
  polled_via?: { id: string; name: string } | null
  /** The Outpost Poll now runs on; null when it runs from the core (#325). */
  poll_outpost?: string | null
  profile: string | null
  profile_name: string | null
  data: Record<string, string>
  interfaces: SnmpInterface[]
  neighbors: SnmpNeighbor[]
  arp: SnmpArpEntry[]
  reachable: boolean | null
  error: string
  polled_at: string | null
  /** The last complete MAC-table read (#284). */
  fdb_polled_at?: string | null
  /** How the last MAC-table read went; {} before the first read. */
  fdb_meta?: MacTableMeta | Record<string, never>
}

// ─── MAC tracking (#284) ────────────────────────────────────────────────────

/** SNMP profile `params` options for reading MAC tables. Absent keys take
 * the collector's defaults (auto, 128 VLANs, 120 s). */
export type MacVlanContexts = "auto" | "always" | "off"
export interface SnmpMacParams {
  mac_vlan_contexts?: MacVlanContexts
  /** 1-1024 */
  mac_max_vlans?: number
  /** 5-600 seconds */
  mac_budget_s?: number
}

/** `DeviceSnmp.fdb_meta` - how the last MAC-table read went. */
export interface MacTableMeta {
  /** qbridge | bridge | bridge-vlan | none, or legacy for an old agent. */
  source: string
  /** False = partial: the read stopped early and closed nothing. */
  complete: boolean
  truncated?: boolean
  /** fdb-id | assumed | none - how FDB ids became VLANs. */
  vlan_map?: string
  port_map?: string
  vlans?: { read: number[]; skipped: number[]; failed: number[] }
  dropped?: Record<string, number>
  rows?: number
  elapsed_ms?: number
  mode?: string
  /** Why the read stopped early - names a VLAN, never a credential. */
  error: string
  /** An agent that predates MAC tracking (no VLANs). */
  legacy: boolean
  /** source "stack": a member's own poll - its stack owner records the
   * table; this is the owner's id. */
  owner?: string
  /** What the core recorded: present MACs, opened/closed rows, ports. */
  core?: {
    present: number
    opened?: number
    closed?: number
    ports?: number
    dropped?: Record<string, number>
  }
  arp?: { complete: boolean; present: number; opened: number; closed: number }
}

export interface UplinkReason {
  code: "always" | "lldp" | "lag" | "count"
  /** Terse, ready to show: "LLDP neighbour sw-core-01", "6 MACs, above 4",
   * "Set on the interface", "Aggregate", "LAG member". */
  text: string
  neighbor?: string
  lag?: "aggregate" | "member"
  count?: number
  threshold?: number
}

/** A port's uplink state, evaluated on read. `mode` is the interface's
 * Uplink setting; `reasons` are the rules that hold (kept under Never). */
export interface UplinkState {
  is: boolean
  mode: "auto" | "always" | "never"
  reasons: UplinkReason[]
}

/** Compact "where it really sits" for a table cell. */
export interface MacLocationRef {
  kind: "access" | "behind_uplink"
  device: { id: string; name: string }
  interface: { id: string; name: string } | null
  port_name: string
}

/** A MAC list row's Location (#344): where, in which site and location, and
 * when it was seen there. */
export interface MacListLocation extends MacLocationRef {
  site: { id: string; name: string } | null
  location: { id: string; name: string } | null
  vlan: number | null
  since: string
  last_seen: string
  /** Last seen more than a day ago. */
  stale: boolean
}

export interface MacSightingRef {
  device: { id: string; name: string }
  interface: { id: string; name: string } | null
  port_name: string
  vlan: number | null
  first_seen: string
  last_seen: string
  present: boolean
  role: "access" | "uplink"
  stale: boolean
}

/** The MAC page's Location. */
export interface MacLocation extends MacLocationRef {
  vlan: number | null
  /** The Danbyte VLAN that VID means at the switch's site, when viewable. */
  vlan_object: { id: string; name: string; vid: number } | null
  since: string
  last_seen: string
  /** Last seen more than a day ago. */
  stale: boolean
  uplink: UplinkState
  /** The MAC's other present sightings. */
  others: MacSightingRef[]
}

export interface ObservedIpSource {
  kind: "arp" | "dhcp_lease" | "dhcp_reservation" | "ipaddress"
  /** arp: the device/VM whose table has it - null when not viewable. */
  device?: { id: string; name: string } | null
  vm?: { id: string; name: string } | null
  hostname?: string
  name?: string
  /** ipaddress: the paired IP address's id. */
  id?: string
  last_seen?: string | null
}

export interface ObservedIp {
  ip: string
  /** A viewable IP address row with this address, when there is one. */
  ip_id: string | null
  last_seen: string | null
  sources: ObservedIpSource[]
}

export interface ObservedName {
  name: string
  source:
    | "interface"
    | "vminterface"
    | "macaddress"
    | "dns"
    | "dns_record"
    | "dhcp_lease"
    | "dhcp_reservation"
  ip?: string
}

/** One MAC in a port's cell. */
export interface LearnedMac {
  mac: string
  vendor: MacVendor | null
  /** Every VLAN it was seen in on this port (a phone in voice + data VLAN
   * is one line). */
  vlans: number[]
  ips: { ip: string; id: string | null }[]
  name: string | null
  name_source: ObservedName["source"] | null
  first_seen: string
  last_seen: string
  /** Located on this port. */
  here: boolean
  /** Where it really sits, when not here. */
  location: MacLocationRef | null
}

/** One port in `GET /api/monitoring/devices/<id>/macs/`. */
export interface PortMacs {
  interface_id: string | null
  interface_name: string | null
  /** The stack member that owns the port (null for an LLDP-only row). */
  device_id: string | null
  port_name: string
  port_key: string
  if_index: string
  uplink: UplinkState
  /** Distinct MACs learned on the port. */
  count: number
  /** How many of them are located here. */
  located: number
  /** Up to `limit` MACs; always empty on an uplink (show the count). */
  macs: LearnedMac[]
}

export interface DeviceMacs {
  device: { id: string; name: string }
  /** A stack member reads its owner's observation. */
  polled_via: { id: string; name: string } | null
  view: "member" | "observed"
  /** The last complete read. */
  read_at: string | null
  polled_at: string | null
  stale: boolean
  meta: MacTableMeta | Record<string, never>
  /** The tenant's "MACs shown per port" unless overridden; 0 = all. */
  limit: number
  macs: number
  ports: PortMacs[]
}

/** A row of `GET /api/monitoring/interfaces/<id>/macs/`. */
export interface InterfaceMacRow {
  id: string
  mac: string
  vendor: MacVendor | null
  vlan: number | null
  vlan_object: { id: string; name: string; vid: number } | null
  ips: { ip: string; id: string | null }[]
  name: string | null
  name_source: ObservedName["source"] | null
  first_seen: string
  last_seen: string
  gone_at: string | null
  state: "present" | "gone"
  stale: boolean
  here: boolean
  location: MacLocationRef | null
}

export interface InterfaceMacs {
  interface: { id: string; name: string; device: { id: string; name: string } }
  uplink: UplinkState
  counts: { present: number; all: number }
  read_at: string | null
  stale: boolean
  state: "present" | "all"
  results: InterfaceMacRow[]
  next_cursor: number | null
}

/** A row of the network-wide Learned list (`/api/monitoring/mac-sightings/`). */
export interface MacSightingRow {
  mac: string
  vendor: MacVendor | null
  state: "present" | "gone"
  kind: "access" | "behind_uplink" | null
  device: { id: string; name: string }
  interface: { id: string; name: string } | null
  port_name: string
  vlan: number | null
  vlan_object: { id: string; name: string; vid: number } | null
  ips: { ip: string; id: string | null }[]
  name: string | null
  name_source: ObservedName["source"] | null
  first_seen: string
  last_seen: string
  gone_at: string | null
  stale: boolean
}

export interface MacSightingPage {
  count: number
  page: number
  page_size: number
  num_pages: number
  results: MacSightingRow[]
}

/** `POST /api/monitoring/devices/<id>/mac-refresh/`. */
export type MacRefreshStart =
  | {
      queued: true
      run_id: string
      /** A refresh was already running; this is its run. */
      running: boolean
      device: { id: string; name: string }
    }
  | {
      queued: true
      queued_on_outpost: true
      engine: string
      engine_stale: boolean
      detail: string
    }
  | {
      queued: false
      inline: true
      run_id: null
      device: { id: string; name: string }
      status: "done" | "unreachable"
      macs: number
      ports: number
      complete: boolean
      error: string
    }

/** `GET /api/monitoring/mac-refresh/<run_id>/`. */
export interface MacRefreshRun {
  run_id: string
  found: boolean
  done: boolean
  status:
    | "queued"
    | "running"
    | "done"
    | "unreachable"
    | "denied"
    | "skipped"
    | "error"
    | "unknown"
  device?: { id: string; name: string }
  queued_at?: string | null
  started_at?: string | null
  finished_at?: string | null
  macs?: number
  ports?: number
  complete?: boolean | null
  error?: string
}

export interface DeploymentSettings {
  /** Sign inactive browser sessions out after N minutes. 0 = no idle timeout. */
  session_idle_timeout_minutes: number
  email_enabled: boolean
  smtp_host: string
  smtp_port: number
  smtp_security: SmtpSecurity
  smtp_username: string
  smtp_password_set: boolean
  /** Write-only: send it to set the password, blank to keep the stored one.
   * Never returned - `smtp_password_set` is the read side. */
  smtp_password?: string
  email_from: string
  public_base_url: string
  /** Where links lead now; "" = messages go out without links. Read-only. */
  links_to: string
  /** The address this browser uses, to confirm; "" when one is set or the
   * server can't trust it. Read-only. */
  address_proposed: string
  webhook_timeout: number
  outbound_proxy: string
  deployment_name: string
  changelog_retention_days: number
  /** Of the entries about who may do what. */
  access_log_retention_days: number
  /** Of the entries of syncs and polls. */
  routine_log_retention_days: number
  /** "everything" also logs each sync and poll. */
  changelog_detail: "changes" | "everything"
  /** Before-upgrade backups and code rollback archives kept, each. */
  upgrade_backups_keep: number
  /** Days rotated log files are kept; 0 = forever. */
  log_retention_days: number
  /** Absolute URL of the custom favicon; null = the Danbyte default. */
  favicon_url: string | null
  /** Absolute URL of the custom login-page logo; null = the Danbyte logo. */
  login_logo_url: string | null
  ssrf_allowlist: string[]
  /** "" = disabled; otherwise a kind from /api/deployment/secret-stores/. */
  secrets_provider: string
  vault_addr: string
  vault_mount: string
  vault_verify_tls: boolean
  /** An http:// vault_addr is refused unless this is on (#569). */
  vault_allow_http: boolean
  vault_token_set: boolean
  azure_vault_url: string
  azure_directory_id: string
  azure_client_id: string
  azure_authority: string
  azure_client_secret_set: boolean
  map_tile_url: string
  map_tile_attribution: string
  map_satellite_url: string
  map_satellite_attribution: string
  map_basemap: "raster" | "vector"
  map_vector_url: string
  map_vector_attribution: string
  map_label_language: MapLabelLanguage
  default_theme: "system" | "light" | "dark"
  default_menu_style: "standard" | "side"
  default_menu_spacing: "comfortable" | "compact"
  enhanced_site_separation: boolean
  allow_site_settings: boolean
  people_visibility: PeopleVisibility
  people_pages: boolean
  show_last_seen: boolean
  allow_site_editor_delegation: boolean
  config_drift_enabled: boolean
  config_drift_interval_minutes: number
  config_drift_last_run: string | null
  /** What a scheduled drift check starts, in every tenant. */
  config_drift_targets: { id: string; name: string; tenant: string }[]
  ssh_terminal_enabled: boolean
  /** `DANBYTE_TERMINAL_ALLOWED` on the server forbids it. */
  ssh_terminal_locked: boolean
  tokens_may_read_secrets: boolean
  personal_logins: "on" | "keys" | "off"
  personal_login_max_age_days: number | null
  personal_login_show_own: boolean
  ssh_terminal_per_person: number
  ssh_terminal_total: number
  ssh_terminal_idle_minutes: number
  ssh_terminal_max_minutes: number
  /** How long a session waits for its page to come back; 0 ends it. */
  ssh_terminal_keep_minutes: number
  hide_local_login: boolean
  digest_enabled: boolean
  digest_frequency: "daily" | "weekly"
  digest_weekday: number
  digest_recipients: string
  cert_digest_enabled: boolean
  cert_digest_recipients: string
  human_ids_enabled: boolean
  faceplate_mark_connected_lit: boolean
  faceplate_group_labels: boolean
  faceplate_port_labels: PortLabelSource
  faceplate_port_label_color: string
  /** Port utilization counts virtual interfaces (SVIs, LAGs, loopbacks,
   * tunnels) as ports. */
  port_count_virtual: boolean
  date_format: DateFormat
  time_style: TimeStyle
  /** Raw stored value - blank inherits the server's TIME_ZONE. */
  display_timezone: string
  /** Everybody sees times in `display_timezone`, not in their own zone. */
  one_timezone: boolean
  release_repo_url: string
  release_repo_token_set: boolean
  disable_update_check: boolean
  hide_update_badge: boolean
  /** "Show what's new after updates" - off, the highlights never open by
   * themselves for anyone. */
  whats_new_enabled: boolean
  auto_update_enabled: boolean
  update_channel: "stable" | "any"
  update_window_days: string
  update_window_start: string
  update_window_end: string
  updated_at: string
}

// ─── Per-SITE settings (GET/PUT /api/sites/<id>/settings/) ──────────────────
export interface SiteSettingsPayload {
  override_email: boolean
  email_enabled: boolean
  smtp_host: string
  smtp_port: number
  smtp_security: SmtpSecurity
  smtp_username: string
  smtp_password_set: boolean
  email_from: string
  updated_at: string
  site: { id: string; name: string }
  /** The values the site inherits (tenant-or-deployment effective). */
  parent_defaults: {
    email_enabled: boolean
    smtp_host: string
    smtp_port: number
    smtp_security: SmtpSecurity
    smtp_username: string
    email_from: string
    /** "" while Danbyte's address is not set: mails have no links. */
    links_to: string
  }
}

// ─── Per-tenant settings overrides (GET/PUT /api/tenant-settings/) ──────────
/** Non-secret deployment values shown as the "inherit" summary. */
export interface TenantSettingsDefaults {
  email_enabled: boolean
  smtp_host: string
  smtp_port: number
  smtp_security: SmtpSecurity
  smtp_username: string
  email_from: string
  /** "" while Danbyte's address is not set: mails have no links. */
  links_to: string
  device_field_visibility: Record<string, boolean>
  human_ids_enabled: boolean
  enhanced_site_separation: boolean
  allow_site_settings: boolean
  people_visibility: PeopleVisibility
  people_pages: boolean
  allow_site_editor_delegation: boolean
  ldap_enabled: boolean
  ldap_server_uri: string
  date_format: DateFormat
  time_style: TimeStyle
  /** Resolved for the "inherit" summary - never blank. */
  display_timezone: string
  /** Everybody sees times in `display_timezone`, not in their own zone. */
  one_timezone: boolean
  /** Without the recipients: they are not the tenant's to see. */
  digest_enabled: boolean
  digest_frequency: "daily" | "weekly"
  digest_weekday: number
  cert_digest_enabled: boolean
}

export interface TenantSettings {
  override_email: boolean
  override_human_ids: boolean
  override_device_fields: boolean
  override_sharing: boolean
  override_separation: boolean
  enhanced_site_separation: boolean
  allow_site_settings: boolean
  people_visibility: PeopleVisibility
  people_pages: boolean
  email_enabled: boolean
  smtp_host: string
  smtp_port: number
  smtp_security: SmtpSecurity
  smtp_username: string
  smtp_password_set: boolean
  email_from: string
  device_field_visibility: Record<string, boolean>
  human_ids_enabled: boolean
  allow_site_editor_delegation: boolean
  /** Local IT may send to any site of the tenant (deliveries). */
  sites_may_send?: boolean
  /** The On-call badge in the top bar, and none while nobody is on call. */
  oncall_badge?: boolean
  oncall_badge_hide_empty?: boolean
  /** Whether there are approval rules (`/api/change-sets/rules/`). */
  change_sets_need_approval?: boolean
  /** Null: the default choice. */
  change_set_fields?: ChangeSetField[] | null
  /** The most a token, a script and an assistant may do in this tenant. */
  max_token_mode?: WriteMode
  max_script_mode?: WriteMode
  max_agent_mode?: WriteMode
  override_datetime: boolean
  date_format: DateFormat
  time_style: TimeStyle
  /** Raw stored value - blank inherits the server's TIME_ZONE. */
  display_timezone: string
  /** Everybody sees times in `display_timezone`, not in their own zone. */
  one_timezone: boolean
  /** Rack capacity levels in percent: above warn a rack is filling up,
   * above critical it is full. warn < critical. */
  capacity_warn_pct: number
  capacity_critical_pct: number
  /** Support coverage ending within this many days reads as Expiring (#421). */
  coverage_warning_days: number
  /** Floor-plan cable lengths: slack added to a route (%), a service loop
   * per end (mm), the round-up step (mm, 0 = to the mm) and the port height
   * of a device on its own tile (mm). */
  cable_slack_pct: number
  cable_service_loop_mm: number
  cable_length_step_mm: number
  cable_standalone_height_mm: number
  /** A cable's way through a rack: proposed until accepted, or recorded
   * straight away (api.cable_ways). */
  cable_ways_mode: "propose" | "record"
  /** Extensions a document may have on top of the built-in list (#545),
   * lowercase without the dot. Executables and scripts are refused. */
  document_extra_extensions: string[]
  /** The built-in list, read only. */
  document_builtin_extensions: string[]
  /** Stored device config retention: days, and versions per device. Null
   * keeps everything; the newest version always stays. */
  config_retention_days: number | null
  config_retention_versions: number | null
  /** The PDF report cover's look (api/report_cover.py): its full-page
   * background and the wave background's horizon, wave and crest colours
   * (a plain background is the horizon colour). The image itself goes
   * through /api/tenant-settings/report-cover/. */
  report_cover_style: ReportCoverStyle
  report_cover_horizon: string
  report_cover_wave: string
  report_cover_crest: string
  report_cover_image_set: boolean
  report_cover_image_type: string
  updated_at: string
  deployment_defaults: TenantSettingsDefaults
}

export type ReportCoverStyle = "waves" | "plain" | "upload" | "none"
/** A report's background: `default` is the tenant's. */
export type ReportCoverBackground = "default" | ReportCoverStyle

// ─── LDAP / Active Directory (admin) ────────────────────────────────────────
export type LdapGroupType = "ad" | "group_of_names" | "posix"

export interface LdapSettings {
  ldap_enabled: boolean
  ldap_server_uri: string
  ldap_start_tls: boolean
  ldap_ignore_cert: boolean
  ldap_bind_dn: string
  ldap_user_search_base: string
  ldap_user_search_filter: string
  ldap_attr_first_name: string
  ldap_attr_last_name: string
  ldap_attr_email: string
  ldap_group_search_base: string
  ldap_group_type: LdapGroupType
  ldap_require_group: string
  bind_password_set: boolean
  /** Superusers sign in through it, and you can't make one: the server and
   * where to search can't be changed. */
  server_locked?: boolean
  updated_at: string
}

/** Tenant LDAP override - the deployment fields + the override toggle and
 * login-domain routing (GET/PUT /api/tenant-settings/ldap/). */
export interface TenantLdapSettings extends LdapSettings {
  override_ldap: boolean
  ldap_login_domains: string[]
}

/** A group discovered in the directory (browse endpoint). */
export interface LdapDirGroup {
  dn: string
  cn: string
}

/** A directory-group → Danbyte-group mapping. */
export interface LdapGroupMapping {
  id: number
  ldap_group_dn: string
  ldap_group_cn: string
  group_id: number
  group_name: string
  /** Members become superusers at login (deployment directory only). */
  grants_superuser: boolean
  created_at: string
  updated_at: string
}

// ─── SSO / Identity providers (admin) ───────────────────────────────────────
export type SsoProtocol = "oidc" | "saml"

/** A provider offered on the login page - GET /api/auth/sso/providers/ (public,
 * no auth). Only the fields the "Sign in with…" buttons need. */
export interface SsoPublicProvider {
  name: string
  slug: string
  protocol: SsoProtocol
}

/** An identity provider row (deployment admin): /api/identity-providers/.
 * `client_secret` is write-only and never returned; `client_secret_set`
 * reports whether one is stored, and `callback_url` is the redirect URI to
 * register at the IdP. */
export interface IdentityProvider {
  id: string
  name: string
  slug: string
  protocol: SsoProtocol
  enabled: boolean
  tenant: string | null
  default_tenant: string | null
  default_group: number | null
  oidc_issuer: string
  oidc_client_id: string
  oidc_scopes: string
  saml_idp_entity_id: string
  saml_idp_sso_url: string
  saml_idp_x509: string
  /** Optional. When set, Danbyte fetches entity id / SSO URL / signing cert(s)
   * from the IdP's federation metadata (rotation-proof; no manual cert). */
  saml_idp_metadata_url: string
  claim_email: string
  claim_username: string
  claim_first_name: string
  claim_last_name: string
  claim_groups: string
  jit_provisioning: boolean
  client_secret_set: boolean
  callback_url: string
  /** SAML: the URLs/identifier to register at the IdP (read-only). */
  login_url: string
  acs_url: string
  metadata_url: string
  sp_entity_id: string
  /** Superusers sign in through it, and you can't make one: its address and
   * certificate can't be changed. */
  server_locked?: boolean
}

export type IdentityProviderWritePayload = Omit<
  IdentityProvider,
  | "id"
  | "client_secret_set"
  | "callback_url"
  | "login_url"
  | "acs_url"
  | "metadata_url"
  | "server_locked"
  | "sp_entity_id"
> & {
  /** Write-only. Send only when setting or changing it; omit or leave blank on
   * edit to keep the stored secret. */
  client_secret?: string
}

/** An IdP-asserted group → Danbyte RBAC group mapping:
 * /api/sso-group-mappings/?provider=<id>. `idp_group` is the value the IdP
 * asserts (for Entra, a group object-id); `group` is an auth.Group id. */
export interface SsoGroupMapping {
  id: string
  provider: string
  idp_group: string
  group: number
  group_name: string
  /** Members of the IdP group become superusers on login (grant-only). */
  grants_superuser: boolean
}

export type ChannelKind =
  "webhook" | "email" | "slack" | "teams" | "discord" | "pagerduty" | "telegram"

export type MinSeverity = "info" | "warning" | "critical"

export interface NotificationChannel {
  id: string
  name: string
  kind: ChannelKind
  config: Record<string, unknown>
  on_statuses: CheckStatus[]
  min_severity: MinSeverity
  enabled: boolean
  self_subscribable: boolean
  send_status_changes: boolean
  status_change_mode: "instant" | "batched"
  status_change_interval_minutes: number
  status_change_last_run: string | null
  match_prefix: string | null
  match_ip: string | null
  match_device: string | null
  /** Email: their person on call gets the mail. Microsoft Teams: is mentioned.
   *  PagerDuty: gets the problems reported to them (#245). */
  oncall_teams?: { id: string; name: string; color: string }[]
  /** Microsoft Teams: a message when somebody else comes on call. */
  oncall_turns?: boolean
  /** Microsoft Teams and PagerDuty: also the problems reported to the teams. */
  oncall_problems?: boolean
  /** Only alerts of these. Empty is no limit. */
  sites?: { id: string; name: string }[]
  roles?: { id: string; name: string; color?: string }[]
  tags?: Tag[]
  /** Credentials are write-only; reads only say whether one is stored. The
   *  webhook `url` and PagerDuty `routing_key` and `api_key` are sent inside
   *  `config`. */
  bot_token_set: boolean
  url_set: boolean
  routing_key_set: boolean
  api_key_set?: boolean
  /** PagerDuty: why acknowledgements can't be read from there now. */
  sync_error?: string
  /** Why the last message wasn't sent. Empty when it was. */
  last_error?: string
  last_error_at?: string | null
  auto_created: boolean
  created_at: string
  updated_at: string
}

export interface NotificationSubscription {
  id: string
  channel: string
  channel_name: string
  user: number | null
  user_username: string | null
  user_avatar?: UserAvatarInfo | null
  group: number | null
  group_name: string | null
  mandatory: boolean
  created_at: string
  updated_at: string
}

/** Compact channel shape the Notifications "for you" page shows per row. */
export interface NotificationChannelSummary {
  id: string
  name: string
  kind: ChannelKind
  min_severity: MinSeverity
  on_statuses: CheckStatus[]
  send_status_changes: boolean
  status_change_mode: "instant" | "batched"
  match_prefix_cidr: string | null
  scope_kind: "prefix" | "ip" | "device" | null
  scope_id: string | null
  scope_label: string | null
}

export interface NotificationMeRow {
  channel: NotificationChannelSummary
  source: string // "self" | "assigned" | "group:<name>" | "direct"
  mandatory: boolean
  can_unsubscribe: boolean
}

export interface NotificationMe {
  subscriptions: NotificationMeRow[]
  available: NotificationChannelSummary[]
  can_subscribe: boolean
}

// ─── Planning (boards / tasks) ─────────────────────────────────────────
export interface PlanningBoard {
  id: string
  name: string
  slug: string
  description: string
  task_count: number
  tags: TagOption[]
  created_at: string
  updated_at: string
}

export type PlanningSemanticGroup =
  "backlog" | "unstarted" | "started" | "completed" | "cancelled"

export interface PlanningStatus {
  id: string
  board: string
  name: string
  semantic_group: PlanningSemanticGroup
  color: string
  weight: number
  is_default?: boolean
  updated_at?: string
}

export interface PlanningLabel {
  id: string
  name: string
  color: string
  weight: number
}

export type PlanningPriority = "none" | "low" | "medium" | "high" | "urgent"

export interface PlanningAssignee {
  /** Null for somebody whose name the reader may not see. */
  id: number | null
  username: string
  email: string
  display_name?: string
  avatar?: UserAvatarInfo
}

// ─── Maintenance & outage events (issue #20) ─────────────────────────────
export type MaintenanceEventKind = "maintenance" | "outage"

export interface MaintenanceEventImpact {
  id: string
  event: string
  object_type: string
  object_id: string
  object_site_id: string | null
  level: "no_impact" | "reduced_redundancy" | "degraded" | "outage"
  note: string
  created_at: string
}

export type MaintenanceRecurrence = "" | "daily" | "weekly"

export interface MaintenanceEvent {
  id: string
  kind: MaintenanceEventKind
  /** A row from the tenant's /statuses catalog (available to this type). */
  status: StatusMini
  name: string
  description: string
  provider: string | null
  provider_name: string | null
  external_ref: string
  starts_at: string
  ends_at: string | null
  etr: string | null
  /** Maintenance only: "" (one-off), "daily" or "weekly". A repeating
   *  event's starts_at / ends_at are the span it is valid in. */
  recurrence: MaintenanceRecurrence
  /** 0 = Monday ... 6 = Sunday; weekly only. */
  recurrence_weekdays: number[]
  /** "HH:MM", wall-clock time in `timezone`. */
  recurrence_start_time: string | null
  /** Minutes. */
  recurrence_duration: number | null
  timezone: string
  /** "Every day 21:55-07:00 until 27 Nov"; "" for a one-off. */
  recurrence_summary: string
  raw_email: string
  impacts: MaintenanceEventImpact[]
  is_open: boolean
  created_at: string
  updated_at: string
}

/** `/api/planning/calendar/` - everything scheduled inside a date window. */
export interface PlanningCalendar {
  start: string
  end: string
  tasks: PlanningCalendarTask[]
  milestones: PlanningCalendarMilestone[]
  changes: PlanningCalendarChange[]
  events: PlanningCalendarEvent[]
  /** Change sets planned for a time in the window, like events. */
  change_sets?: PlanningCalendarEvent[]
  /** Open deliveries expected in the window; empty with a board filter. */
  deliveries?: PlanningCalendarDelivery[]
}

export interface PlanningCalendarDelivery {
  id: string
  numid: number | null
  title: string
  state: string
  state_label: string
  from_name: string
  to_name: string
  expected_on: string
}

export interface PlanningCalendarTask {
  id: string
  board: string
  board_name: string
  title: string
  status_name: string
  status_color: string
  semantic_group: string
  priority: PlanningPriority
  start_date: string | null
  start_time: string | null
  due_date: string | null
  due_time: string | null
  milestone: string | null
  assignees: string[]
}

export interface PlanningCalendarMilestone {
  id: string
  board: string
  board_name: string
  name: string
  color: string
  due_date: string | null
}

/** A maintenance window or outage on the calendar (issue #20). */
export interface PlanningCalendarEvent {
  id: string
  kind: "maintenance" | "outage" | "change_set"
  status_name: string
  status_color: string
  name: string
  provider_name: string
  starts_at: string
  ends_at: string | null
  etr: string | null
  is_open: boolean
  impact_count: number
  /** Of a change set: whether the reader may open it, whether it is
   * approved, and what those it concerns may know. */
  readable?: boolean
  approved?: boolean
  impact?: string
  sites?: string[]
  shared?: boolean
  /** Unique per entry: a repeating event has one entry per occurrence. */
  key: string
  recurrence_summary: string
}

export interface PlanningCalendarChange {
  id: string
  /** Null for a change planned without a task. */
  task: string | null
  task_title: string
  board: string | null
  /** Its title, else what it changes. */
  title?: string
  kind: PlanningPlannedChangeKind
  object_type: string
  object_id: string | null
  fields: string[]
  effective_date: string
}

export interface PlanningTaskLink {
  id: string
  task: string
  object_type: string
  object_id: string
  note: string
}

export type PlanningPlannedChangeState = "planned" | "applied" | "cancelled"
export type PlanningPlannedChangeKind = "update" | "create" | "upgrade"

/** One rendered line of a planned change's diff, computed server-side at plan
 *  time so it still reads correctly after a referenced row is renamed. */
export interface PlanningChangeLine {
  field: string
  label: string
  from: string
  to: string
  /** A secret the plan doesn't hold; applying leaves the stored one alone. */
  left_out?: boolean
}

/** A change set a task says it will make: one saved submission of the object's
 *  own edit (or create) form. Applying writes it into Danbyte's record - it does
 *  not push config to the device. */
export interface PlanningPlannedChange {
  id: string
  /** Null for a change planned without a task. */
  task: string | null
  task_title?: string | null
  board?: string | null
  title?: string
  responsible?: number | null
  responsible_detail?: PlanningPerson | null
  kind: PlanningPlannedChangeKind
  object_type: string
  /** Null for a create until it is applied. */
  object_id: string | null
  /** Write-shaped fields; for an edit, only the ones that differ. */
  payload: Record<string, unknown>
  /** The live values of payload's keys when this was planned. */
  before: Record<string, unknown>
  display: PlanningChangeLine[]
  /** Stamped when a create is applied. */
  created_object_id: string | null
  /** Optional per-change implementation date. */
  planned_for: string | null
  /** planned_for, else the task's due date. */
  effective_date: string | null
  state: PlanningPlannedChangeState
  note: string
  /** True when values this change touches moved since it was planned. */
  stale: boolean
  created_by_username: string | null
  applied_at: string | null
  applied_by_username: string | null
  /** Set on a link between two sites: the far site that accepts it. */
  far_site_id?: string | null
  link?: SiteLinkInfo | null
}

/** Changes prepared together and merged in one step
 * (docs/features/change-sets.md). */
export type ChangeSetState =
  "open" | "submitted" | "approved" | "merged" | "undone" | "closed"

export interface ChangeSet {
  id: string
  name: string
  description: string
  state: ChangeSetState
  state_label: string
  counts: {
    create: number
    update: number
    delete: number
    restore: number
    /** By an undo, of what it would delete. */
    kept: number
  }
  /** Of an undo, or of merging again after one (`redo`): the set it belongs
   * to, where a person goes on. */
  origin: { id: string; name: string } | null
  redo: boolean
  undone_at: string | null
  undone_by_username: string | null
  /** Of a merged set, on its own page: what is next, undoing it or (`redo`)
   * merging it again; until when, or why not; and the one being prepared. */
  undo: {
    redo: boolean
    blocked: string
    until: string | null
    open: { id: string; name: string; state_label: string } | null
  } | null
  revision: number
  /** The last review still describes the set. */
  reviewed: boolean
  reviewed_at: string | null
  created_by: number | null
  created_by_username: string | null
  /** What proposed it, when that was not a person. */
  proposer: { kind: "token" | "script" | "assistant"; name: string } | null
  submitted_at: string | null
  submitted_by_username: string | null
  approved_at: string | null
  approved_by_username: string | null
  merged_at: string | null
  merged_by_username: string | null
  /** Why it was merged without the approval the tenant asks for. */
  merge_reason: string
  closed_at: string | null
  created_at: string
  updated_at: string
  /** How many times it was sent back. */
  sent_back: number
  /** Went live without the approval it needed. */
  unapproved: boolean
  /** Site names, in a list asked for with `?sites=1`; else null. */
  sites: string[] | null
  /** What the people who approve go by, besides the changes. */
  risk: ChangeSetRisk
  planned_from: string | null
  planned_to: string | null
  impact: string
  rollback: string
  change_number: string
  change_url: string
  /** Whom it is told to when it is approved, besides the people at its
   * sites; null in a list. */
  tell:
    | {
        kind: "u" | "g"
        id: number
        name: string
        avatar: UserAvatarInfo | null
      }[]
    | null
}

/** Empty: nobody chose one, which a rule counts as high. */
export type ChangeSetRisk = "" | "low" | "medium" | "high"

export type ApprovalKind = "technical" | "business"

/** One line of what a set needs, with who gave it. */
export interface ChangeSetAsk {
  kind: ApprovalKind
  label: string
  people: number
  /** Only from this group; "" for anybody with the right. */
  group: string
  why: string[]
  given: {
    by: string
    by_id: number | null
    at: string
    comment: string
  }[]
  /** Nobody is left to give it: why, and what the reader can do. */
  stuck: ApprovalStuck | null
}

/** Why an approval can't be given by enough people. */
export interface ApprovalStuck {
  text: string
  kind: ApprovalKind | null
  group: { id: number; name: string } | null
  /** What the reader may do about it: give the group the right to approve,
   * its first rights here, or add people. */
  fixes: ("allow" | "rights" | "people")[]
  /** Who can, when the reader may not. */
  ask: string
}

/** What a set has to say before a business approval. */
export type ChangeSetField =
  "description" | "risk" | "planned" | "impact" | "rollback" | "change_number"

/** `/api/change-sets/rules/`: when change sets need approval. */
export interface ApprovalRule {
  id: string
  when: "always" | "sites" | "types" | "tags" | "roles" | "risk" | "deletes"
  match: string[]
  technical: number
  business: number
  technical_group: number | null
  business_group: number | null
  condition: string
  technical_group_name: string
  business_group_name: string
  /** What it is about that is gone, so that it counts for every set. */
  problem: string
  stuck: ApprovalStuck[]
}

/** How many people can give each approval. */
export interface ApprovalAble {
  technical: number
  business: number
  /** The approvals nobody but the reader can give. */
  only_you: ApprovalKind[]
}

export interface ApprovalRuleOptions {
  types: { value: string; label: string }[]
  groups: (ApprovalAble & {
    id: number
    name: string
    /** It has a right of any kind in this tenant. */
    here: boolean
    /** The other tenant the local IT setup made it for, or "". */
    made_for: string
  })[]
  anybody: ApprovalAble
  /** The group the caller may have made for those who only decide. */
  group_to_make: string | null
}

export interface ChangeSetConflict {
  field: string
  label: string
  was: string
  live: string
  yours: string
}

export interface ChangeSetChange {
  id: string
  kind: "create" | "update" | "delete" | "restore"
  object_type: string
  type_label: string
  object_id: string | null
  name: string
  display: PlanningChangeLine[]
  added_by: string | null
  added_at: string
  /** What the last review said; null while there is no current one. */
  status: "ok" | "conflict" | "error" | "waiting" | "kept" | null
  /** In an undo: a new object that stays. Because somebody chose so, with
   * what it keeps (`also`), or because it is needed (`for`). */
  kept: { chosen: boolean; also?: string; for?: string } | null
  errors: string[]
  conflicts: ChangeSetConflict[]
  /** What an undo says about it besides: links it puts back too. */
  notes: string[]
  /** What does not come back with a deleted object. */
  lost: string[]
  /** Two or three telling things about what is added or deleted, in words. */
  facts: string[]
  /** Of a new cable: the devices at its ends. */
  between: string[]
  /** Its type, several of them, in a sentence: "cables". */
  type_many: string
  /** The site it is at, or "". */
  site: string
  /** What comes or goes with it: a switch's interfaces. */
  also: { label: string; count: number }[]
}

/** One compliance rule and one object a change would move
 * (compliance/whatif.py). */
export interface RuleCheckRow {
  rule_id: string
  rule: string
  severity: ComplianceSeverity
  /** The rule stops a merge. */
  blocks: boolean
  object_type: string
  /** Null when the reader may not view it. */
  object_id: string | null
  object: string
  /** False for an object the change makes. */
  live: boolean
  detail: string
}

/** What a change would do to the compliance rules, before it is live. */
export interface RuleChecks {
  failing: RuleCheckRow[]
  /** Could be told before, and no longer. */
  unsure: RuleCheckRow[]
  fixed: RuleCheckRow[]
  /** How many of `failing` stop the merge. */
  blocked: number
  hidden: number
  /** Blocking rules that could not be judged. */
  skipped: { rule: string; reason: string }[]
  partial: boolean
  may_override?: boolean
}

/** What two change sets both change (`/api/change-sets/<id>/compare/`). */
export interface ChangeSetCompare {
  with: { id: string; name: string }
  objects: {
    object_type: string
    object_id: string
    name: string
    here: "update" | "delete"
    there: "update" | "delete"
    /** The fields both change. */
    fields: { name: string; label: string }[]
    /** Merging both ends in a conflict. */
    clash: boolean
  }[]
  hidden: number
}

export interface ChangeSetChanges {
  changes: ChangeSetChange[]
  /** Changes on objects the reader can't see. */
  hidden: number
  /** Reviewed, and changed since. Then `review` is null. */
  outdated?: { at: string | null; by: string } | null
  review: {
    ok: boolean
    errors: string[]
    counts: ChangeSet["counts"] & { problems: number; waiting: number }
    token: string | null
    seconds: number | null
    /** A choice was made since: it has to be reviewed again. */
    stale: boolean
    at: string
    by: string | null
    /** Compliance rules it would move; null when there are none. */
    rules?: RuleChecks | null
  } | null
  approval: {
    /** A rule asks for approval of this set. */
    required: boolean
    met: boolean
    /** Some rules can tell only once it is reviewed. */
    later: boolean
    /** Why the reader can't give the technical approval; "" when they can. */
    blocked: string
    /** The business approval is asked for, and why the reader can't give it. */
    business: boolean
    business_blocked: string
    /** The approvals the reader gave and can withdraw. */
    mine: ApprovalKind[]
    may_send_back: boolean
    /** The reader made the set or worked on it. */
    worked: boolean
    /** A mark of the risk, time and texts shown; sent back with a decision. */
    plan: string
    missing: ChangeSetField[]
    /** Now is not the time it is approved for. */
    outside: boolean
    asks: ChangeSetAsk[]
  }
  /** What it does, for whoever doesn't read the changes. */
  plainly: string[]
  /** The sites it changes something at; `shared`: also what is at no site. */
  sites: { names: string[]; shared: boolean }
  /** The reported problems it is linked to; `hidden`: how many more. */
  problems?: {
    seen: { id: string; number: string; status: string; name: string }[]
    hidden: number
  }
  /** Of an undo or merging again: what it does to which objects. */
  in_words: string[]
  /** A large undo is reviewed and approved in the background: the reader's
   * run that is going on. */
  run: {
    id: string
    approves: boolean
    done: number
    total: number
    state: BackgroundRun["state"]
  } | null
  events: ChangeSetEvent[]
  /** Other open sets that change objects this one changes too. */
  others: { id: string; name: string; objects: number }[]
}

export interface ChangeSetEvent {
  id: string
  kind:
    | "submitted"
    | "approved"
    | "approved_business"
    | "sent_back"
    | "withdrawn"
    | "merged"
    | "merged_unapproved"
    | "past_rule"
    | "outside_window"
    | "closed"
    | "reopened"
    | "undone"
    | "merged_again"
  label: string
  by: string
  by_id: number | null
  comment: string
  /** Somebody took their own approval back; the comment is theirs. */
  own?: boolean
  at: string
  /** The change set that undid it or merged it again. */
  round: { id: string; name: string } | null
}

/** A cable proposed between two sites (docs/features/planning.md#links-between-sites). */
export interface SiteLinkInfo {
  near_site: { id: string; name: string }
  far_site: { id: string; name: string }
  /** The reader may accept or reject it now. */
  can_accept: boolean
  /** The reader is at the proposing site and may withdraw it. */
  can_withdraw: boolean
  rejected_by: string | null
  reject_reason: string
}

export interface PlanningPerson {
  /** Null for somebody whose name the reader may not see. */
  id: number | null
  username: string
  display_name: string
}

export type PlannedKind = "change" | "delivery" | "maintenance" | "task"

/** One row of `/api/planning/planned/`. */
export interface PlannedRow {
  kind: PlannedKind
  id: string
  date: string | null
  late: boolean
  title: string
  state: { name: string; color: string } | null
  site: { id: string; name: string } | null
  person: PlanningPerson | null
  change?: {
    kind: PlanningPlannedChangeKind
    object_type: string
    object_id: string | null
    object_name: string
    display: PlanningChangeLine[]
    task: string | null
    task_title: string
    board: string | null
    note: string
    link?: SiteLinkInfo | null
  }
  task?: {
    board: string
    board_name: string
    priority: PlanningPriority
    due_date: string | null
    assignees: string[]
  }
  delivery?: {
    numid: number | null
    state: string
    from_name: string
    to_name: string
  }
  maintenance?: {
    kind: "maintenance" | "outage"
    provider_name: string
    starts_at: string
    ends_at: string | null
    impact_count: number
  }
}

export interface PlannedPage {
  count: number
  late: number
  /** Rows per kind under every other filter, for the kind filter. */
  kinds: Record<PlannedKind, number>
  page: number
  page_size: number
  results: PlannedRow[]
}

/** `/api/planning/planned-changes/apply-many/` - one row per id. */
export interface ApplyManyRow {
  id: string
  ok: boolean
  error: string
  stale?: boolean
  label?: string
  object_type?: string
  object_id?: string | null
  display?: PlanningChangeLine[]
  /** Preview: the compliance rules it would move; null when not checked. */
  rules?: RuleChecks | null
}

/** A candidate task assignee, from /api/planning/assignable-users/. Gated on
 * task rights rather than user-administration rights, so email is only filled
 * in for callers who may already read users. */
export interface PlanningAssignableUser {
  id: number
  username: string
  display_name: string
  email: string
  avatar?: UserAvatarInfo
}

/** `/api/planning/assignable-groups/` - teams a task can be queued on. */
export interface PlanningAssignableGroup {
  id: number
  name: string
  member_count: number
}

export interface PlanningMilestone {
  id: string
  board: string
  name: string
  due_date: string | null
  color: string
  weight: number
  task_count: number
}

export interface PlanningTask {
  id: string
  board: string
  board_name: string
  status: string
  status_name: string
  status_color: string
  /** The status row's meaning - "completed"/"cancelled" are closed. */
  status_group: PlanningSemanticGroup
  title: string
  description: string
  priority: PlanningPriority
  assignees: number[]
  assignee_detail: PlanningAssignee[]
  /** ITSM "assignment group": the team queue owning this task. */
  assigned_group: number | null
  assigned_group_name: string | null
  labels: string[]
  label_detail: PlanningLabel[]
  milestone: string | null
  milestone_name: string | null
  milestone_due: string | null
  start_date: string | null
  start_time: string | null
  due_date: string | null
  due_time: string | null
  weight: number
  links: PlanningTaskLink[]
  planned_changes: PlanningPlannedChange[]
  created_at: string
  updated_at: string
}

/** A linked task past its due moment that is the caller's work - the overdue
 * warning on an object's page. The server decides "mine" and drops dismissed
 * ones. */
export interface PlanningOverdueTask {
  id: string
  board: string
  board_name: string
  title: string
  status_name: string
  status_color: string
  priority: PlanningPriority
  due_date: string
  due_time: string | null
}

// ─── Circuits ──────────────────────────────────────────────────────────
export interface ProviderOption {
  id: string
  name: string
  slug: string
  /** `#rrggbb`, or blank (#540). */
  color?: string
}

export interface Provider extends BusinessHoursReads {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  name: string
  slug: string
  color: string
  account: string
  portal_url: string
  noc_email: string
  noc_phone: string
  support_contract: string
  support_phone: string
  account_manager: ContactMini | null
  account_manager_name: string
  comments: string
  circuit_count: number
  network_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface ProviderWritePayload {
  name: string
  slug?: string
  color?: string
  account?: string
  portal_url?: string
  noc_email?: string
  noc_phone?: string
  support_contract?: string
  support_phone?: string
  account_manager_id?: string | null
  account_manager_name?: string
  business_hours?: BusinessHours
  business_hours_tz?: string
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export interface CircuitTypeOption {
  id: string
  name: string
  slug: string
  color: string
}

export interface CircuitType {
  id: string
  numid: number | null
  name: string
  slug: string
  color: string
  description: string
  circuit_count: number
  created_at: string
  updated_at: string
}

export interface CircuitTypeWritePayload {
  name: string
  slug?: string
  color?: string
  description?: string
}

export type CircuitStatus =
  | "planned"
  | "provisioning"
  | "active"
  | "offline"
  | "deprovisioning"
  | "decommissioned"

export interface ProviderNetworkOption {
  id: string
  name: string
}

export interface ProviderNetwork {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  name: string
  provider: ProviderOption
  service_id: string
  description: string
  /** Its own colour; blank takes the provider's (#540). */
  color: string
  /** What the maps paint it: its own colour, else its provider's. */
  effective_color: string
  comments: string
  circuit_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface ProviderNetworkWritePayload {
  name: string
  provider_id: string
  service_id?: string
  description?: string
  color?: string
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export type CircuitTermSide = "A" | "Z"

export interface CircuitTermination {
  connected_to?: {
    kind: string
    id: string
    name: string
    device: { id: string; name: string }
  } | null
  id: string
  /** The owning circuit, so an end can label itself away from its circuit. */
  circuit?: { id: string; numid: number | null; cid: string }
  term_side: CircuitTermSide
  /** The cable landing on this end, or null - a circuit end is a cable
   * endpoint like a port is (#118). */
  cable?: CableMini | null
  site: SiteOption | null
  provider_network: ProviderNetworkOption | null
  /** The VM interface this end lands on instead of a cabled device port
   * (#432); never both. */
  vm_interface?: {
    id: string
    name: string
    vm: { id: string; name: string }
  } | null
  port_speed_kbps: number | null
  upstream_speed_kbps: number | null
  xconnect_id: string
  pp_info: string
  description: string
  created_at: string
  updated_at: string
}

export interface CircuitTerminationWritePayload {
  circuit_id: string
  term_side: CircuitTermSide
  site_id?: string | null
  provider_network_id?: string | null
  vm_interface_id?: string | null
  port_speed_kbps?: number | null
  upstream_speed_kbps?: number | null
  xconnect_id?: string
  pp_info?: string
  description?: string
}

export interface Circuit {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  cid: string
  provider: ProviderOption
  type: CircuitTypeOption | null
  status: StatusMini | null
  install_date: string | null
  termination_date: string | null
  commit_rate_kbps: number | null
  terminations: CircuitTermination[]
  description: string
  comments: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

// ─── Support & warranty coverage (#421) ────────────────────────────────

/** A device's coverage: covered · expiring · expired · none (not covered). */
export type CoverageStatus = "covered" | "expiring" | "expired" | "none"
/** A contract's own state against the tenant's warning window. */
export type ContractState = "active" | "expiring" | "expired"

/** `coverage` on every device row. `end` null = open-ended or none. */
export interface DeviceCoverageBrief {
  status: CoverageStatus
  end: string | null
  contracts: number
}

export interface SupportContract {
  id: string
  numid: number | null
  manufacturer: { id: string; name: string }
  contract_number: string
  service_level: string
  start_date: string | null
  /** Last covered day; null = open-ended. */
  end_date: string | null
  state: ContractState
  reseller: string
  /** Money: absent for a caller without `view_cost`. */
  cost?: number | null
  currency?: string
  portal_url: string
  renewal_notes: string
  description: string
  notify_channels: { id: string; name: string }[]
  device_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  permissions?: { change: boolean; delete: boolean }
  created_at: string
  updated_at: string
}

export interface SupportContractWritePayload {
  manufacturer_id: string
  contract_number: string
  service_level?: string
  start_date?: string | null
  end_date?: string | null
  reseller?: string
  cost?: number | null
  currency?: string
  portal_url?: string
  renewal_notes?: string
  description?: string
  notify_channel_ids?: string[]
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

/** POST /api/support-coverage/bulk-add/ result. */
export interface CoverageBulkAddResult {
  created: number
  existing: number
  matched: number
  unmatched: string[]
  ambiguous: string[]
}

export interface DeviceCoverageContract {
  id: string
  contract_number: string
  manufacturer: { id: string; name: string }
  service_level: string
  start_date: string | null
  end_date: string | null
  state: ContractState
}

/** GET /api/devices/<id>/coverage/ */
export interface DeviceCoverage {
  status: CoverageStatus
  /** Start of the contract that sets the end, when you may view it; null
   * for a warranty, a hidden contract or one without a start (#436). */
  start: string | null
  end: string | null
  warranty_end: string | null
  warning_days: number
  contracts: DeviceCoverageContract[]
  /** Contracts covering the device that the caller may not view. */
  hidden_contracts: number
  flags: { code: "contract_after_eol" | "eol_under_contract"; label: string }[]
}

// ─── Lifecycle overview (#436) ─────────────────────────────────────────

/** Where a lifecycle row's end comes from. `software` is installed
 * software: one row per install. */
export type LifecycleSource =
  "hardware" | "os" | "coverage" | "software" | "module"
/** A fitted module with a date to be replaced by. */
export type ModuleDueStatus = "fitted" | "due_soon" | "due"
/** The fixed bucket of a row's end, the same scale for every source. */
export type LifecycleWindow = "past" | "d90" | "d180" | "y1" | "later" | "none"

/** GET /api/lifecycle/ - one row per object per source. */
export interface LifecycleRow {
  object: { id: string; name: string; kind: "device" | "virtualmachine" }
  source: LifecycleSource
  /** Device type, platform, contract (`id` null and named "Contract" when
   * you may not view it) or the warranty; null when nothing covers it. */
  item: {
    type:
      | "devicetype"
      | "platform"
      | "supportcontract"
      | "warranty"
      | "application"
      | "moduletype"
    id: string | null
    name: string
    /** OS and software rows: "entered" or the end-of-life source. */
    date_source?: string | null
    /** Software rows: the application, its version and the install. */
    application?: string
    version?: string
    install?: string
    /** Module rows: the bay it is in. */
    bay?: string
  } | null
  /** Hardware and OS: an EolStatus; coverage: a CoverageStatus. */
  status: EolStatus | CoverageStatus | ModuleDueStatus
  start: string | null
  end: string | null
  /** Negative once the end has passed; null without a date. */
  days_left: number | null
  window: LifecycleWindow
  site: { id: string; name: string } | null
  role: { id: string; name: string; color: string } | null
  tenant: { id: string; name: string }
  manufacturer: { id: string; name: string } | null
  tags: Tag[]
}

export interface LifecycleOverview {
  results: LifecycleRow[]
  /** Every row the request reached, the undated ones included. */
  counts: Record<LifecycleWindow, number>
  windows: { eol_warning_days: number; coverage_warning_days: number }
  eol_enabled: boolean
}

/** Where a device's or VM's software version came from (#451). */
export type SoftwareVersionSource =
  | ""
  | "manual"
  | "snmp"
  | "virtualization"
  | "oxidized"
  | "import"
  | "discovery"
  | "catalyst"

export type SoftwareTargetState = "on" | "off" | "unknown"

/** The version a device or VM should run (#395), and whether it does. */
export interface SoftwareTarget {
  version: string
  state: SoftwareTargetState
  platform: { id: string; name: string }
  /** What the target names; empty = the platform's own target version. */
  matches: ("device_type" | "role" | "site")[]
}

export type PlatformVersionStatus = "approved" | "not_approved"

/** GET /api/platform-versions/?platform= */
export interface PlatformVersion {
  id: string
  platform: { id: string; name: string }
  version: string
  status: PlatformVersionStatus
  checksum: string
  /** Told by the checksum's length. */
  checksum_type: "" | "md5" | "sha1" | "sha256" | "sha512"
  file_address: string
  release_notes_url: string
  note: string
  created_at: string
  updated_at: string
}

export interface PlatformVersionWritePayload {
  platform_id: string
  version: string
  status: PlatformVersionStatus
  checksum: string
  file_address: string
  release_notes_url: string
  note: string
}

/** GET /api/platform-targets/?platform= */
export interface PlatformTarget {
  id: string
  platform: { id: string; name: string }
  device_type: { id: string; name: string } | null
  role: { id: string; name: string; color: string } | null
  site: { id: string; name: string } | null
  version: string
  created_at: string
  updated_at: string
}

export interface PlatformTargetWritePayload {
  platform_id: string
  device_type_id: string | null
  role_id: string | null
  site_id: string | null
  version: string
}

/** Devices or VMs of a platform by state; `unknown` has no version. */
export interface PlatformSoftwareCounts {
  on: number
  off: number
  unknown: number
  no_target: number
}

/** GET /api/platforms/<id>/software/ */
export interface PlatformSoftware {
  devices: PlatformSoftwareCounts
  virtual_machines: PlatformSoftwareCounts
  running: { version: string; devices: number; virtual_machines: number }[]
}

/** One row of GET /api/lifecycle/versions/ (#451): a platform and version
 * with its device and VM counts. */
export interface SoftwareVersionRow {
  platform: { id: string; name: string; target_version: string } | null
  /** "" for objects with no version recorded. */
  version: string
  devices: number
  virtual_machines: number
  /** False when any of them is off target; null without a version or target. */
  on_target: boolean | null
  on_target_count: number
  off_target_count: number
  /** Count per source; "none" for no source. */
  sources: Partial<Record<Exclude<SoftwareVersionSource, ""> | "none", number>>
}

export interface SoftwareVersionFacet {
  id: string | null
  name: string
  count: number
  color?: string
}

/** GET /api/lifecycle/versions/?site=&platform=&role= */
export interface SoftwareVersionSummary {
  results: SoftwareVersionRow[]
  facets: {
    site: SoftwareVersionFacet[]
    platform: SoftwareVersionFacet[]
    role: SoftwareVersionFacet[]
  }
}

/** GET /api/devices/coverage-summary/?site=&manufacturer= */
export interface SupportCoverageSummary {
  warning_days: number
  total: number
  counts: Record<CoverageStatus, number>
  ending: {
    id: string
    contract_number: string
    manufacturer: { id: string; name: string }
    end_date: string
    state: ContractState
    device_count: number
  }[]
}

export interface CircuitWritePayload {
  cid: string
  provider_id: string
  type_id?: string | null
  status_id?: string | null
  install_date?: string | null
  termination_date?: string | null
  commit_rate_kbps?: number | null
  description?: string
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Power ─────────────────────────────────────────────────────────────
export interface PowerPanelOption {
  id: string
  name: string
}

export interface PowerPanel {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  name: string
  site: SiteOption | null
  location: { id: string; name: string } | null
  /** The UPS it is supplied from; null also when you may not view it. */
  ups?: { id: string; name: string } | null
  comments: string
  feed_count: number
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface PowerPanelWritePayload {
  name: string
  site_id: string
  location_id?: string | null
  ups_id?: string | null
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

export type PowerFeedStatus = "planned" | "active" | "offline" | "failed"
export type PowerFeedType = "primary" | "redundant"
export type PowerSupply = "ac" | "dc"
export type PowerPhase = "single" | "three"

export type PowerSide = "" | "A" | "B"
export interface PowerFeed {
  /** Documents attached; detail reads only (#545). */
  document_count?: number
  id: string
  numid: number | null
  name: string
  power_panel: PowerPanelOption
  rack: { id: string; name: string } | null
  status: StatusMini | null
  type: PowerFeedType
  type_display: string
  supply: PowerSupply
  supply_display: string
  phase: PowerPhase
  phase_display: string
  /** Side of a redundant supply; "" = not recorded. */
  side: PowerSide
  voltage: number | null
  amperage: number | null
  max_utilization: number
  /** Distinct cables terminating on this feed. */
  cable_count: number
  comments: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface PowerFeedWritePayload {
  name: string
  power_panel_id: string
  rack_id?: string | null
  status_id?: string | null
  type?: PowerFeedType
  supply?: PowerSupply
  phase?: PowerPhase
  side?: PowerSide
  voltage?: number | null
  amperage?: number | null
  max_utilization?: number
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Cooling (#434) ────────────────────────────────────────────────────
export interface CoolingSourceOption {
  id: string
  name: string
}

/** A source's load: the heat of the racks its feeds reach (each once)
 * against its rating (`api/capacity.py cooling_source_capacity`). */
export interface CoolingSourceCapacity {
  /** The source's rated capacity (W); 0 without one. */
  available_w: number
  heat_allocated_w: number
  heat_maximum_w: number
  /** Racks the source's feeds reach. */
  racks: number
}

export interface CoolingSource {
  id: string
  numid: number | null
  name: string
  site: SiteOption | null
  location: { id: string; name: string } | null
  type: string
  type_display: string
  status: StatusMini | null
  /** "" when not recorded. */
  fluid: string
  fluid_display: string
  rated_capacity_w: number | null
  redundancy_group: string
  device: { id: string; name: string } | null
  comments: string
  feed_count: number
  capacity: CoolingSourceCapacity
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface CoolingSourceWritePayload {
  name: string
  site_id: string
  location_id?: string | null
  type?: string
  status_id?: string | null
  fluid?: string
  rated_capacity_w?: number | null
  redundancy_group?: string
  device_id?: string | null
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

/** A feed's load: its rack's heat against what the feed delivers - rated
 * capacity × max utilisation (`api/capacity.py cooling_feed_capacity`). */
export interface CoolingFeedCapacity {
  available_w: number
  rated_w: number
  heat_allocated_w: number
  heat_maximum_w: number
  /** A redundant feed is measured against the whole rack too. */
  redundant: boolean
  /** "intakes": the heat of the devices cooling intakes connect to the
   * feed, CDUs included; "rack": its rack's heat. */
  basis?: "intakes" | "rack"
  /** How many devices the intakes connect, on the "intakes" basis. */
  devices?: number | null
}

/** A feed's flow (#434): the summed max flow of the intakes on it against
 * its own flow rate, in L/min; null where not recorded. */
export interface CoolingFeedFlow {
  connected_lpm: number | null
  rated_lpm: number | null
  intakes: number
}

export type CoolingFeedType = "primary" | "redundant"

export interface CoolingFeed {
  id: string
  numid: number | null
  name: string
  source: CoolingSourceOption
  /** The source's site. */
  site: SiteOption | null
  rack: { id: string; name: string } | null
  status: StatusMini | null
  type: CoolingFeedType
  type_display: string
  rated_capacity_w: number | null
  /** Decimal strings, null when not recorded. */
  flow_rate_lpm: string | null
  supply_temp_c: string | null
  return_temp_c: string | null
  connector: string
  max_utilization: number
  comments: string
  capacity: CoolingFeedCapacity
  flow?: CoolingFeedFlow
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface CoolingFeedWritePayload {
  name: string
  source_id: string
  rack_id?: string | null
  status_id?: string | null
  type?: CoolingFeedType
  rated_capacity_w?: number | null
  flow_rate_lpm?: string | null
  supply_temp_c?: string | null
  return_temp_c?: string | null
  connector?: string
  max_utilization?: number
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Wireless ──────────────────────────────────────────────────────────
export interface WirelessLANGroupOption {
  id: string
  name: string
  slug: string
}

export interface WirelessLANGroup {
  id: string
  numid: number | null
  name: string
  slug: string
  description: string
  wlan_count: number
  created_at: string
  updated_at: string
}

export interface WirelessLANGroupWritePayload {
  name: string
  slug?: string
  description?: string
}

export type WirelessLANStatus =
  "active" | "reserved" | "disabled" | "deprecated"
export type WirelessAuthType =
  | ""
  | "open"
  | "owe"
  | "wep"
  | "wpa2-personal"
  | "wpa3-personal"
  | "wpa2-wpa3-personal"
  | "wpa2-enterprise"
  | "wpa3-enterprise"
  | "wpa2-wpa3-enterprise"
  | "wpa-personal"
  | "wpa-enterprise"
export type WirelessAuthCipher = "" | "auto" | "tkip" | "aes" | "gcmp-256"
/** Protected Management Frames (#177). */
export type WirelessPmf = "" | "disabled" | "optional" | "required"

export interface WirelessLAN {
  id: string
  numid: number | null
  ssid: string
  group: WirelessLANGroupOption | null
  status: StatusMini | null
  vlan: VLANOption | null
  auth_type: WirelessAuthType
  auth_type_display: string
  auth_cipher: WirelessAuthCipher
  auth_cipher_display: string
  pmf: WirelessPmf
  /** Whether a PSK is stored (#68). The value itself is never serialised -
   * fetch it from `POST /api/wireless-lans/{id}/reveal-psk/`. */
  psk_set: boolean
  description: string
  comments: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface WirelessLANWritePayload {
  ssid: string
  group_id?: string | null
  status_id?: string | null
  vlan_id?: string | null
  auth_type?: WirelessAuthType
  auth_cipher?: WirelessAuthCipher
  pmf?: WirelessPmf
  /** Write-only. Send only when setting or rotating it; omit to keep the
   * stored key, or send null to clear it. */
  psk?: string | null
  description?: string
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── VPN ───────────────────────────────────────────────────────────────
export interface TunnelGroupOption {
  id: string
  name: string
  slug: string
}

export interface TunnelGroup {
  id: string
  numid: number | null
  name: string
  slug: string
  description: string
  tunnel_count: number
  created_at: string
  updated_at: string
}

export interface TunnelGroupWritePayload {
  name: string
  slug?: string
  description?: string
}

export type IkeVersion = 1 | 2
export type IPSecEncryption =
  | "aes-128-cbc"
  | "aes-192-cbc"
  | "aes-256-cbc"
  | "aes-128-gcm"
  | "aes-256-gcm"
  | "3des-cbc"
export type IPSecAuth =
  "hmac-sha1" | "hmac-sha256" | "hmac-sha384" | "hmac-sha512" | "hmac-md5"

/** An additional key exchange (RFC 9370), named as the API names it. */
export type AdditionalKeyExchange = "ml-kem-512" | "ml-kem-768" | "ml-kem-1024"
export type KeyPolicy = "required" | "optional"

/** One row of `/api/ipsec-profiles/key-exchanges/`. */
export interface KeyExchangeMethod {
  number: number
  name: string
  /** "20 - NIST P-384" */
  label: string
  judgement: "weak" | "fine" | "quantum_safe"
  /** Its name in `additional_key_exchanges`; empty when it can't go there. */
  additional: string
}

export type QuantumSafetyValue =
  "quantum_safe" | "may_fall_back" | "classical" | "unknown"

/** The key exchange a profile documents, worked out on read (#583). */
export interface QuantumSafety {
  value: QuantumSafetyValue
  label: string
  reason: string
}

export interface IPSecProfileOption {
  id: string
  name: string
}

export interface IPSecProfile {
  id: string
  numid: number | null
  name: string
  ike_version: IkeVersion
  ike_version_display: string
  encryption: IPSecEncryption
  encryption_display: string
  authentication: IPSecAuth
  authentication_display: string
  dh_group: number
  dh_group_display: string
  /** Empty for a number that isn't on the list. */
  dh_group_judgement: KeyExchangeMethod["judgement"] | ""
  pfs_group: number | null
  pfs_group_display: string
  pfs_group_judgement: KeyExchangeMethod["judgement"] | ""
  sa_lifetime: number | null
  /** The IPsec (phase 2) settings; empty = same as IKE. */
  ipsec_encryption: IPSecEncryption | ""
  ipsec_encryption_display: string
  ipsec_authentication: IPSecAuth | ""
  ipsec_authentication_display: string
  ipsec_lifetime: number | null
  /** In order, after the DH group. IKEv2 only. */
  additional_key_exchanges: AdditionalKeyExchange[]
  additional_key_exchanges_display: string[]
  kem_policy: KeyPolicy | ""
  kem_policy_display: string
  /** Post-quantum pre-shared key (RFC 8784); empty = off. */
  ppk_policy: KeyPolicy | ""
  ppk_policy_display: string
  ppk_id: string
  /** As `psk_set`; the key comes from `reveal-ppk/`. */
  ppk_set: boolean
  quantum_safety: QuantumSafety
  /** Whether a pre-shared key is stored (#168). The key itself never rides
   * along: fetch it from `POST /api/ipsec-profiles/{id}/reveal-psk/`. */
  psk_set: boolean
  description: string
  tunnel_count: number
  created_at: string
  updated_at: string
}

export interface IPSecProfileWritePayload {
  name: string
  ike_version?: IkeVersion
  encryption?: IPSecEncryption
  authentication?: IPSecAuth
  dh_group?: number
  pfs_group?: number | null
  sa_lifetime?: number | null
  /** Write-only: a value stores the key, `null` clears it, omitting or
   * blank keeps what is stored. */
  psk?: string | null
  ipsec_encryption?: IPSecEncryption | ""
  ipsec_authentication?: IPSecAuth | ""
  ipsec_lifetime?: number | null
  additional_key_exchanges?: AdditionalKeyExchange[]
  kem_policy?: KeyPolicy | ""
  ppk_policy?: KeyPolicy | ""
  ppk_id?: string
  /** Write-only, as `psk`. */
  ppk?: string | null
  description?: string
}

export type TunnelStatus = "planned" | "active" | "disabled"
export type TunnelEncapsulation =
  "ipsec-tunnel" | "ipsec-transport" | "gre" | "ip-ip" | "wireguard"

export type TunnelTerminationRole = "peer" | "hub" | "spoke"

export interface TunnelTermination {
  id: string
  role: TunnelTerminationRole
  role_display: string
  interface: {
    id: string
    name: string
    device: { id: string; name: string }
  } | null
  vm_interface: {
    id: string
    name: string
    vm: { id: string; name: string }
  } | null
  outside_ip: { id: string; ip_address: string } | null
  /** WireGuard (a `wireguard` tunnel only). `private_key_ref` is a reference
   * - `<keychain:NAME>` or a path on the box - never the key. */
  listen_port: number | null
  public_key: string
  private_key_ref: string
  /** The addresses behind this end; the other ends route them to it. */
  allowed_ips: string[]
  endpoint_port: number | null
  persistent_keepalive: number | null
  /** The far end(s) this end talks to (detail reads only). */
  peers?: TunnelPeer[]
  created_at: string
  updated_at: string
}

export interface TunnelPeer {
  id: string
  device: string | null
  interface: string | null
  role: TunnelTerminationRole
  outside_ip: string | null
  endpoint_port: number | null
  endpoint: string | null
  public_key: string | null
  allowed_ips: string[]
  persistent_keepalive: number | null
}

export interface TunnelTerminationWritePayload {
  tunnel_id: string
  role?: TunnelTerminationRole
  interface_id?: string | null
  vm_interface_id?: string | null
  outside_ip_id?: string | null
  listen_port?: number | null
  public_key?: string
  private_key_ref?: string
  allowed_ips?: string[]
  endpoint_port?: number | null
  persistent_keepalive?: number | null
}

export interface Tunnel {
  id: string
  numid: number | null
  name: string
  status: StatusMini | null
  encapsulation: TunnelEncapsulation
  encapsulation_display: string
  tunnel_id: number | null
  group: TunnelGroupOption | null
  ipsec_profile: IPSecProfileOption | null
  quantum_safety: QuantumSafety
  /** How the two ends prove who they are; empty when nothing says. */
  sign_in: string
  terminations: TunnelTermination[]
  /** How fast the tunnel's path is, in kbps; null when unknown. The site map
   * shows it on the tunnel's line (#246) - nothing derives it. */
  capacity_kbps: number | null
  description: string
  comments: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface TunnelWritePayload {
  name: string
  status_id?: string | null
  encapsulation?: TunnelEncapsulation
  tunnel_id?: number | null
  group_id?: string | null
  ipsec_profile_id?: string | null
  capacity_kbps?: number | null
  description?: string
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── Webhooks ──────────────────────────────────────────────────────────
export type WebhookMethod = "POST" | "PUT" | "PATCH"

export interface Webhook {
  id: string
  name: string
  enabled: boolean
  object_types: string[]
  on_create: boolean
  on_update: boolean
  on_delete: boolean
  /** One message when an import is through. */
  on_import: boolean
  payload_url: string
  http_method: WebhookMethod
  http_content_type: string
  secret_set: boolean
  /** Headers are written and never read back - they carry Authorization
   *  values. The row says whether any are set and names them. */
  additional_headers_set: boolean
  additional_header_names: string[]
  ssl_verification: boolean
  created_at: string
  updated_at: string
}

export interface WebhookWritePayload {
  name: string
  enabled?: boolean
  object_types: string[]
  on_create?: boolean
  on_update?: boolean
  on_delete?: boolean
  on_import?: boolean
  payload_url: string
  http_method?: WebhookMethod
  http_content_type?: string
  secret?: string
  /** Text replaces the stored headers, "" keeps them, null clears them. */
  additional_headers?: string | null
  ssl_verification?: boolean
}

// ─── Config contexts ───────────────────────────────────────────────────
interface NamedRef {
  id: string
  name: string
}

export interface ConfigContext {
  id: string
  numid: number | null
  name: string
  weight: number
  is_active: boolean
  description: string
  data: Record<string, unknown>
  regions: { id: string; name: string; slug: string }[]
  sites: { id: string; name: string }[]
  device_roles: NamedRef[]
  platforms: NamedRef[]
  /** Match devices/VMs carrying any of these (the tenant's own) tags. */
  tags: Tag[]
  created_at: string
  updated_at: string
}

export interface ConfigContextWritePayload {
  name: string
  weight?: number
  is_active?: boolean
  description?: string
  data: Record<string, unknown>
  region_ids?: string[]
  site_ids?: string[]
  device_role_ids?: string[]
  platform_ids?: string[]
  tag_ids?: number[]
}

/** Where a rendered value came from: a matching context, or the object's own
 * local context data (always last). */
export type ConfigContextSource =
  | { kind: "context"; id: string; name: string; weight: number }
  | { kind: "local"; name: string }

/** Rendered config context for a device/VM (GET .../config-context/). */
export interface RenderedConfigContext {
  rendered: Record<string, unknown>
  /** Names of the matching contexts, in merge order. */
  applied: string[]
  /** Every source in merge order, local data last. */
  sources?: ConfigContextSource[]
}

// ─── Export templates ──────────────────────────────────────────────────
export interface ExportTemplate {
  id: string
  numid: number | null
  name: string
  object_type: string
  object_type_label: string
  description: string
  template_code: string
  mime_type: string
  file_extension: string
  as_attachment: boolean
  /** Where a bundle render lands this file on the device; blank falls back
   * to `<name>.<file_extension>`. Only meaningful for device templates. */
  target_path: string
  /** Read-only: `target_path`, or `<name>.<file_extension>` when blank. */
  bundle_path: string
  /** Read-only: `target_path` ends in `/` - one file per `{% file %}` block. */
  is_directory: boolean
  /** CLI check on a render (#465): `""` = from the platform, `off`, `ios`. */
  lint_family: ExportTemplateLintFamily
  /** Rendered lines the CLI check skips: fnmatch patterns or plain prefixes. */
  ignore_lint_patterns: string[]
  created_at: string
  updated_at: string
}

export type ExportTemplateLintFamily = "" | "off" | "ios"

/** One CLI-check warning on a rendered line. */
export interface CliLintWarning {
  line: number
  keyword: string
  message: string
  suggestion: string | null
}

/** `POST /api/export-templates/{id}/lint/` - `family` is `""` when the
 * template's platform has no known command list (no check ran). */
export interface CliLintResult {
  family: string
  family_label: string
  warnings: CliLintWarning[]
  /** Commands learned from this tenant's stored configs. */
  learned: number
}

/** One saved version of a template or script body, read back from the change
 * log (#465). `id` is the change-log entry, or `"current"` for the live text. */
export interface TextVersion {
  id: string
  at: string | null
  by: string
  action: "create" | "update" | "current"
  cause: string
  /** False when the change log holds no text for this entry. */
  text_kept: boolean
  sha256: string | null
  size: number | null
  lines: number | null
}

export interface TextVersionList extends Paginated<TextVersion> {
  current: TextVersion
  /** The live text matches the newest logged version. */
  current_logged: boolean
  /** The first version is still in the change log (nothing pruned). */
  history_complete: boolean
}

export interface TextVersionDetail extends TextVersion {
  text: string | null
  /** Unified diff from `against` to this version, with `?against=`. */
  diff?: string | null
  against?: TextVersion
}

/** `POST …/validate/`: the save-time Jinja syntax check on a draft. */
export interface TemplateCheck {
  ok: boolean
  error: { message: string; line: number | null } | null
}

export interface ExportTemplateWritePayload {
  name: string
  object_type: string
  description?: string
  template_code: string
  mime_type?: string
  file_extension?: string
  as_attachment?: boolean
  target_path?: string
  lint_family?: ExportTemplateLintFamily
  ignore_lint_patterns?: string[]
}

// ─── Config bundles ────────────────────────────────────────────────────
/** A device template as it appears inside a bundle. */
export interface ConfigBundleTemplate {
  id: string
  name: string
  object_type: string
  target_path: string
  bundle_path: string
  is_directory: boolean
}

/** The set of files a device role needs, rendered together. */
export interface ConfigBundle {
  id: string
  numid: number | null
  name: string
  description: string
  templates: ConfigBundleTemplate[]
  roles: { id: string; name: string; slug: string; color: string }[]
  created_at: string
  updated_at: string
}

export interface ConfigBundleWritePayload {
  name: string
  description?: string
  template_ids: string[]
  role_ids: string[]
}

/** What a push tool last put on the box for one rendered file. */
export interface DeviceRenderPushed {
  sha256: string
  at: string
  by: string
  source: string
  note: string
  has_output: boolean
}

/** One rendered file from GET /api/devices/<id>/render/. */
export interface DeviceRenderFile {
  path: string
  template: string
  template_id: string
  output: string
  sha256: string
  pushed: DeviceRenderPushed | null
  /** null = never pushed; true = the render differs from the last push. */
  drift: boolean | null
  /** Unified diff against the last push; may be empty. */
  diff: string
}

/** GET /api/devices/<id>/render/?template=<id> - one file, or for a
 * directory template (target path ending in `/`) one per file block. */
export type DeviceRenderResult = DeviceRenderFile | DeviceDirectoryRenderResult

/** A directory template's render: the files its `{% file %}` blocks wrote. */
export interface DeviceDirectoryRenderResult {
  template: string
  template_id: string
  /** The directory, ending in `/`. */
  path: string
  files: Record<string, DeviceRenderFile>
}

/** GET /api/devices/<id>/render/?bundle=<id|name|role> */
export interface DeviceBundleRenderResult {
  bundle: string
  files: Record<string, DeviceRenderFile>
}

// ─── Bulk import ───────────────────────────────────────────────────────
export interface ImportFieldInfo {
  name: string
  kind: string
  required: boolean
  natural_key?: boolean
}

export interface ImportResult {
  /** Null when a first look stopped before the end of a very large file. */
  total: number | null
  created: number
  updated?: number
  errors: { row: number; error: string; action?: string }[]
  dry_run: boolean
  /** False for a check, and when `only_if_valid` found an error. */
  imported?: boolean
  preview?: {
    row: number
    action: "create" | "update"
    key: string
    changes: Record<string, [unknown, unknown]>
  }[]
  /** Rows left when the answer had to stop, and the row to go on from. */
  not_processed?: number | null
  continue_from?: number | null
}

/** Long work the server does by itself: an import, a bulk delete. */
export interface BackgroundRun {
  id: string
  kind: string
  title: string
  object_type: string
  /** The one object it works on, when it is about one. */
  object_id?: string
  dry_run: boolean
  /** It wants every row to be fine, and is looking at them now. */
  checking: boolean
  state: "queued" | "running" | "done" | "cancelled" | "failed"
  /** Why a queued run has not started. */
  waiting: string
  total: number | null
  done: number
  /** Rows by outcome: created, updated, deleted, failed, skipped, exported. */
  counts: Record<string, number | undefined>
  /** "Stopped at row 3,398", with `detail` saying why. */
  stopped_at: string
  detail: string
  cancelling: boolean
  input_name: string
  output_name: string
  output_size: number
  started_by: string
  started_by_id?: number | null
  mine: boolean
  created_at: string
  started_at: string | null
  finished_at: string | null
  files_until: string | null
  can_download: boolean
  can_download_failed: boolean
  can_continue: boolean
  /** Continuing it begins at the beginning. */
  starts_over?: boolean
}

export interface BackgroundRunDetail extends BackgroundRun {
  /** The first failed rows; a bulk edit or delete names the object it left. */
  issues: { row: number; error: string; name?: string; id?: string }[]
}

const RUNS = "/api/background-runs/"

export const backgroundRuns = (query = "") =>
  api<{ results: BackgroundRun[] }>(`${RUNS}${query}`).then((r) => r.results)

export const backgroundRun = (id: string) =>
  api<BackgroundRunDetail>(`${RUNS}${id}/`)

export const backgroundRunAction = (id: string, act: "cancel" | "continue") =>
  api<BackgroundRun>(`${RUNS}${id}/${act}/`, { method: "POST" })

/** The file a run made, or the rows it could not do. */
export const backgroundRunFile = (
  id: string,
  file: "download" | "failed-rows"
) => `${RUNS}${id}/${file}/`

// ─── Round-trip export/import (generic, any IO-capable type) ─────────────
export interface IOTypeMeta {
  slug: string
  label: string
  group: string
  natural_key: string[]
  can_export: boolean
  can_import: boolean
}

export interface IOFields {
  fields: ImportFieldInfo[]
  columns: string[]
  natural_key: string[]
}

export type IOFormat = "csv" | "xlsx" | "json"

/** Round-trip export as a file to save: `ids` for chosen rows, `filter` by
 * model field (`{ prefix: prefixId }` for a prefix's IPs), neither for every
 * row. Fetched, not linked: a failed export then shows its reason. POSTed: a
 * selection can run to more ids than a URL holds (a few hundred UUIDs pass
 * the proxy's 8 KB request-line limit). A large one is made in the background
 * and answers with that run. */
export async function ioExportFile(
  slug: string,
  opts: { fmt: IOFormat; ids?: string[]; filter?: Record<string, string> }
): Promise<{ blob: Blob; filename: string } | { run: BackgroundRun }> {
  assertLiveFile()
  const path = `/api/io/${slug}/export/`
  const filter = Object.fromEntries(
    Object.entries(opts.filter ?? {}).filter(([, v]) => v)
  )
  const res = await fetch(path, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", "X-CSRFToken": getCsrf() },
    body: JSON.stringify({
      ...filter,
      fmt: opts.fmt,
      ids: opts.ids,
      background: true,
    }),
  })
  if (res.status === 401) onUnauthorized?.()
  if (!res.ok) throw await apiErrorOf(res, path)
  if (res.status === 202) return (await res.json()) as { run: BackgroundRun }
  const named = /filename="([^"]+)"/.exec(
    res.headers.get("Content-Disposition") ?? ""
  )
  return {
    blob: await res.blob(),
    filename: named?.[1] ?? `${slug}.${opts.fmt}`,
  }
}

/** Filters for the CycloneDX SBOM (`/api/sbom/`): ids per filter. */
export interface SbomFilter {
  site?: string[]
  tag?: string[]
  role?: string[]
  device?: string[]
  virtual_machine?: string[]
  /** Add the CycloneDX `vulnerabilities` section (#451). */
  vex?: boolean
}

/** The CycloneDX SBOM URL for a GET download (a site's, a few hosts'). */
export function sbomUrl(filter: SbomFilter = {}): string {
  const p = new URLSearchParams()
  for (const [k, ids] of Object.entries(filter)) {
    if (typeof ids === "boolean") {
      if (ids) p.set(k, "1")
    } else if (ids?.length) p.set(k, ids.join(","))
  }
  const q = p.toString()
  return q ? `/api/sbom/?${q}` : "/api/sbom/"
}

/** The CycloneDX SBOM as a file to save. POSTed: a list's filtered rows can
 * run to more ids than a URL holds. */
export async function sbomFile(
  filter: SbomFilter
): Promise<{ blob: Blob; filename: string }> {
  assertLiveFile()
  const path = "/api/sbom/"
  const res = await fetch(path, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", "X-CSRFToken": getCsrf() },
    body: JSON.stringify(filter),
  })
  if (res.status === 401) onUnauthorized?.()
  if (!res.ok) throw await apiErrorOf(res, path)
  const named = /filename="([^"]+)"/.exec(
    res.headers.get("Content-Disposition") ?? ""
  )
  return { blob: await res.blob(), filename: named?.[1] ?? "sbom.cdx.json" }
}

export const ioFields = (slug: string) =>
  api<IOFields>(`/api/io/${slug}/fields/`)

export interface ImportOptions {
  dry_run: boolean
  /** Check every row first; import nothing when one has an error. */
  only_if_valid?: boolean
  /** Stop after this many rows. */
  limit?: number
  /** First row to import, counted from 1. */
  start_row?: number
  /** Let a large file run by itself; the answer is then its `run`. */
  background?: boolean
}

/** Import a file, or pasted csv/json text. */
export function ioImport(
  slug: string,
  source:
    | { format: "csv" | "json"; content: string; filename?: string }
    | { file: File },
  opts: ImportOptions
): Promise<ImportResult | { run: BackgroundRun }> {
  let body: FormData | string
  if ("file" in source) {
    body = new FormData()
    body.append("file", source.file)
    for (const [k, v] of Object.entries(opts))
      if (v !== undefined) body.append(k, String(v))
  } else body = JSON.stringify({ ...source, ...opts })
  return api(`/api/io/${slug}/import/`, { method: "POST", body })
}

// ─── API tokens (runner auth) ──────────────────────────────────────────
/** What an API token, a script or an assistant may write. */
export type WriteMode = "full" | "propose" | "read"

export interface ApiToken {
  id: string
  name: string
  tenant: { id: string; name: string }
  prefix: string
  scope: WriteMode
  /** What it may do now: `scope`, or less when the tenant allows less. */
  mode: WriteMode
  /** `run` tokens are platform-minted and never listed here. */
  kind: "user" | "run"
  /** Allowed to read stored secrets, and whether it can now: the token's mode,
   * the tenant or the install may say otherwise. */
  reads_secrets: boolean
  secrets_now: boolean
  last_used_at: string | null
  expires_at: string | null
  is_expired: boolean
  created_at: string
}

/** Create response - `key` is present only here, once. */
export interface ApiTokenCreated extends ApiToken {
  key: string
}

// ─── Secret-store providers (Settings → Security) ──────────────────────
export interface SecretStoreField {
  name: string
  label: string
  type: "text" | "password" | "checkbox"
  placeholder?: string
  hint?: string
  default?: string | boolean
  /** Password fields: the deployment-settings boolean saying one is stored. */
  set_flag?: string
  /** Text fields: shown in place of the hint while the value is http://. */
  warn_http?: string
}

export interface SecretStoreProvider {
  kind: string
  label: string
  description: string
  fields: SecretStoreField[]
}

// ─── Automation targets + deploy (Phase 2) ─────────────────────────────
export type AutomationKind = "awx" | "webhook" | "script"

export interface AutomationTarget {
  id: string
  name: string
  kind: AutomationKind
  kind_display: string
  enabled: boolean
  base_url: string
  /** The script a `script` target runs. */
  script: string | null
  script_name: string | null
  job_template_id: string
  token_set: boolean
  /** Takes results signed over the body alone, from before 0.23. */
  accept_old_signature: boolean
  /** When a result last came with that signature. */
  old_signature_at: string | null
  ssl_verify: boolean
  extra_vars: Record<string, unknown>
  auto_on_change: boolean
  /** The scheduled drift check starts it for every device. */
  drift_check: boolean
  object_types: string[]
  created_at: string
  updated_at: string
}

export interface AutomationTargetWritePayload {
  name: string
  kind: AutomationKind
  enabled?: boolean
  base_url: string
  script?: string | null
  job_template_id?: string
  token?: string
  accept_old_signature?: boolean
  ssl_verify?: boolean
  extra_vars?: Record<string, unknown>
  auto_on_change?: boolean
  drift_check?: boolean
  object_types?: string[]
}

export interface DeployRun {
  id: string
  target: string | null
  target_name: string
  target_kind: AutomationKind | null
  event: string
  /** The dispatched ids; the key keeps its name for compatibility. */
  device_ids: string[]
  /** What the ids are: "device", or "virtualmachine" for a provision. */
  object_type?: string
  status: DeployRunStatus
  detail: string
  created_at: string
  finished_at: string | null
  attempt: number
  retry_of: string | null
  can_retry: boolean
  duration_ms: number | null
  /** The script run a `script` target started; its end sets the status. */
  script_run: string | null
  script_run_status: ScriptRunStatus | null
  /** The runner was asked to only report what it would do. */
  dry_run?: boolean
  /** Set when this dispatch is one step (1-based) of a pipeline run. */
  pipeline_run?: string | null
  pipeline_step?: number | null
  /** AWX only: its job, when it was last asked how that is, and its answer.
   * `next_ask_at` is null once it isn't asked any more. */
  job_id: string
  job_url: string
  asked_at: string | null
  last_answer: string
  next_ask_at: string | null
}

export interface DeployRunDetail extends DeployRun {
  objects: { id: string; name: string }[]
}

/** "unknown": AWX gave no answer to the launch, so the job may be running. */
export type DeployRunStatus =
  | "queued"
  | "launched"
  | "running"
  | "unknown"
  | "succeeded"
  | "failed"
  | "cancelled"

export interface DeployPipelineStep {
  id?: string
  order?: number
  target: string
  target_name?: string
  target_kind?: AutomationKind
  target_kind_display?: string
  target_enabled?: boolean
  stop_on_failure: boolean
  wait_for_result: boolean
  timeout_minutes: number
}

export type DeployPipelineRunStatus =
  "queued" | "running" | "succeeded" | "failed" | "cancelled"

/** How one step of a pipeline run stands; pending/skipped/cancelled steps
 * never started. */
export type DeployPipelineStepStatus =
  | "pending"
  | "queued"
  | "running"
  | "unknown"
  | "succeeded"
  | "failed"
  | "skipped"
  | "cancelled"

export interface DeployPipeline {
  id: string
  name: string
  description: string
  object_types: string[]
  auto_on_change: boolean
  enabled: boolean
  roles: string[]
  role_details: { id: string; name: string; color: string }[]
  steps: DeployPipelineStep[]
  steps_count: number
  last_run: {
    id: string
    numid: number | null
    status: DeployPipelineRunStatus
    created_at: string
    finished_at: string | null
  } | null
  created_at: string
  updated_at: string
}

export interface DeployPipelineWritePayload {
  name: string
  description?: string
  object_types?: string[]
  auto_on_change?: boolean
  enabled?: boolean
  roles?: string[]
  steps: Omit<DeployPipelineStep, "id" | "order">[]
}

/** The as-code form: targets and roles by name. */
export interface DeployPipelineCode {
  name: string
  description?: string
  object_types?: string[]
  auto_on_change?: boolean
  enabled?: boolean
  roles?: string[]
  steps: {
    target: string
    stop_on_failure?: boolean
    wait_for_result?: boolean
    timeout_minutes?: number
  }[]
}

export interface DeployPipelineRunStep {
  step: number
  target: string | null
  target_name: string | null
  kind: AutomationKind | null
  stop_on_failure: boolean
  wait_for_result: boolean
  timeout_minutes: number | null
  status: DeployPipelineStepStatus
  deploy_run: string | null
  detail: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  script_run: string | null
  script_run_status: ScriptRunStatus | null
  result_deadline: string | null
  /** Detail only: the script run log, or the lines the runner posted. */
  log?: string
  /** "script", "runner", "hidden" (no right to the script's runs) or null. */
  log_source?: "script" | "runner" | "hidden" | null
  outputs?: { name: string; size: number; url: string }[]
}

export interface DeployPipelineRun {
  id: string
  numid: number | null
  pipeline: string | null
  pipeline_name: string
  object_type: string
  object_ids: string[]
  objects: { id: string; name: string }[]
  trigger: "deploy" | "on_change" | "rerun"
  trigger_display: string
  rerun_of: string | null
  rerun_of_numid: number | null
  triggered_by_name: string | null
  dry_run: boolean
  status: DeployPipelineRunStatus
  detail: string
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  steps: DeployPipelineRunStep[]
  failing_step: {
    step: number | null
    target_name: string | null
    error: string
  } | null
}

export interface DeployPipelineRunDetail extends DeployPipelineRun {
  next_payload: Record<string, unknown> | null
}

export type DriftStatus = "in_sync" | "drift" | "unknown" | "error"

export interface DeviceConfigState {
  id: string
  device: string
  status: DriftStatus
  intended_config: string
  actual_config: string
  diff: string
  source: string
  template: string | null
  template_name: string | null
  reported_at: string | null
  updated_at: string
  /** The reader lacks view_config: the config text and diff are blank. */
  config_hidden?: boolean
  /** Of `actual_config`; as on OxidizedConfig. */
  text_id?: string
}

// Light row from the tenant-wide drift list (/api/config-states/) - no blobs.
export interface DeviceConfigStateRow {
  id: string
  device: string
  device_name: string
  status: DriftStatus
  source: string
  template_name: string | null
  reported_at: string | null
}

// One row of the tenant-wide SNMP drift list (/api/monitoring/snmp-drift/) -
// observed SNMP state vs the device's intended source of truth, summarised.
export type SnmpDriftStatus = "drift" | "in_sync" | "unreachable"
export interface SnmpDriftRow {
  device: string
  device_name: string
  status: SnmpDriftStatus
  reachable: boolean | null
  drift_count: number
  by_kind: {
    device_field: number
    interface_missing: number
    interface_mismatch: number
    interface_stale: number
  }
  // Distinct interfaces that drifted (one interface can have >1 mismatch item).
  interfaces_drifted: number
  profile_name: string | null
  polled_at: string | null
}

/** A bulk action on the SNMP drift page (#419). */
export type SnmpBulkAction = "poll" | "macs" | "sync"

/** `POST /api/monitoring/snmp-drift/bulk-{poll,mac-refresh,sync}/`. */
export interface SnmpBulkStart {
  /** Null when nothing was left to queue here. */
  run_id: string | null
  action: SnmpBulkAction
  requested: number
  queued: number
  /** Named devices the caller may not change. */
  skipped: number
  /** Outposts asked for a pass instead of a core poll. */
  outposts: { name: string; devices: number; stale: boolean }[]
}

export type SnmpBulkOutcome =
  "ok" | "unreachable" | "failed" | "denied" | "busy" | "outpost"

/** `GET /api/monitoring/snmp-drift/bulk-runs/<run_id>/`. */
export interface SnmpBulkRun {
  run_id: string
  found: boolean
  done: boolean
  action?: SnmpBulkAction
  total?: number
  processed?: number
  counts?: Record<SnmpBulkOutcome, number>
  sync?: {
    interfaces_created: number
    interfaces_updated: number
    ips_assigned: number
    ips_skipped: number
    vlans_assigned: number
  }
}

// One drift-transition event (/api/config-snapshots/?device=).
export interface DeviceConfigSnapshot {
  id: string
  device: string
  status: DriftStatus
  diff: string
  source: string
  created_at: string
  /** The reader lacks view_config: the diff is blank. */
  config_hidden?: boolean
}

// Collaborative presence - who else is viewing/editing an object.
export type PresenceMode = "viewing" | "editing"

export interface PresentUser {
  user_id: string
  name: string
  mode: PresenceMode
  since: number | null
  avatar?: UserAvatarInfo | null
}

/** Who else is on an object. `others` counts the people this reader may not
 * see; the server says nothing else about them. */
export interface PresencePayload {
  present: PresentUser[]
  others?: { count: number; editing: number }
  /** The last save made while somebody else had the object open. */
  saved?: {
    at: number
    version: string
    you: boolean
    by: { id: number; name: string; avatar?: UserAvatarInfo | null } | null
  } | null
}

/** Who made a change: a person this reader may see, or `hidden`. */
export type ChangeAuthor =
  | {
      id: number
      name: string
      avatar?: UserAvatarInfo | null
      you: boolean
      hidden?: undefined
    }
  | { hidden: true }

export interface EditConflictField {
  field: string
  label: string
  changed: "yours" | "theirs" | "both"
  sent: boolean
  /** Written by a sync or a check, not by a person. */
  automatic?: boolean
  changed_by?: ChangeAuthor | null
  changed_at?: string | null
  yours?: string
  theirs?: string
  /** The custom fields each side set, by name. */
  yours_parts?: string[]
  theirs_parts?: string[]
  /** Tags, links and custom fields: both people's changes in one value. */
  merged?: unknown
  /** Custom fields both set to different values. */
  items?: {
    key: string
    label: string
    yours: string
    theirs: string
    theirs_value: unknown
  }[]
}

/** The body of a 412: the object changed since the version that was sent. */
export interface EditConflictBody {
  detail: string
  code: "edit_conflict"
  changed_by: ChangeAuthor | null
  changed_at: string | null
  comparable: boolean
  version: string
  fields: EditConflictField[]
  current: Record<string, unknown>
}

// ---- Background jobs (RQ queue admin) -------------------------------------

export type JobState =
  | "queued"
  | "rate_limited"
  | "started"
  | "deferred"
  | "scheduled"
  | "finished"
  | "failed"

// ─── NetBox import (GET/POST /api/netbox-import/) ───────────────────────────
export interface NetBoxTestResult {
  ok: boolean
  netbox_version?: string
  counts?: Record<string, number>
  error?: string
}

export interface NetBoxTypeTotals {
  fetched: number
  created: number
  existed: number
  updated: number
  failed: number
  /** Rows deliberately not imported (missing parent, unsupported shape).
   *  Absent in reports from runs before v0.4.3. */
  skipped?: number
}

export interface NetBoxImportRun {
  id: string
  url: string
  status: "queued" | "running" | "success" | "failed"
  dry_run: boolean
  update_existing: boolean
  with_images?: boolean
  only: string[]
  skip: string[]
  progress: {
    step?: number
    total?: number
    key?: string
    pct?: number
    totals?: NetBoxTypeTotals
    by_type?: Record<string, NetBoxTypeTotals>
    /** Live per-page fetch counter while a big type is being pulled. */
    fetching?: { key: string; rows: number } | null
  }
  report: {
    totals?: NetBoxTypeTotals
    by_type?: Record<string, NetBoxTypeTotals>
    notes?: string[]
    failures?: string[]
  }
  error: string
  started_at: string | null
  finished_at: string | null
  created_at: string
}

export interface JobBrief {
  id: string
  state: JobState | string
  queue: string
  func_name: string | null
  func_short: string
  description: string
  corrupt: boolean
  enqueued_at: string | null
  started_at: string | null
  ended_at: string | null
  duration: number | null
  worker_name: string | null
}

export interface JobDetail extends JobBrief {
  args: string[]
  kwargs: Record<string, string>
  meta: Record<string, string>
  timeout: number | string | null
  result_ttl: number | null
  result: string | null
  exc_info: string | null
  created_at: string | null
}

export interface JobWorker {
  name: string
  hostname: string | null
  pid: number | null
  state: string
  queues: string[]
  /** Never takes the background queues. */
  reserved: boolean
  current_job_id: string | null
  current_job: string | null
  successful_jobs: number | null
  failed_jobs: number | null
  last_heartbeat: string | null
  birth_date: string | null
}

export interface JobsResponse {
  jobs: JobBrief[]
  total: number
  limit: number
  offset: number
  truncated: boolean
  counts: {
    by_state: Record<string, number>
    by_queue: Record<string, Record<string, number>>
  }
  workers: JobWorker[]
  queues: string[]
  states: string[]
  system?: SystemJobStatus
}

export interface ScheduledRunBrief {
  id: string
  status: "running" | "ok" | "failed" | "skipped"
  summary: string
  detail: Record<string, unknown>
  started_at: string
  finished_at: string | null
  duration_seconds: number | null
}

export interface ScheduledTask {
  name: string
  label: string
  cadence: string
  last_run: ScheduledRunBrief | null
  recent: ScheduledRunBrief[]
  late?: boolean
}

export interface EngineHeartbeat {
  id: string
  name: string
  kind: string
  transport: string
  enabled: boolean
  last_seen_at: string | null
  stale_since: string | null
  poll_interval_seconds: number
}

export interface ScheduledResponse {
  tasks: ScheduledTask[]
  engines: EngineHeartbeat[]
}

export interface SystemJobStatus {
  upgrade: {
    state: string
    step: string | null
    pct: number | null
    version_to: string | null
    version_from: string | null
    error: string | null
    active: boolean
    trigger: string | null
    outcome: UpgradeOutcome | null
    /** Unix seconds. */
    finished_at: number | null
    download?: SystemUpgradeStatus["download"]
    can_cancel?: boolean
    cancelled?: boolean
  }
  auto_update: {
    enabled: boolean
    /** Unix seconds of the next scheduled check, or null. */
    next_check: number | null
  }
}

// ─── Virtual chassis (switch stacks) ─────────────────────────────────────

/** `/api/monitoring/virtual-chassis/<id>/snmp/drift/` - one observation on
 * the stack owner, split per member. */
export interface VcSnmpDrift {
  owner: VcMemberRef | null
  state: {
    polled_at: string | null
    reachable: boolean | null
    error: string
  } | null
  members: { device: VcMemberRef; drift: SnmpDriftItem[] }[]
}

export interface VcMemberRef {
  id: string
  name: string
  vc_position: number | null
  is_master: boolean
}

export interface VirtualChassisMember {
  id: string
  name: string
  vc_position: number | null
  vc_priority: number | null
  is_master: boolean
  serial_number: string
  /** For the stack faceplates - saved layouts live on the type. */
  device_type_id: string | null
  status: StatusMini | null
}

export interface VirtualChassis {
  id: string
  numid: number | null
  name: string
  domain: string
  master: { id: string; name: string } | null
  /** How the members are cabled: `ring` closes back to the first, a
   * `chain` does not (the derived stack ring in 3D). */
  stack_topology?: "ring" | "chain"
  /** Auto-connect: the derived rings recorded as cables Danbyte keeps in
   * step with the members (data stack ports, StackPower ports). */
  auto_connect_stack?: boolean
  auto_connect_power?: boolean
  members: VirtualChassisMember[]
  member_count: number
  primary_ip: { id: string; ip_address: string } | null
  oob_ip: { id: string; ip_address: string } | null
  description: string
  comments: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface VirtualChassisWritePayload {
  name: string
  domain?: string
  stack_topology?: "ring" | "chain"
  auto_connect_stack?: boolean
  auto_connect_power?: boolean
  master_id?: string | null
  description?: string
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

// ─── PLC stations (#570) ─────────────────────────────────────────────────

/** A PLC module's channels: digital/analog inputs and outputs, voltage. */
export interface StationIo {
  di?: number
  dq?: number
  ai?: number
  aq?: number
  voltage?: string
}

/** A device's station, as its own row carries it. */
export interface DeviceStationRef {
  id: string
  name: string
  slot: number | null
  is_controller: boolean
}

/** One slot of a station, as the station's detail lists it. */
export interface StationMember {
  id: string
  name: string
  slot: number
  is_controller: boolean
  device_type: {
    id: string
    name: string
    part_number: string
    width_mm: number | null
    io: StationIo | null
    io_summary: string
  } | null
  role: { id: string; name: string; color: string } | null
  status: StatusMini | null
  serial_number: string
  software_version: string
  cabinet: { id: string; name: string } | null
  din_rail: { id: string; label: string } | null
  din_offset_mm: number | null
}

/** How the members' placement agrees with their slots. */
export interface StationLayout {
  /** Members on a rail. */
  placed: number
  /** Rails and cabinets they are spread over. */
  rails: number
  cabinets: number
  /** Members off any rail while others are on one. */
  loose: number
  /** Left to right on the rail is slot order. */
  order: boolean
  /** The one rail they share, when they share one. */
  rail: {
    id: string
    label: string
    cabinet_id: string
    profile: DinProfile
  } | null
}

export interface Station {
  id: string
  numid: number | null
  name: string
  /** Null once deleted, or - `controller_hidden` - when the caller may not
   * view it. */
  controller: { id: string; name: string; slot: number | null } | null
  controller_hidden: boolean
  first_slot: 0 | 1
  site: { id: string; name: string } | null
  /** Detail only (null on the list); those the caller may view. */
  members: StationMember[] | null
  member_count: number
  layout: StationLayout | null
  description: string
  comments: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface StationWritePayload {
  name?: string
  controller_id?: string
  controller_slot?: number
  first_slot?: 0 | 1
  description?: string
  comments?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

/** The bus of an I/O system (#570). */
export type IoProtocol =
  "profinet" | "profibus" | "ethernet_ip" | "modbus_tcp" | "other"

/** /api/io-systems/ - the I/O devices one controller talks to. */
export interface IoSystem {
  id: string
  numid: number | null
  name: string
  /** Null once deleted, or - `controller_hidden` - when the caller may not
   * view it. */
  controller: { id: string; name: string } | null
  controller_hidden: boolean
  protocol: IoProtocol
  protocol_display: string
  number: number | null
  site: { id: string; name: string } | null
  device_count: number
  description: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface IoSystemWritePayload {
  name?: string
  controller_id?: string
  protocol?: IoProtocol
  number?: number | null
  description?: string
  tag_ids?: number[]
  custom_fields?: Record<string, unknown>
}

/** /api/io-devices/ - a device in an I/O system. */
export interface IoDevice {
  id: string
  io_system: {
    id: string
    name: string
    protocol: IoProtocol
    controller: { id: string; name: string } | null
  }
  /** Null when the caller may not view it. */
  device: {
    id: string
    name: string
    device_type: { id: string; name: string } | null
    station: { id: string; name: string } | null
    status: StatusMini | null
    primary_ip: { id: string; ip_address: string; dns_name: string } | null
  } | null
  /** PROFINET device number or PROFIBUS address. */
  device_number: number | null
  /** PROFINET name. */
  device_name: string
  description: string
  created_at: string
  updated_at: string
}

export interface IoDeviceWritePayload {
  io_system_id?: string
  device_id?: string
  device_number?: number | null
  device_name?: string
  description?: string
}

/** What "Add module" answers: the new device, and whether it went on the
 * station's rail (`note` says why not). */
export interface StationAddModuleResult {
  device: { id: string; name: string; slot: number }
  placed: boolean
  note: string
}

// ─── L2VPN (EVPN / VXLAN / VPWS overlays) ────────────────────────────────

export type L2VPNType =
  | "vxlan"
  | "vxlan-evpn"
  | "mpls-evpn"
  | "pbb-evpn"
  | "vpws"
  | "vpls"
  | "epl"
  | "evpl"
  | "spb"
  | "trill"

export interface L2VPNTermination {
  id: string
  l2vpn: { id: string; name: string; slug: string; type: L2VPNType }
  vlan: VLANMini | null
  interface: {
    id: string
    name: string
    device: { id: string; name: string }
  } | null
  vm_interface: {
    id: string
    name: string
    vm: { id: string; name: string }
  } | null
  created_at: string
  updated_at: string
}

export interface L2VPNTerminationWritePayload {
  l2vpn_id: string
  vlan_id?: string | null
  interface_id?: string | null
  vm_interface_id?: string | null
}

export interface L2VPN {
  id: string
  numid: number | null
  name: string
  slug: string
  type: L2VPNType
  type_display: string
  identifier: number | null
  /** Set on an EVPN overlay: this L2VPN is that VRF's L3VNI. */
  vrf: { id: string; name: string; rd: string; color: string } | null
  status: StatusMini | null
  import_targets: { id: string; name: string }[]
  export_targets: { id: string; name: string }[]
  terminations: L2VPNTermination[]
  termination_count: number
  vtep_count: number
  description: string
  comments: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface L2VPNWritePayload {
  name: string
  slug?: string
  type: L2VPNType
  identifier?: number | null
  vrf_id?: string | null
  status_id?: string | null
  import_target_ids?: string[]
  export_target_ids?: string[]
  description?: string
  comments?: string
  tag_ids?: number[]
}

// ─── Floor plans ─────────────────────────────────────────────────────────────

export interface FloorTileType {
  id: string
  numid: number | null
  name: string
  slug: string
  color: string
  /** Lucide icon name the user picked (e.g. "server", "wind", "cctv"). */
  icon: string
  default_width: number
  default_height: number
  is_zone: boolean
  has_fov: boolean
  /** How a new tile is mounted; "" on the floor. */
  default_mount?: DefaultMount
  /** Zone tiles of this type render as perforated/grate floor in 3D. */
  perforated: boolean
  description: string
  tile_count: number
  created_at: string
  updated_at: string
}

/** Picker shape (?picker=1) - FloorTileTypeMiniSerializer. */
export interface FloorTileTypeOption {
  id: string
  name: string
  slug: string
  color: string
  icon: string
  default_width: number
  default_height: number
  is_zone: boolean
  has_fov: boolean
  /** How a new tile is mounted; "" on the floor. */
  default_mount?: DefaultMount
}

export interface FloorTileTypeWritePayload {
  name: string
  slug?: string
  color?: string
  icon?: string
  default_width?: number
  default_height?: number
  is_zone?: boolean
  has_fov?: boolean
  /** How a new tile is mounted; "" on the floor. */
  default_mount?: DefaultMount
  perforated?: boolean
  description?: string
}

/**
 * A free marker on the geographic Site map, as `GET /api/site-markers/`
 * returns it (SiteMarkerSerializer). Distinct from {@link SiteMapMarker},
 * which is the render-optimised shape the `/api/site-map/` payload carries:
 * coordinates here are DRF decimal *strings*, and the FOV fields are flat.
 */
export interface SiteMarker {
  id: string
  latitude: string
  longitude: string
  label: string
  description: string
  /** A device the reader may not view: `{id: null, name: "Hidden", hidden}`. */
  device: { id: string | null; name: string; hidden?: true } | null
  /** Exactly one of a floor tile type or a device role - `kind` says which. */
  type: {
    id: string
    name: string
    color: string
    icon: string
    has_fov: boolean
    kind: "tile_type" | "role"
  } | null
  fov_direction: number | null
  fov_deg: number | null
  fov_distance_m: number | null
  fov_ptz: boolean
  created_at: string
  updated_at: string
}

export type FovAnchor = "" | "tl" | "tr" | "bl" | "br"

export type FloorPlanLinkKind =
  | "rack"
  | "cabinet"
  | "device"
  | "powerpanel"
  | "powerfeed"
  | "coolingsource"
  | "floorplan"

export type FloorTileStatus =
  "" | "active" | "planned" | "reserved" | "decommissioning"

/** What a tile's device is fixed to. */
export type FloorTileMount = "floor" | "wall" | "ceiling" | "tray"
/** Where on its tray, as seen along the tray's drawn direction. */
export type FloorTileMountSide = "under" | "left" | "right"

/** One joint of a camera's model: it turns about `a` through `p`, in
 * degrees from where the model is saved. */
export interface CameraJoint {
  name: "pan" | "tilt" | "roll"
  /** Shares of the model's upright box. */
  p: [number, number, number]
  /** In the upright frame (front on -Z, top on +Y). */
  a: [number, number, number]
  axis: "x" | "y" | "z"
  min: number
  max: number
  /** Where it is with no aim of its own. */
  rest: number
  endless: boolean
}

/** One lens: its field of view across and up/down in degrees, zoomed in
 * too when it zooms, and where the model has it. */
export interface CameraLens {
  name: string
  h: number
  v: number
  h_tele: number | null
  v_tele: number | null
  p: [number, number, number] | null
  /** The way it looks, and up in its picture. */
  n: [number, number, number] | null
  u: [number, number, number] | null
}

/** A device's lenses and joints (api/cameras.py). */
export interface CameraDoc {
  /** The model's upright box in its own units. */
  bounds: [number, number, number] | null
  fit?: "auto" | "native"
  joints: CameraJoint[]
  lenses: CameraLens[]
}

/** A battery as its maker rates it (api/ups.py). */
export interface UpsBattery {
  wh?: number
  chemistry?: string
  life_years?: number
}

/** The maker's runtime for one number of battery strings: `[kW, minutes]`. */
export interface UpsRuntime {
  strings: number
  points: [number, number][]
}

export interface DeviceTypeUps {
  kind: "ups" | "battery"
  kw?: number
  kva?: number
  phases_in?: number
  phases_out?: number
  voltage_in?: string
  voltage_out?: string
  efficiency_pct?: number
  /** A built-in battery, not one in a module bay. */
  battery?: UpsBattery
  runtime?: UpsRuntime[]
}

export interface ModuleTypeUps extends UpsBattery {
  kind: "power" | "battery"
  kw?: number
  kva?: number
}

/** `GET /api/devices/<id>/ups/`: what it can do as it is fitted now. */
export interface DeviceUps {
  kind: "ups" | "battery"
  strings: number
  /** Null when a battery's energy isn't recorded. */
  wh: number | null
  /** Its own batteries first, then each battery cabinet's; `device` is null
   * for one you may not view. */
  batteries: {
    device: { id: string; name: string } | null
    strings: number
    wh: number
    incomplete: { group: string; fitted: number; bays: number }[]
  }[]
  /** The first day a battery is due. */
  replace_by: string | null
  rated_kw?: number | null
  frame_kw?: number | null
  power_modules?: number
  /** What is left without its largest power module. */
  one_lost_kw?: number | null
  load?: {
    allocated_w: number
    maximum_w: number
    devices: number
    no_draw: number
    open_feeds: number
  }
  load_pct?: number | null
  runtime?: { minutes: number; at_least: boolean } | null
  runtime_full?: { minutes: number; at_least: boolean } | null
  has_table?: boolean
  panels?: { id: string; name: string }[]
}

/** A device type's lenses, as its YAML lists them. */
export interface DeviceTypeCamera {
  lenses: {
    name: string
    fov_h: number
    fov_v: number
    fov_h_tele?: number
    fov_v_tele?: number
  }[]
}

/** The degrees of a placed device's joints; null is the model's rest. */
export interface CameraAim {
  aim_pan?: number | null
  aim_tilt?: number | null
  aim_roll?: number | null
}

/** Degrees clockwise of the device's front, and below level to the middle
 * of its reach. */
export interface HandView {
  turn: number
  down: number
}

/** How a placed device hangs and is aimed (a device's `floor_pose`). */
export interface DeviceFloorPose extends CameraAim {
  /** Where a view set by hand is, which the camera is turned to; null when
   * its lens says what it sees. */
  view?: HandView | null
  mount?: FloorTileMount
  mount_side?: FloorTileMountSide
  mount_drop_mm?: number | null
  mount_tilt?: number
}

export interface FloorPlanTile extends CameraAim {
  id: string
  /** The plan this tile belongs to (read-only mini). */
  floor_plan?: {
    id: string
    name: string
    grid_width: number
    /** The floor plan (stack) this is a floor of. */
    stack_name?: string | null
    grid_height: number
  }
  x: number
  y: number
  width: number
  height: number
  tile_type: FloorTileTypeOption | null
  role_type: {
    id: string
    name: string
    slug: string
    color: string
    icon?: string
    is_patch_panel: boolean
    has_fov: boolean
  } | null
  /** Degrees: 0/90/180/270 on a grid plan, any whole degree 0-359 on a
   * free plan. */
  orientation: number
  label: string
  color: string
  status: FloorTileStatus
  link_kind: "" | FloorPlanLinkKind
  linked: {
    kind: FloorPlanLinkKind
    /** Null, with `hidden`, when the reader may not view the object. */
    id: string | null
    name: string
    route?: string
    /** An object the reader may not view: name "Hidden", no id, route,
     * room or role. The tile keeps its place and can't be opened. */
    hidden?: true
    /** A device, rack or cabinet: the room it names. */
    room?: FloorPlanRoomRef | null
    /** A device, rack or cabinet: its role as it is now - a tile with no
     * type of its own draws in its colour and icon. */
    role?: {
      id: string
      name: string
      color: string
      icon: string
      has_fov?: boolean
    } | null
    /** A device's lenses and joints; null when it has none. */
    camera?: CameraDoc | null
    /** A device's own icon, else its type's ("" for neither, and for a
     * rack or cabinet) - it wins over the tile's type and the role. */
    icon?: string
    /** A device's measured size - what "Fit to size" resizes to. */
    size_mm?: FloorObjectSize | null
    /** How far a rack goes past its width; null for the others. */
    reach_mm?: RackReach | null
    /** A device's, rack's or cabinet's type (the plan's filter). */
    type?: { id: string; name: string } | null
    /** A device's, rack's or cabinet's status. */
    status?: { id: string; name: string; color: string } | null
    /** A device's, rack's or cabinet's tags. */
    tags?: { id: number; name: string; slug: string; color: string }[]
  } | null
  fov_deg: number | null
  fov_distance: number | null
  fov_direction: number | null
  /** Where on the tile the cone emits from ("" = center). */
  fov_anchor: FovAnchor
  /** PTZ: coverage is a full 360° ring (radius = reach), not a cone. */
  fov_ptz: boolean
  /** A device or rack tile drawn as its coloured box or as its photo. */
  display?: FloorTileDisplay
  /** Stacking order on a free plan. */
  z?: number
  /** The photo a device or rack tile can show; null without one. */
  photo?: FloorTilePhoto | null
  /** A riser: cables leave this floor through it for another. */
  riser?: boolean
  /** The riser on another floor this one pairs with. Hidden (no id) on a
   * floor the reader may not view. */
  riser_pair?: {
    id: string | null
    label: string
    floor_plan: { id: string; name: string } | null
    hidden?: true
  } | null
  /** The vertical run to the paired floor; blank works it out. */
  riser_height_mm?: number | null
  mount?: FloorTileMount
  /** On a wall: above the finished floor; blank takes 2400. */
  mount_height_mm?: number | null
  /** Under a ceiling or a tray: the pole's length; blank or 0 for none. */
  mount_drop_mm?: number | null
  /** The tray it hangs on (its id). */
  mount_tray?: string | null
  mount_side?: FloorTileMountSide
  /** Degrees the whole device is turned at its mounting. */
  mount_tilt?: number
  /** Worked out by the server; null on the floor. */
  height_above_floor_mm?: number | null
  created_at: string
  updated_at: string
}

/** A riser tile on another floor of the site -
 * GET /api/floor-plans/<id>/risers/ */
export interface FloorPlanRiserOption {
  id: string
  label: string
  floor_plan: { id: string; name: string; stack: string }
  /** The riser it pairs with now, or null. */
  pair: string | null
}

/** One end of a cable in the schedule. */
export interface CableScheduleEnd {
  device: string | null
  port: string | null
  room: string | null
  on_floor: boolean
  hidden: boolean
}

export interface CableScheduleRow {
  id: string
  label: string
  type: string
  type_display: string
  color: string
  status: { name: string; color: string; text_color: string } | null
  a: CableScheduleEnd[]
  b: CableScheduleEnd[]
  trays: string[]
  /** The trays in order, and the riser it leaves the floor by. */
  route: string
  /** "stored": a documented route; "trays": tray membership only. */
  route_source: "stored" | "trays" | ""
  riser: { label: string; floor: string; vertical_m: number | null } | null
  computed_m: number | null
  length: number | null
  length_unit: string
  length_m: number | null
  length_source: "computed" | "entered" | ""
  notes: string
  rooms: string[]
}

/** GET /api/floor-plans/<id>/cable-schedule/ */
export interface CableSchedule {
  group: "room" | "tray"
  rows: CableScheduleRow[]
  groups: { name: string; rows: string[] }[]
  totals: {
    type: string
    label: string
    count: number
    metres: number
    unmeasured: number
  }[]
  total: { count: number; metres: number; unmeasured: number }
  hidden_count: number
}

/** A role or status in a floor-plan report's inventory. */
export interface ReportBadge {
  name: string
  color: string
  text_color: string
}

/** A rack, cabinet or device in a floor-plan report's inventory. */
export interface ReportInventoryRow {
  kind: "rack" | "cabinet" | "device"
  id: string
  name: string
  /** The rack or cabinet a device is listed under. */
  parent: string | null
  role: ReportBadge | null
  type: string
  status: ReportBadge | null
  /** A device's rack or cabinet (Hidden when the reader may not view it). */
  holder: string
  position: string
  serial: string
  asset_tag: string
  room: string
  level: string
}

/** `POST /api/floor-plans/{id}/export/report/tables/`. */
export interface FloorPlanReportTables {
  title: string
  scope: string
  levels: string[]
  cables?: CableSchedule
  inventory?: {
    groups: { name: string; rows: ReportInventoryRow[] }[]
    count: { racks: number; cabinets: number; devices: number }
    hidden_count: number
  }
  ports?: {
    rows: {
      device: string
      device_id: string
      port: string
      cable: string
      cable_color: string
      far: string
    }[]
    hidden_count: number
    truncated: boolean
  }
}

export type FloorTileDisplay = "icon" | "photo"

export interface FloorTilePhoto {
  url: string
  /** Height / width; null when unknown. */
  aspect: number | null
  /** The object's own image, or its device type's front image. */
  source: "device" | "rack" | "type"
  /** The device's width (its own, else its type's), for a true-size
   * photo. */
  width_mm: number | null
}

/** A device's measured body size in mm - its own, else its type's; each
 * axis null where unknown. */
export interface FloorObjectSize {
  width_mm: number | null
  height_mm: number | null
  depth_mm: number | null
}

/** How far a rack's cable managers stand past its own width on each side, in
 * mm, seen from its front; 0 where they are inside. */
export interface RackReach {
  left_mm: number
  right_mm: number
}

export interface FloorPlanRoomRef {
  id: string
  name: string
  code: string
  color: string
}

/** GET /api/floor-plans/<id>/placeable/ - a candidate for the Place picker. */
export interface FloorPlanPlaceable {
  kind: "device" | "rack" | "cabinet"
  id: string
  name: string
  /** 0: in the room or location near the pointer; 1: the floor's location;
   * 2: the rest of the site. */
  rank: 0 | 1 | 2
  room: FloorPlanRoomRef | null
  location: { id: string; name: string } | null
  status: { id: string; name: string; color: string } | null
  role: {
    id: string
    name: string
    color: string
    icon?: string
    default_mount?: DefaultMount
    has_fov?: boolean
  } | null
  photo: FloorTilePhoto | null
  /** A device's measured size; null without one (and for racks and
   * cabinets). Optional for older payloads. */
  size_mm?: FloorObjectSize | null
  /** How far a rack goes past its width; null for the others. */
  reach_mm?: RackReach | null
  /** A device's lenses and joints; null when it has none. */
  camera?: CameraDoc | null
  placed_count: number
  placed_on: {
    floor_plan: { id: string; name: string; stack: string }
    tile_id: string
    this_floor: boolean
  }[]
  /** On a plan made from the Site map: the device's GPS position in the
   * plan's cells, when it is on the grid. */
  gps_cell?: [number, number] | null
}

/** POST /api/floor-plans/<id>/assign-rooms/ - a placed object whose tile
 * stands in another room's area. */
export interface FloorPlanRoomMismatch {
  kind: "device" | "rack" | "cabinet"
  id: string
  name: string
  tile_id: string
  room: FloorPlanRoomRef | null
  area_room: FloorPlanRoomRef
  can_change: boolean
}

/** A 409 from a save: a row changed (or deleted) elsewhere. A cable's
 * stored route (`cable_path`) or its length (`cable`) carry the cable's id. */
export interface FloorPlanConflict {
  kind:
    | "tile"
    | "area"
    | "label"
    | "wall"
    | "tray"
    | "raised_floor"
    | "cable_path"
    | "cable"
  id: string
  /** The row as it is now; null when it was deleted. */
  current:
    | FloorPlanTile
    | FloorPlanArea
    | FloorPlanLabel
    | FloorPlanWall
    | FloorPlanTray
    | RaisedFloorArea
    | StoredCablePath
    | CableLengthNow
    | null
  changed_by: string
}

/** A cable's length as it is now, in a `cable` conflict. */
export interface CableLengthNow {
  length: number | null
  length_unit: string
  length_source: "" | "computed"
  version: string
}

export interface FloorPlanTileWritePayload {
  floor_plan_id?: string
  x?: number
  y?: number
  width?: number
  height?: number
  tile_type_id?: string | null
  role_type_id?: string | null
  orientation?: number
  label?: string
  color?: string
  status?: FloorTileStatus
  link_kind?: "" | FloorPlanLinkKind
  link_id?: string
  fov_deg?: number | null
  fov_distance?: number | null
  fov_direction?: number | null
  fov_anchor?: FovAnchor
  fov_ptz?: boolean
  display?: FloorTileDisplay
  z?: number
  riser?: boolean
  /** Omit to keep the pair as it is; null unpairs. */
  riser_to_id?: string | null
  riser_height_mm?: number | null
  mount?: FloorTileMount
  mount_height_mm?: number | null
  mount_drop_mm?: number | null
  /** The tray's id, or the key of a tray made in the same save. */
  mount_tray_id?: string | null
  mount_side?: FloorTileMountSide
  mount_tilt?: number
  aim_pan?: number | null
  aim_tilt?: number | null
  aim_roll?: number | null
}

/** POST /api/floor-plans/<id>/tiles/bulk/ - one transaction, fresh list back. */
export interface FloorPlanTilesBulkPayload {
  create?: FloorPlanTileWritePayload[]
  update?: (FloorPlanTileWritePayload & { id: string })[]
  delete?: string[]
}

export interface FloorPlan {
  id: string
  numid: number | null
  /** The floor's name ("B1", "Ground", "2"). */
  name: string
  /** Null on a site-wide floor. */
  location: LocationOption | null
  site: SiteOption
  /** The floor plan (stack) this is a floor of; `aligned` when its floors
   * are levels of one building. */
  stack: { id: string; name: string; aligned?: boolean } | null
  /** Sort key inside the stack, lowest first. */
  floor_order: number
  /** Set elevation (mm); null on an aligned floor = computed. */
  elevation_mm: number | null
  /** The elevation in use: set, else computed on an aligned floor plan. */
  elevation?: number | null
  /** The slab under this floor (mm). */
  slab_mm?: number
  /** Offset against the aligned stack's frame: cells and degrees. */
  align_dx?: number
  align_dy?: number
  align_rot?: number
  grid_width: number
  grid_height: number
  /** Physical size of one grid cell (mm) - default 600, a raised-floor tile. */
  cell_mm: number
  /** "grid": tiles on whole cells at quarter turns; "free": any position,
   * size and angle. Back to grid only through snap-all/. */
  layout_mode: FloorPlanLayoutMode
  /** Room ceiling height (mm). */
  ceiling_mm: number
  /** What a wall with no material of its own is made of. */
  wall_material?: BuildingMaterialRef | null
  ceiling_material?: BuildingMaterialRef | null
  /** "" = the material's. */
  ceiling_color?: string
  /** null = the material's. */
  ceiling_thickness_mm?: number | null
  /** Relative /media/… URL for the floor's own picture (the floor layer,
   * over the base map), or null. */
  background_image: string | null
  background_opacity: number
  /** The floor layer (picture or CAD drawing) is drawn. */
  background_shown?: boolean
  /** The base layer: a Site map snapshot, shared by the levels of one
   * building. */
  base_map?: FloorPlanBaseMap | null
  map_opacity?: number
  /** Set by hand; null: shown except on a basement. */
  map_shown?: boolean | null
  /** Whether the base map is drawn. */
  map_visible?: boolean
  /** The floors a new frame in From site map grows, shrinks or moves
   * together: this one and the levels of an aligned floor plan of the same
   * grid and cell size. Null on a list. */
  map_levels?: number | null
  /** What is drawn on those floors, in whole cells: the smallest frame
   * From site map may shrink to. Null when they are empty, and on a list. */
  frame_extent?: { x: number; y: number; w: number; h: number } | null
  /** View defaults (the Display menu's choices, the eyes…) - free schema,
   * at most 64 KB. Change keys through `PATCH …/view-defaults/`. */
  state: Record<string, unknown>
  description: string
  tile_count: number
  /** The plan's CAD drawing, when it has one (docs: floor-plans "CAD
   * drawings"). The full record is GET …/drawing/. */
  drawing: FloorPlanDrawingSummary | null
  /** "view": a live view of a rectangle of another plan - it holds nothing,
   * shows the source's objects there and edits them. */
  kind?: FloorPlanKind
  /** What the plan was snapshotted from; null for a plan made otherwise. */
  snapshot?: FloorPlanSnapshotInfo | null
  /** The box of the Site map the grid spans, for a plan made from it. */
  geo?: FloorPlanGeo | null
  tags: Tag[]
  /** What the reader may do to this plan. */
  permissions?: ObjectPerms
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export type FloorPlanKind = "plan" | "view"

/** A floor's base map: a Site map snapshot under the floor drawing. */
export interface FloorPlanBaseMap {
  id: string
  /** Relative /media/… URL. */
  image: string | null
  /** [south, west, north, east] in degrees. */
  bbox: [number, number, number, number] | null
  zoom: number | null
  basemap: "map" | "sat"
  attribution: string
  captured_at: string | null
  /** Floors drawing it (more than one on a building's levels); null in
   * lists. */
  floors: number | null
}

/** A plan's geo anchor: the Site map box its grid spans, linear in Web
 * Mercator, and the map background rendered for it. */
export interface FloorPlanGeo {
  /** [south, west, north, east] in degrees. */
  bbox: [number, number, number, number]
  /** Metres per cell. */
  mpc: number | null
  zoom: number | null
  /** The background's basemap; null when it is not a map render. */
  basemap: "map" | "sat" | null
  /** When the map background was rendered; null: no map background. */
  captured_at: string | null
  attribution: string
}

/** `POST /api/floor-plans/<id>/expand/` - the grown plan and what moved. */
export interface FloorPlanExpanded extends FloorPlan {
  expanded: {
    left: number
    top: number
    right: number
    bottom: number
    moved: Record<string, number>
    /** "rendered": the new render; "padded": the old image placed on a
     * larger canvas; "none": no background. */
    background: "rendered" | "padded" | "none"
  }
}

/** `POST /api/floor-plans/<id>/import-outlines/` - an outline on offer. */
export interface FloorPlanOutlineOffer {
  id: string
  label: string
  location: { id: string; name: string } | null
  color: string
}

/** A rectangle of a plan in whole cells. */
export interface FloorPlanCrop {
  x: number
  y: number
  w: number
  h: number
}

export interface FloorPlanSnapshotInfo {
  /** "view": a live view; "copy": an independent copy. */
  kind: "view" | "copy"
  /** Null when the source is gone or the reader may not view it. */
  source: { id: string; name: string; stack: string } | null
  /** In the source's cells. */
  crop: FloorPlanCrop | null
  at: string | null
  /** A view's source grid, which its background image spans. */
  source_grid?: { width: number; height: number }
  /** A view made from a room, location or area: the area it follows (null
   * otherwise or once the area is gone). */
  area?: { id: string; name: string } | null
  /** Cells around the area's box. */
  margin?: number
  /** The followed area's outline in the view's cells: outside it reads
   * dimmed. */
  mask?: [number, number][] | null
}

/** POST /api/floor-plans/<id>/snapshot/ - a dragged `crop`, or `area_id`
 * (a room, location or area on the plan) with a `margin` in cells. */
export interface FloorPlanSnapshotPayload {
  name: string
  crop?: FloorPlanCrop
  area_id?: string
  margin?: number
  mode: "copy" | "view"
  /** "plan": a floor plan of its own; "floor": a new floor of this one. */
  target: "plan" | "floor"
}

/** GET /api/rooms/<id>/plan/ and /api/locations/<id>/plan/ - the part of a
 * floor plan a room or location is drawn on. With no area, `areas` is empty
 * and the rest null. */
export interface FloorPlanRegion {
  areas: FloorPlanRegionArea[]
  area: string | null
  /** The floor the picked area is on. */
  floor_plan: FloorPlan | null
  /** The area's box in whole cells of that floor, with the margin. */
  crop: FloorPlanCrop | null
  margin: number
  /** The area's outline in the crop's cells. */
  outline: [number, number][] | null
  /** The rows inside the crop, in its cells. */
  contents: FloorPlanContents | null
}

export interface FloorPlanRegionArea {
  id: string
  name: string
  /** The linked room's or location's colour, else the area's own. */
  color: string
  floor_plan: {
    id: string
    name: string
    stack: { id: string; name: string } | null
  }
}

/** A snapshot or unlink answer: the plan, and what crossed the crop's edge
 * and was copied whole. */
export interface FloorPlanSnapshotResult extends FloorPlan {
  crossing: { kind: "tile" | "area" | "label"; id: string; name: string }[]
}

export type FloorPlanLayoutMode = "grid" | "free"

/** POST /api/floor-plans/<id>/snap-all/ - the tiles a free plan moves to go
 * back onto the grid; `dry_run` changes nothing. */
export interface FloorPlanSnapAllResult {
  layout_mode: FloorPlanLayoutMode
  moved: number
  collisions: { id: string; name: string }[]
  tiles?: FloorPlanTile[]
}

/** A floor as its floor plan lists it (the switcher's row). */
export interface FloorPlanFloor {
  id: string
  numid: number | null
  name: string
  floor_order: number
  location_id: string | null
  kind?: FloorPlanKind
  /** The plan a live view shows. */
  view_of?: { id: string; name: string } | null
  elevation_mm?: number | null
  /** Set, else computed on an aligned floor plan; null otherwise. */
  elevation?: number | null
  ceiling_mm?: number
  slab_mm?: number
  grid_width?: number
  grid_height?: number
  cell_mm?: number
  align_dx?: number
  align_dy?: number
  align_rot?: number
}

/** GET /api/floor-plan-stacks/ - a floor plan as users see it: a building or
 * hall and its floors in order (docs: floor-plans "Floors"). */
export interface FloorPlanStack {
  id: string
  name: string
  description: string
  /** Null for a site-wide floor plan (it spans the whole site). */
  location: LocationOption | null
  site: SiteOption
  /** Its floors are levels of one building: one footprint, real heights. */
  aligned?: boolean
  floors: FloorPlanFloor[]
  floor_count: number
  /** The newest change to the floor plan or one of its floors. */
  last_edited: string | null
  tags: Tag[]
  created_at: string
  updated_at: string
}

export interface FloorPlanStackWritePayload {
  name?: string
  description?: string
  /** Required on create unless location_id gives it; fixed afterwards. */
  site_id?: string
  /** Null: the whole site. */
  location_id?: string | null
  tag_ids?: number[]
}

export type FloorPlanDrawingStatus = "queued" | "ready" | "failed"

export interface FloorPlanDrawingSummary {
  id: string
  status: FloorPlanDrawingStatus
  source_kind: "dxf" | "dwg"
  source_name: string
  /** Same-origin /media/… URL of the sanitised SVG; null until ready. */
  rendered_url: string | null
  updated_at: string | null
}

export interface FloorPlanDrawingLayer {
  name: string
  /** "#rrggbb" */
  color: string
  on: boolean
  frozen: boolean
  entity_count: number
  /** Entity counts per kind; kinds with no entities are left out. */
  kinds: {
    geometry?: number
    hatch?: number
    dimension?: number
    text?: number
  }
}

export interface FloorPlanDrawingPlacement {
  x_mm: number
  y_mm: number
  rotation: 0 | 90 | 180 | 270
  /** 0-100 */
  opacity: number
  hidden_layers: string[]
  hide_text: boolean
}

/** GET /api/floor-plans/<id>/drawing/ */
export interface FloorPlanDrawing extends FloorPlanDrawingSummary {
  /** The part of the file a snapshot renders (drawing units); null for a
   * whole drawing. */
  clip?: { min_x: number; min_y: number; max_x: number; max_y: number } | null
  /** On a live view: the plan whose drawing this is. */
  view_of?: { id: string; name: string }
  error: string
  source_bytes: number
  source_url: string | null
  rendered_bytes: number
  rendered_elements: number
  simplified: string[]
  skipped: { external?: number; infinite?: number }
  units: string
  units_mm_per_unit: number | null
  /** The units an editor says the drawing is in; null trusts the file.
   * POST/DELETE …/drawing/units/. */
  units_override: "mm" | "cm" | "m" | "in" | "ft" | null
  calibration: {
    a: [number, number]
    b: [number, number]
    distance_mm: number
    mm_per_unit: number
  } | null
  /** The scale in effect. */
  mm_per_unit: number
  scale_source: "units" | "calibration" | "override" | "assumed"
  extents: { min_x: number; min_y: number; max_x: number; max_y: number } | null
  size: { width: number; height: number }
  size_mm: { width: number; height: number }
  layers: FloorPlanDrawingLayer[]
  placement: Partial<FloorPlanDrawingPlacement>
  bounds_mm: { x: number; y: number; width: number; height: number }
  transform_mm: string
  fit: {
    grid_width: number
    grid_height: number
    fits: boolean
    min_cell_mm: number
  } | null
  processed_at: string | null
  created_at: string | null
}

/** GET /api/floor-plans/drawing-support/ */
export interface FloorPlanDrawingSupport {
  dxf: boolean
  dwg: boolean
  converter: string | null
  /** Why DWG is refused; empty when it is taken. */
  message: string
  max_upload_bytes: number
}

/** POST/GET /api/floor-plans/<id>/drawing/render/ - a server render with
 * layers left out, for drawings too large to toggle in the browser. */
export interface FloorPlanDrawingRender {
  key: string
  status: "queued" | "ready" | "failed"
  error: string
  url: string | null
  bytes: number
  elements: number
  simplified: string[]
  hidden_layers: string[]
  hide_text: boolean
}

/** A compact cable, as attached to a tray. */
export interface TrayCableMini {
  id: string
  numid: number | null
  label: string
  type: string
  color: string
}

/** A cable tray / conduit run: a named polyline on the plan's half-cell
 * lattice, with the physical cables routed through it. */
export type TrayLevel = "overhead" | "underfloor" | "floor"

export interface FloorPlanTray {
  id: string
  name: string
  /** Free-text ("tray", "conduit", "ladder"…). */
  kind: string
  color: string
  /** [[x, y], …] in cell units, snapped to 0.5 steps. */
  points: [number, number][]
  /** Vertical placement - drives 3D height + route-length drops. */
  level: TrayLevel
  /** Height above finished floor (mm, negative = underfloor). Null derives
   * from level: overhead → ceiling−300, underfloor → −300, floor → 0. */
  elevation_mm: number | null
  /** How many cables the run holds; null when no limit is known. */
  capacity?: number | null
  width_mm?: number | null
  side_height_mm?: number | null
  tray_type?: { id: string; name: string } | null
  description: string
  /** The cables in it the reader may view. */
  cables: TrayCableMini[]
  /** Cables in it the reader may not view. */
  hidden_cable_count: number
  created_at: string
  updated_at: string
}

/** A row of `GET floor-plan-trays/?view=table`. */
export interface CableTrayRow {
  id: string
  name: string
  kind: string
  color: string
  tray_type: { id: string; name: string } | null
  /** Null: a plan the reader may not view. */
  floor_plan: { id: string; name: string } | null
  site: { id: string; name: string } | null
  level: TrayLevel
  level_display: string
  elevation_mm: number | null
  width_mm: number | null
  side_height_mm: number | null
  capacity: number | null
  lane_names: string[]
  cable_count: number
  hidden_cable_count: number
  description: string
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

/** `GET floor-plan-trays/<id>/`. */
export type CableTray = CableTrayRow &
  Pick<FloorPlanTray, "points" | "cables"> & {
    /** What was changed on it since it got its type. */
    type_changes: TrayTypeField[]
  }

/** `GET floor-plan-trays/fill/`. */
export interface TrayFill {
  id: string
  /** Of the fullest lane. */
  full_percent: number
  too_full: boolean
  lanes: { id: string | null; name: string; full_percent: number }[]
}

export interface RaisedFloorArea {
  id: string
  /** The whole cells it covers; a polygon's are set from its points. */
  x: number
  y: number
  width: number
  height: number
  /** A polygon outline in cell units; empty for the rectangle above. */
  points: [number, number][]
  /** Void depth under the finished floor (mm). */
  plenum_mm: number
  label: string
  color: string
  created_at: string
  updated_at: string
}

export interface RaisedFloorAreaWritePayload {
  floor_plan_id?: string
  x?: number
  y?: number
  width?: number
  height?: number
  points?: [number, number][]
  plenum_mm?: number
  label?: string
  color?: string
}

/** A door/passage span on one wall segment. `from`/`to` are cell units along
 * segment `seg`; `height_mm` null renders the standard 2100 door. */
export interface FloorPlanWallOpening {
  seg: number
  from: number
  to: number
  height_mm: number | null
  /** A door's leaf: hinged at the span's start or end, swinging to the
   * left or the right of the segment's direction. Neither: a plain
   * opening. */
  hinge?: "start" | "end"
  side?: "left" | "right"
}

export interface FloorPlanWall {
  id: string
  label: string
  /** [[x, y], …] in cell units, to 0.001 cell: on the half-cell lattice
   * when drawn by hand, exactly on the outline when made from an area. */
  points: [number, number][]
  /** null = full height (the plan's ceiling). */
  height_mm: number | null
  /** null = the material's, else 100 mm. */
  thickness_mm?: number | null
  /** null = the plan's `wall_material`. */
  material?: BuildingMaterialRef | null
  /** "" = the material's. */
  color: string
  openings: FloorPlanWallOpening[]
  /** An outer wall: copied to new levels, outlines the 3D slab. */
  exterior?: boolean
  /** The area the wall was made from, while linked to it: the wall moves
   * with the area, and a reshape offers to rebuild it. */
  source_area?: string | null
  created_at: string
  updated_at: string
}

export type FloorPlanAreaBorder = "solid" | "dashed" | "none"

/** How an area type fills its areas. */
export type AreaPattern = "solid" | "hatched" | "crosshatched" | "dotted"

/** An area type - the editable catalog of what a plain floor-plan area is
 * (Parking, Fence, Road, Gate…), with its colour, fill pattern and icon.
 * Nothing is seeded. */
export interface AreaType {
  id: string
  numid: number | null
  name: string
  slug: string
  /** #rrggbb or "" for none. */
  color: string
  pattern: AreaPattern
  /** Lucide icon name, or "". */
  icon: string
  description: string
  area_count: number
  created_at: string
  updated_at: string
}

/** How a building material looks; the floor plan draws the textures. */
export type MaterialTexture =
  | "plain"
  | "concrete"
  | "brick"
  | "blocks"
  | "drywall"
  | "wood"
  | "metal"
  | "glass"
  | "ceiling_tiles"

/** How a wall, a ceiling or a plan names its material (and `?picker=1` on
 * /api/building-materials/). */
export interface BuildingMaterialRef {
  id: string
  name: string
  texture: MaterialTexture
  /** #rrggbb or "" for the texture's own. */
  color: string
  /** Of a wall or ceiling with no thickness of its own. */
  thickness_mm: number | null
}

/** What walls and ceilings are made of: an editable list per tenant. */
export interface BuildingMaterial extends BuildingMaterialRef {
  numid: number | null
  slug: string
  description: string
  /** The walls that name it themselves. */
  wall_count: number
  created_at: string
  updated_at: string
}

export interface BuildingMaterialWritePayload {
  name: string
  slug?: string
  texture?: MaterialTexture
  color?: string
  thickness_mm?: number | null
  description?: string
}

/** A sensitivity label - the editable catalog PDF reports are marked with
 * (Public, Internal, Confidential…), coloured like a status, with an
 * optional Lucide icon. `is_default`: new reports start with it. */
export interface SensitivityLabel {
  id: string
  numid: number | null
  name: string
  slug: string
  /** #rrggbb or "" for none. */
  color: string
  text_color: string
  /** Lucide icon name, or "". */
  icon: string
  description: string
  weight: number
  is_default: boolean
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

/** `?picker=1` on /api/sensitivity-labels/. */
export type SensitivityLabelRef = Pick<
  SensitivityLabel,
  | "id"
  | "numid"
  | "name"
  | "slug"
  | "color"
  | "text_color"
  | "icon"
  | "is_default"
>

export interface SensitivityLabelWritePayload {
  name: string
  slug?: string
  color?: string
  icon?: string
  description?: string
  weight?: number
  is_default?: boolean
}

/** How an area names its type (and `?picker=1` on /api/area-types/). */
export interface AreaTypeRef {
  id: string
  name: string
  color: string
  pattern: AreaPattern
  icon: string
}

export interface AreaTypeWritePayload {
  name: string
  slug?: string
  color?: string
  pattern?: AreaPattern
  icon?: string
  description?: string
}

/** The floor plan a click on an area, label or Site map outline opens
 * (docs: floor-plans "Opens links"). */
export interface FloorPlanOpensRef {
  id: string
  name: string
  stack_name: string | null
  kind: "plan" | "view"
  /** Whether the reader may change it - a Back button needs it. */
  can_change: boolean
}

/** The label a Back button keeps on the plan its shape opens. */
export interface FloorPlanBackLabelRef {
  id: string
  floor_plan_id: string
  floor_plan_name: string
  text: string
}

/** What an area or label opens: absent from older payloads. */
export interface FloorPlanOpensFields {
  opens?: FloorPlanOpensRef | null
  /** It opens a plan the reader may not view. */
  opens_hidden?: boolean
  back_label?: FloorPlanBackLabelRef | null
}

/** A room, a location or a plain area drawn on a floor: a rotated rectangle
 * or a polygon, under the tiles (docs: floor-plans "Rooms, areas and
 * labels"). Coordinates are cell units. */
export interface FloorPlanArea extends FloorPlanOpensFields {
  id: string
  shape: "rect" | "polygon"
  /** The rectangle (polygon: its bounding box, read-only). */
  x: number
  y: number
  width: number
  height: number
  /** Degrees about the rectangle's centre; 0 for a polygon. */
  rotation: number
  /** [[x, y], …] - a polygon's outline; [] for a rectangle. */
  points: [number, number][]
  room: { id: string; name: string; code: string; color: string } | null
  location: { id: string; name: string; color: string } | null
  /** What a plain area is (never set while a room or location is linked):
   * its colour, fill pattern and icon. Absent from older payloads. */
  area_type?: AreaTypeRef | null
  /** Overrides the linked object's name. */
  label: string
  /** Blank: the room's or location's colour, else the type's. */
  color: string
  fill_opacity: number
  border: FloorPlanAreaBorder
  show_name: boolean
  /** How the name is drawn, over the plan's default (`state.area_names`);
   * a key left out inherits. Absent from older payloads. */
  name_style?: AreaNameStyle
  z: number
  locked: boolean
  created_at: string
  updated_at: string
}

/** Where an area's name sits in its box (inside its walls). */
export type AreaNamePosition =
  | "top-left"
  | "top"
  | "top-right"
  | "left"
  | "center"
  | "right"
  | "bottom-left"
  | "bottom"
  | "bottom-right"

/** An area name's look: each key optional, one left out inherits. `color`
 * "" is Auto (the theme-aware ink). */
export interface AreaNameStyle {
  position?: AreaNamePosition
  size?: "s" | "m" | "l"
  color?: string
  plate?: boolean
}

export interface FloorPlanAreaWritePayload {
  floor_plan_id?: string
  /** `bulk/` create only: the draft's id for the area, which a wall saved
   * with it may name as its `source_area_id`. */
  key?: string
  shape?: FloorPlanArea["shape"]
  x?: number
  y?: number
  width?: number
  height?: number
  rotation?: number
  points?: [number, number][]
  room_id?: string | null
  location_id?: string | null
  area_type_id?: string | null
  opens_id?: string | null
  label?: string
  color?: string
  fill_opacity?: number
  border?: FloorPlanAreaBorder
  show_name?: boolean
  name_style?: AreaNameStyle
  z?: number
  locked?: boolean
}

/** The palette a label's colour comes from; "" is the theme's ink. */
export type FloorPlanLabelColor =
  "" | "muted" | "red" | "amber" | "green" | "blue" | "violet"

/** Free text on a floor ("North side", "Loading dock"). Its size is the
 * text's height on the floor in millimetres, so it scales with the plan. */
export interface FloorPlanLabel extends FloorPlanOpensFields {
  id: string
  text: string
  x: number
  y: number
  /** null: sized to the text. */
  width: number | null
  height: number | null
  rotation: number
  font_mm: number
  weight: "normal" | "bold"
  align: "left" | "center" | "right"
  color: FloorPlanLabelColor
  /** An opaque chip behind the text, so it reads over lines. */
  plate: boolean
  /** The plate's fill from the same palette; "" = the background. Absent
   * from older payloads. */
  plate_color?: FloorPlanLabelColor
  /** A back label: the id of the area or label whose Back button made it. */
  pair_id?: string | null
  z: number
  locked: boolean
  created_at: string
  updated_at: string
}

export interface FloorPlanLabelWritePayload {
  floor_plan_id?: string
  text?: string
  x?: number
  y?: number
  width?: number | null
  height?: number | null
  rotation?: number
  font_mm?: number
  weight?: FloorPlanLabel["weight"]
  align?: FloorPlanLabel["align"]
  color?: FloorPlanLabelColor
  plate?: boolean
  plate_color?: FloorPlanLabelColor
  opens_id?: string | null
  z?: number
  locked?: boolean
}

interface BulkPart<T> {
  create?: T[]
  /** `version`: the row's updated_at the edit is based on - a 409 when it
   * changed since. */
  update?: (T & { id: string; version?: string })[]
  delete?: (string | { id: string; version?: string })[]
}

/** POST /api/floor-plans/<id>/bulk/ - tiles, areas, labels, walls, raised
 * floors and trays in one transaction; the fresh lists come back. */
export interface FloorPlanBulkPayload {
  tiles?: BulkPart<FloorPlanTileWritePayload>
  areas?: BulkPart<FloorPlanAreaWritePayload>
  labels?: BulkPart<FloorPlanLabelWritePayload>
  walls?: BulkPart<FloorPlanWallWritePayload>
  raised_floors?: BulkPart<RaisedFloorAreaWritePayload>
  cable_paths?: {
    upsert?: CablePathUpsert[]
    delete?: (string | { cable: string; version?: string })[]
  }
  /** New cables (Connect to…), made before the routes, in a planned
   * status; all or nothing. */
  cables?: { create: BulkCableCreate[] }
  /** New trays - runs kept from "After placing". `key` is the draft's id
   * for one, which `tray_order` of the paths saved with it may name. A
   * tray with no name is called "Run N". */
  trays?: {
    create?: BulkTrayCreate[]
    /** A tray update writes its cables only when it carries `cable_ids`. */
    update?: (FloorPlanTrayWritePayload & { id: string; version?: string })[]
    delete?: (string | { id: string; version?: string })[]
  }
}

export interface BulkTrayCreate {
  key: string
  points: [number, number][]
  level?: TrayLevel
  elevation_mm?: number | null
  name?: string
  kind?: string
  color?: string
  capacity?: number | null
  /** Left out: the default type. Null: none. */
  tray_type_id?: string | null
  description?: string
  cable_ids?: string[]
}

/** A cable's route to store: routed on the server when `legs` is left out,
 * else the legs given (measured on the server). `write_length` fills a
 * blank or computed length; `replace_length` also one a person entered. */
export interface CablePathUpsert {
  cable: string
  kind?: StoredCablePath["kind"]
  /** A manual leg may carry the height it runs at (a suggested run left
   * as the cable's own path), for its drops. */
  legs?: { points: [number, number][]; elevation_mm?: number }[]
  tray_order?: string[]
  /** The stored path's version the route is based on. */
  version?: string
  write_length?: boolean
  replace_length?: boolean
  /** The cable's updated_at the length write is based on. */
  cable_version?: string
  /** A riser tile of this plan: the cable is routed between floors through
   * it (and the riser it pairs with), on the server; `legs` are not sent. */
  riser?: string
}

export interface FloorPlanBulkResult {
  tiles: FloorPlanTile[]
  areas: FloorPlanArea[]
  labels: FloorPlanLabel[]
  /** The cable paths the save wrote. */
  cable_paths?: StoredCablePath[]
  /** The trays the save made, by the key each was sent with. */
  trays?: { key: string; id: string }[]
  /** The cables the save made, by the key each was sent with. */
  cables?: { key: string; id: string }[]
  walls?: FloorPlanWall[]
  raised_floors?: RaisedFloorArea[]
  /** The plan's trays afterwards. */
  tray_rows?: FloorPlanTray[]
}

/** GET /api/floor-plans/{id}/contents/ - everything drawn on a plan in one
 * read, every row (no pagination), each kind as its own list returns it. */
export interface FloorPlanContents {
  /** Newest updated_at across the rows; null for an empty plan. */
  version: string | null
  tiles: FloorPlanTile[]
  trays: FloorPlanTray[]
  walls: FloorPlanWall[]
  raised_floors: RaisedFloorArea[]
  areas: FloorPlanArea[]
  labels: FloorPlanLabel[]
  /** The stored cable routes (documented), each with its `cable`. */
  cable_paths?: (StoredCablePath & { cable: string })[]
}

export interface FloorPlanWallWritePayload {
  floor_plan_id?: string
  label?: string
  points?: [number, number][]
  height_mm?: number | null
  thickness_mm?: number | null
  color?: string
  openings?: FloorPlanWallOpening[]
  /** An area of the same plan - in a `bulk/` save also the draft key of an
   * area created in it. null unlinks. */
  source_area_id?: string | null
}

export interface FloorPlanTrayWritePayload {
  floor_plan_id?: string
  name?: string
  kind?: string
  color?: string
  points?: [number, number][]
  level?: TrayLevel
  elevation_mm?: number | null
  capacity?: number | null
  width_mm?: number | null
  side_height_mm?: number | null
  /** In the draft of a plan; `tray_type_id` is what is sent. */
  tray_type?: { id: string; name: string } | null
  tray_type_id?: string | null
  replace_lanes?: boolean
  description?: string
  cable_ids?: string[]
}

/** A building (or any location) outlined on the Site map. */
export interface SiteMapOutline {
  id: string
  site_id: string
  location_id: string | null
  location: {
    id: string
    name: string
    code: string
    /** What the location is drawn with: its own colour, else its type's. */
    color: string
    icon: string
    location_type: LocationTypeRef | null
  } | null
  /** [[lat, lng], …], 3 to 500 points, never closed. */
  points: [number, number][]
  label: string
  color: string
  z: number
  locked: boolean
  /** The label drawn: its own, else the location's code, else its name. */
  display_label: string
  /** The colour drawn: its own, else the type's, else the location's; "" =
   * neutral. */
  display_color: string
  /** The floor plan Open floor plan opens, in place of the location's. */
  opens?: FloorPlanOpensRef | null
  opens_hidden?: boolean
  created_at: string
  updated_at: string
}

/** `POST /api/floor-plans/from-map/` - the new site-wide floor, with how
 * many outlines became areas and the labels of those that could not. */
export interface FloorPlanFromMap extends FloorPlan {
  areas_created: number
  outlines_skipped: string[]
}

export interface SiteMapOutlineWritePayload {
  site_id?: string
  location_id?: string | null
  points?: [number, number][]
  label?: string
  color?: string
  z?: number
  locked?: boolean
  opens_id?: string | null
}

/** `GET /api/site-map-outlines/<id>/drilldown/` - what is inside it. */
export interface SiteMapOutlineDrilldown {
  id: string
  display_label: string
  display_color: string
  site: { id: string; name: string }
  location: SiteMapOutline["location"]
  /** In the location and under it, as far as the reader may view; null for
   * an outline with no location. */
  counts: {
    locations: number
    rooms: number
    racks: number
    devices: number
  } | null
  floor_plans: {
    id: string
    name: string
    location: { id: string; name: string } | null
    site_wide: boolean
    floor_count: number
    first_floor_id: string | null
  }[]
  /** The floor "Open floor plan" opens. */
  open_floor_id: string | null
}

/** A geographic cable run on the site map - the outside-plant tray. */
export interface CableRoute {
  id: string
  numid: number | null
  name: string
  kind: string
  color: string
  waypoints: [number, number][]
  description: string
  cables: TrayCableMini[]
  created_at: string
  updated_at: string
}

export interface SiteMapCableEnd {
  lat: number
  lng: number
  device_id: string
  device_name: string
  /** The end's site. An unplaced device is drawn at its site's point, and
   * that device is absent from the map's (placed-only) device list, so this
   * is the only way to tell the end belongs to a hidden site. */
  site_id: string | null
  port: string
  kind: string
}

export interface SiteMapCable {
  id: string
  label: string
  type: string
  color: string
  status: { name: string; color: string } | null
  fiber_count: number | null
  a: SiteMapCableEnd
  z: SiteMapCableEnd
  route_ids: string[]
  same_point: boolean
  /** `?include=capacity` only - see `SiteMapLineCapacity`. The links its
   * strands carry, `a` at its A end: a trunk lists one per patched strand. */
  capacity?: SiteMapCapacity | null
  links?: SiteMapLink[]
  link_count?: number
}

/** Many cables between the same two sites, or inside one: a line with a
 * number, whose cables are listed by `?between=<site>,<site>`. */
export interface SiteMapCableBundle {
  id: string
  a: { site_id: string; name: string; lat: number; lng: number }
  z: { site_id: string; name: string; lat: number; lng: number }
  count: number
}

/** `GET /api/site-map/cables/`. */
export interface SiteMapCables {
  cables: SiteMapCable[]
  bundles?: SiteMapCableBundle[]
}

export interface CableRouteWritePayload {
  name?: string
  kind?: string
  color?: string
  waypoints?: [number, number][]
  description?: string
  cable_ids?: string[]
}

/** One cable resolved to its endpoint tiles on a plan (A↔B). */
export interface FloorPlanCablePath {
  id: string
  label: string
  color: string
  type: string
  /** The type's display name ("Cat6"), "" without a type. */
  type_display?: string
  /** The cable's own diameter, else its cable type's; null when unknown. */
  outer_diameter_mm?: number | null
  /** The same for the smallest radius it may bend in. */
  min_bend_mm?: number | null
  /** The cable's status, with whether it means planned work. */
  status?: (StatusMini & { is_planned: boolean }) | null
  /** The stored length, in `length_unit`; null when none is recorded. */
  length?: number | null
  length_unit?: string
  /** Where the length came from: "" a person entered it, "computed" a
   * floor-plan route worked it out. */
  length_source?: "" | "computed"
  /** The cable's stored route on this plan (documented), or null. */
  path?: StoredCablePath | null
  /** Each end tile's top above the floor (mm): a rack's height, else 0 -
   * the drop term of the route length the plan works out. */
  a_top_mm?: number
  b_top_mm?: number
  /** Tile ids at each end (device tile, else the device's rack tile). */
  a_tiles: string[]
  b_tiles: string[]
  /** Endpoint device + port name per termination - lets the 3D room anchor
   * the run to the exact photo-port quad. */
  a_points: FloorPlanCableEnd[]
  b_points: FloorPlanCableEnd[]
  /** The ends on no tile of this plan (older servers leave them out). */
  a_far?: FloorPlanCableFar[]
  b_far?: FloorPlanCableFar[]
  tray_ids: string[]
}

/** An end of a plan's cable on no tile of the plan: the device and port,
 * the floor of the plan's stack it stands on, and what to place to bring
 * it here when it is on the plan's site - or, Hidden (#453), nothing. */
export type FloorPlanCableFar =
  | {
      device: string
      port: string
      device_name?: string
      hidden?: undefined
      floor_plan?: { id: string; name: string } | null
      place?: { kind: "device" | "rack" | "cabinet"; id: string } | null
    }
  | { device: null; port: null; hidden: true }

/** A device as a floor plan panel names it: what it is and where it stands. */
export interface FloorPlanPanelDevice {
  id: string
  name: string
  role: { id: string; name: string; color: string } | null
  status: StatusMini | null
  site: { id: string; name: string } | null
  location: { id: string; name: string } | null
  rack: { id: string; name: string } | null
  cabinet: { id: string; name: string } | null
  position: number | null
  face: string
  u_height: number | null
}

/** One end of a cable in the cable panel - Hidden (#453) names nothing. */
export type FloorPlanCablePanelEnd =
  | { hidden: true; device?: undefined; port?: undefined }
  | {
      hidden?: undefined
      device: FloorPlanPanelDevice | null
      port:
        | ({
            kind: string
            id: string
            name: string
            label: string
            type: string
            type_display: string
            description: string
          } & Partial<{
            speed: string
            enabled: boolean
            mode: string
            mac_address: string
            vlan: {
              id: string
              vlan_id: number
              name: string
              color: string
            } | null
            ip_addresses: { id: string; ip_address: string }[]
            tagged_vlan_count: number
            lag: { id: string; name: string } | null
            /** From the device's last SNMP poll; null when never polled. */
            observed: {
              oper_status: string
              admin_status: string
              speed_mbps: string
            } | null
          }>)
        | null
    }

/** GET /api/floor-plans/{id}/cable-panel/{cable}/ */
export interface FloorPlanCablePanel {
  id: string
  numid: number | null
  label: string
  /** The cable's display name ("Cable #12" without a label). */
  name: string
  type: string
  type_display: string
  color: string
  status: StatusMini | null
  length: number | null
  length_unit: string
  length_source: "" | "computed"
  description: string
  ends: { A: FloorPlanCablePanelEnd[]; B: FloorPlanCablePanelEnd[] }
}

export interface FloorPlanPanelCheck {
  id: string
  name: string
  kind: string
  status: CheckStatus
  ip: string
  last_checked: string | null
  since: string | null
  latency_ms: number | null
}

/** One entry of a detail panel's layout: a section heading or a field
 * (a built-in key, a computed block, or `cf:<key>`). */
export type PanelLayoutItem = { section: string } | { field: string }

export type PanelObjectKind = "device" | "rack" | "cabinet"

export type PanelLayoutScope =
  | "default"
  | "device_type"
  | "device_role"
  | "profile"
  | "rack_type"
  | "rack_role"
  | "cabinet_type"
  | "cabinet_role"

/** The layout a panel was drawn with (`id` null: the built-in default). */
export interface PanelLayoutResolved {
  id: string | null
  scope: PanelLayoutScope | "preview"
  scope_id: string | null
  scope_name: string
  items: PanelLayoutItem[]
  /** The fields a 2D plan callout adds under the name (at most 3). */
  callout?: string[]
}

/** /api/panel-layouts/ - a tenant's saved layout. */
export interface PanelLayoutRow {
  id: string
  object_kind: PanelObjectKind
  scope: PanelLayoutScope
  scope_id: string | null
  scope_name: string
  items: PanelLayoutItem[]
  /** The fields a 2D plan callout adds under the name (at most 3). */
  callout: string[]
  updated_at: string
}

/** /api/panel-layouts/catalog/ */
export type PanelLayoutCatalog = Record<
  PanelObjectKind,
  {
    fields: { key: string; label: string; computed: boolean }[]
    scopes: PanelLayoutScope[]
    default: PanelLayoutItem[]
    cf_model: string
    /** The attributes a callout may show (and any `cf:<key>`). */
    callout_fields: string[]
    callout_max: number
  }
>

export interface PanelCustomFieldValue {
  key: string
  label: string
  type: string
  value: string
}

type PanelRef = { id: string; name: string }
type PanelTag = { id: number; name: string; color: string }

/** A rack's or cabinet's device, as its panel lists it. */
export type PanelContentDevice = Omit<
  FloorPlanPanelDevice,
  "site" | "location" | "rack" | "cabinet"
> & {
  device_type: string
  rail: string
  rail_offset_mm: number | null
  check: CheckStatus | null
}

interface PanelCommon {
  hidden?: undefined
  layout: PanelLayoutResolved
  custom_fields: PanelCustomFieldValue[]
}

export interface DeviceTilePanel extends PanelCommon {
  kind: "device"
  device: FloorPlanPanelDevice & {
    numid: number | null
    device_type: { id: string; model: string; manufacturer: string } | null
    platform: PanelRef | null
    serial_number: string
    asset_tag: string
    primary_ip: { id: string; ip_address: string; dns_name: string } | null
    secondary_ip: { id: string; ip_address: string; dns_name: string } | null
    oob_ip: { id: string; ip_address: string; dns_name: string } | null
    tenant: PanelRef | null
    description: string
    software_version: string
    tags: PanelTag[]
    profiles: { id: string; name: string; color: string }[]
  }
  /** Present only when the layout asks for it. */
  monitoring?: {
    status: CheckStatus | null
    counts: Partial<Record<CheckStatus, number>>
    checks: FloorPlanPanelCheck[]
  }
  ports?: {
    total: number
    connected: number
    free: number
    disabled: number
    observed: boolean
    up: number | null
    down: number | null
  }
  ips?: {
    id: string
    ip_address: string
    dns_name: string
    interface: string
  }[]
  /** The preview block: the type's photos, else the model the room draws.
   * Present only when the layout asks for it. */
  preview?: {
    front_image: string | null
    rear_image: string | null
    model: Model3DEffective | null
    model_ports: ModelPortsDoc | null
    width_mm: number | null
    height_mm: number | null
    depth_mm: number | null
  }
}

export interface RackTilePanel extends PanelCommon {
  kind: "rack"
  rack: {
    id: string
    numid: number | null
    name: string
    facility_id: string
    role: { id: string; name: string; color: string } | null
    status: StatusMini | null
    site: PanelRef | null
    location: PanelRef | null
    rack_type: PanelRef | null
    u_height: number
    tenant: PanelRef | null
    description: string
    tags: PanelTag[]
  }
  monitoring: { status: CheckStatus | null }
  devices: PanelContentDevice[]
  used_units: number
  hidden_count: number
}

export interface CabinetTilePanel extends PanelCommon {
  kind: "cabinet"
  cabinet: {
    id: string
    numid: number | null
    name: string
    facility_id: string
    role: { id: string; name: string; color: string } | null
    status: StatusMini | null
    site: PanelRef | null
    location: PanelRef | null
    cabinet_type: PanelRef | null
    /** Outer width × height × depth (mm), when all are known. */
    size_mm: [number, number, number] | null
    tenant: PanelRef | null
    description: string
    tags: PanelTag[]
  }
  monitoring: { status: CheckStatus | null }
  devices: PanelContentDevice[]
  hidden_count: number
}

/** GET /api/floor-plans/{id}/tile-panel/{tile}/ (and the settings
 * preview). */
export type FloorPlanTilePanel =
  | { kind: PanelObjectKind; hidden: true; empty?: undefined }
  | DeviceTilePanel
  | RackTilePanel
  | CabinetTilePanel

/** Where one leg of a stored route starts or ends: the tile it was routed
 * from and that tile's centre then (cells). */
export interface CablePathAnchor {
  /** "R": a riser the route leaves the floor by. */
  end: "A" | "B" | "R"
  tile: string
  device: string | null
  at: [number, number]
  riser?: true
}

/** The riser a route between floors leaves this floor by. A stored path
 * names only its tile and the vertical run; a preview names the pair. */
export interface CablePathRiser {
  tile: string
  riser_mm: number
  label?: string
  pair?: string
  pair_label?: string
  floor_plan?: { id: string; name: string }
}

/** One leg of a stored route - one per far tile (a breakout has several). */
export interface CablePathLeg {
  from: CablePathAnchor
  to: CablePathAnchor
  /** The centreline, A to B, in cells. */
  points: [number, number][]
  /** The trays it rides, in travel order. */
  trays: {
    id: string
    entry: [number, number]
    exit: [number, number]
    elevation_mm: number
  }[]
  /** Free points of a hand-drawn run. */
  waypoints: [number, number][]
  /** The height (mm) a run with no tray keeps - a suggested run left as
   * the cable's own path. */
  elevation_mm?: number
}

/** A cable's route on a plan, stored (documented) or computed (a preview,
 * without id/version). Lengths in millimetres. */
export interface StoredCablePath {
  id?: string
  kind: "trays" | "manual" | "direct"
  /** A route between floors: this floor's part, to its riser; the
   * lengths are the whole cable's. */
  riser?: CablePathRiser | null
  legs: CablePathLeg[]
  tray_order: string[]
  run_mm: number
  drop_a_mm: number
  drop_b_mm: number
  /** Level changes and service loops. */
  extra_mm: number
  slack_mm: number
  /** The total, by the tenant's length rules. */
  length_mm: number
  computed_at?: string | null
  /** Out of date: an end's tile moved, or a tray it rides changed. */
  stale?: boolean
  version?: string | null
}

/** One cable in a route preview - POST /api/floor-plans/<id>/cable-plan/ */
export interface CablePlanRow {
  id: string
  label: string
  length: number | null
  length_unit: string
  length_source: "" | "computed"
  can_change: boolean
  /** The stored route, if any. */
  path: StoredCablePath | null
  /** The computed route; null with `reason` when there is none. */
  route: StoredCablePath | null
  reason: string
  reachable?: boolean
  /** Computed minus stored length (mm), null without a stored length. */
  delta_mm: number | null
  /** A save would fill the length without being asked to replace it. */
  write_length: boolean
  /** How `route` goes: through trays, along a suggested run, or direct. */
  via?: CablePlanVia | null
  /** The suggested runs (`CablePlanSuggestion.key`) the route uses. */
  suggestions?: string[]
  /** The cable's updated_at, for a length write's conflict check. */
  cable_version?: string | null
  /** With `objects`: the other end - the device and port, or Hidden. */
  far?: { hidden: boolean; device_name: string | null; port: string | null }[]
  /** With `objects`: the other end is not on this floor (not routed). */
  off_floor?: boolean
  /** It leaves the floor and is not routed: the nearest riser it would
   * leave by. */
  via_riser?: string
}

export type CablePlanVia = "trays" | "suggest" | "direct" | "riser"

/** A run suggested where no tray joins a cable's ends. */
export interface CablePlanSuggestion {
  key: string
  level: TrayLevel
  elevation_mm: number
  /** The whole run, tile centre to tile centre. */
  points: [number, number][]
  /** The part a new tray takes; null when nothing new is needed. */
  run: [number, number][] | null
  cable_ids: string[]
}

export interface CablePlanPreview {
  cables: CablePlanRow[]
  /** Runs suggested for cables no tray path serves (`suggest_runs`). */
  suggestions?: CablePlanSuggestion[]
  truncated: boolean
  hidden_count: number
  cell_mm: number
  /** The CAD drawing's scale source; "assumed" when it was never set. */
  scale_source: string | null
}

/** POST /api/floor-plans/<id>/cable-plan/ - what to preview, against the
 * unsaved draft. */
export interface CablePlanRequest {
  cable_ids?: string[]
  /** What was just placed: its cables to objects on this floor. */
  objects?: { kind: "device" | "rack" | "cabinet"; id: string }[]
  positions?: Record<
    string,
    { x: number; y: number; width?: number; height?: number }
  >
  new_tiles?: {
    id: string
    x: number
    y: number
    width: number
    height: number
    link_kind: string
    link_id: string
  }[]
  removed_tiles?: string[]
  /** Saved trays the draft deletes. */
  removed_trays?: string[]
  /** Trays as the draft has them: new ones, and saved ones (by their id)
   * reshaped. */
  draft_trays?: {
    id: string
    points: [number, number][]
    level: TrayLevel
    elevation_mm?: number | null
  }[]
  choices?: Record<string, { via: "auto" | CablePlanVia; tray_ids?: string[] }>
  suggest_runs?: boolean
  keep_runs?: boolean
  run_level?: "overhead" | "underfloor"
}

/** What kind of cable Connect to… plans: network (interfaces and panel
 * ports), console or power. */
export type ConnectFamily = "data" | "console" | "power"

/** A port as Connect to… pairs it. `media` is "" when the type does not
 * say; `cage` is an empty transceiver cage. */
export interface ConnectPort {
  kind: string
  id: string
  name: string
  device: string
  device_name: string
  type: string
  media: "" | "copper" | "fibre" | "dac" | "cage"
  connector: string
  speed_mbps: number | null
  uplink: boolean
  mgmt_only: boolean
  poe_mode: string
}

/** A port pair - a new cable - in a Connect to… preview. */
export interface ConnectPair {
  key: string
  a: ConnectPort
  b: ConnectPort
  /** A cable type that fits the pair, or "". */
  type: string
  route: StoredCablePath | null
  via: CablePlanVia | null
  suggestions: string[]
  /** Why there is no route (both ends on one tile). */
  reason: string
  /** Why a pair the user edited is not valid; "" when it is. */
  error: string
}

/** POST /api/floor-plans/<id>/cable-plan/ with `mode: "new"`. */
export interface ConnectRequest extends Omit<
  CablePlanRequest,
  "cable_ids" | "objects"
> {
  mode: "new"
  source: { kind: "device" | "rack" | "cabinet"; id: string }[]
  targets: { kind: "device" | "rack" | "cabinet"; id: string }[]
  family?: ConnectFamily
  per_target?: number
  include_mgmt?: boolean
  /** Ports the draft's new cables already take. */
  exclude_ports?: { kind: string; id: string }[]
  /** The pairs as the user edited them; without, the server proposes. */
  pairs?: {
    key: string
    a: { kind: string; id: string }
    b: { kind: string; id: string }
  }[]
}

export interface ConnectPreview {
  pairs: ConnectPair[]
  /** Device pairs that got fewer cables than asked, and why. */
  short: {
    a_device: { id: string; name: string }
    b_device: { id: string; name: string }
    made: number
    reason: string
  }[]
  /** The tenant's planned cable statuses - what a new cable may take. */
  statuses: { id: string; name: string; color: string }[]
  can_add: boolean
  suggestions?: CablePlanSuggestion[]
  cell_mm: number
  scale_source: string | null
}

/** A new cable in a floor plan's save (Connect to…): the cable payload
 * with the draft's `key`, which `cable_paths` may name as `cable`. */
export interface BulkCableCreate {
  key: string
  a: { kind: string; id: string }[]
  b: { kind: string; id: string }[]
  type?: string
  color?: string
  status_id: string
}

/** One end of a plan's cable: the device and port, or - on a device the
 * reader may not view (#453) - nothing but `hidden`. */
export type FloorPlanCableEnd =
  | {
      device: string
      port: string
      /** The device's name. */
      device_name?: string
      hidden?: undefined
    }
  | { device: null; port: null; hidden: true }

/** A tray as the routing editor sees it. */
export interface TrayRef {
  id: string
  name: string
  level: string
  elevation_mm: number | null
}

/** What a cable follows on one floor plan - GET/PUT /api/cables/{id}/routing/ */
export interface CableRouting {
  mode: "trays" | "point-to-point"
  /** The trays it rides, in run order. Empty means point-to-point. */
  trays: TrayRef[]
  /** Every tray on the plan - the pick list. */
  available: TrayRef[]
  /** The route stored on this plan, null when there is none. */
  path: StoredCablePath | null
  /** PUT only: true when a route was stored; false when the trays named do
   * not connect the two ends (they stay assigned, no path is stored); null
   * when no route applies (an end off the plan, or both on one tile). */
  reachable?: boolean | null
  /** PUT only: why no route was stored. */
  detail?: string
}

export interface FloorPlanWritePayload {
  name?: string
  /** Required on create unless stack_id or location_id gives it. */
  site_id?: string
  /** Null: the whole site. */
  location_id?: string | null
  stack_id?: string
  floor_order?: number
  grid_width?: number
  grid_height?: number
  cell_mm?: number
  ceiling_mm?: number
  slab_mm?: number
  wall_material_id?: string | null
  ceiling_material_id?: string | null
  ceiling_color?: string
  ceiling_thickness_mm?: number | null
  background_opacity?: number
  background_shown?: boolean
  map_opacity?: number
  map_shown?: boolean | null
  state?: Record<string, unknown>
  layout_mode?: FloorPlanLayoutMode
  description?: string
  tag_ids?: number[]
}

/** GET /api/floor-plans/<id>/state/ - live per-tile metrics, keyed by tile id. */
export type FloorTileCheck =
  "up" | "down" | "degraded" | "stale" | "unknown" | "skipped"

export interface FloorTileRackState {
  kind: "rack"
  used_units: number
  u_height: number
  power: RackPower
  /** Heat load vs cooling capacity (#434), as the rack page reads it. */
  cooling?: RackCooling
  total_weight_kg: number
  max_weight_kg: number | null
  device_count: number
  check: FloorTileCheck | null
}

/** A DIN-rail cabinet's tile: its devices and rails, and the worst check of
 * its devices. */
export interface FloorTileCabinetState {
  kind: "cabinet"
  device_count: number
  rail_count: number
  check: FloorTileCheck | null
}

export interface FloorTileDeviceState {
  kind: "device"
  status: string | null
  check: FloorTileCheck | null
}

export interface FloorPlanLiveState {
  as_of: string
  tiles: Record<
    string,
    FloorTileRackState | FloorTileCabinetState | FloorTileDeviceState
  >
}

/* ── External sync: Windows DHCP/DNS + virtualization ───────────────────── */

export interface IntegrationsEnabled {
  dhcp: boolean
  dns: boolean
  virtualization: boolean
}

export interface WindowsConnection {
  id: string
  name: string
  host: string
  port: number
  use_tls: boolean
  verify_ssl: boolean
  auth_mode: "ntlm" | "kerberos"
  username: string
  password_set: boolean
  dhcp_enabled: boolean
  dns_enabled: boolean
  poll_interval_minutes: number
  /** Where addresses this connection discovers may land. Empty vrf_id =
   * the Global VRF, a real routing context rather than "unset". */
  vrf_id: string | null
  vrf_name: string
  vrf_mode: "pinned" | "search"
  /** What the last run saw but couldn't record - an address with no
   * prefix, a host with no matching site. Not errors. */
  last_sync_skipped: string[]
  enabled: boolean
  last_sync_at: string | null
  last_sync_status: string
  last_sync_error: string
  /** DHCP leases across the connection's scopes. */
  lease_count: number
  /** DNS zones on the connection. */
  zone_count: number
  created_at: string
  updated_at: string
}

export interface DhcpScopeOption {
  option_id: number | null
  name: string
  value: string[]
}

export interface DhcpScope {
  id: string
  /** Null = a local (Danbyte-owned) scope with no Windows server behind it. */
  connection: string | null
  connection_name: string | null
  is_local: boolean
  scope_id: string
  name: string
  description: string
  state: string
  start_range: string | null
  end_range: string | null
  subnet_mask: string | null
  lease_duration: string
  options: DhcpScopeOption[]
  prefix: string | null
  prefix_cidr: string | null
  vrf_name: string | null
  lease_sync: boolean
  reservation_count: number
  drift_count: number
  last_seen_at: string | null
  updated_at: string
}

export interface DhcpReservation {
  id: string
  scope: string
  scope_display: string
  /** The scope's backing Prefix id - links the Scope cell into IPAM. */
  scope_prefix: string | null
  /** Windows server connection id - null for reservations in local scopes. */
  connection: string | null
  connection_name: string | null
  ip: string
  mac: string
  name: string
  description: string
  ip_address: string | null
  managed: boolean
  drift: "" | "modified" | "missing"
  drift_detail: Record<string, { danbyte: unknown; server: unknown }>
  last_seen_at: string | null
  updated_at: string
}

export interface DhcpLease {
  id: string
  scope: string
  scope_display: string
  ip: string
  mac: string
  hostname: string
  address_state: string
  expires_at: string | null
  ip_address: string | null
  last_seen_at: string | null
}

export interface DnsZone {
  id: string
  /** The Windows server it is on. Null for Azure's and Danbyte's own. */
  connection: string | null
  connection_name: string
  /** The Azure source it is read from. Danbyte never writes to it. */
  source: string | null
  source_name: string
  /** Of an Azure zone: still read, gone from Azure, or no longer read. */
  state: "" | "read" | "gone" | "off"
  /** Of an Azure zone: two groups can each have a zone of the same name. */
  resource_group: string
  /** The virtual networks a private zone is linked to. Only for one zone. */
  networks: {
    name: string
    /** VMs in it get a record by themselves. */
    registration: boolean
    known: boolean
    vrfs: string[]
  }[]
  missing_since: string | null
  name: string
  zone_type: string
  is_reverse: boolean
  sync: boolean
  auto_create: boolean
  /** Authored in Danbyte (not mirrored from a server); never pruned by sync. */
  managed: boolean
  record_count: number
  drift_count: number
  last_seen_at: string | null
  updated_at: string
}

export interface DnsDrift {
  id: string
  zone: string
  zone_name: string
  kind: "mismatch" | "missing_record"
  kind_display: string
  record_type: string
  ip: string
  ip_address: string | null
  danbyte_name: string
  server_name: string
  last_seen_at: string | null
}

export interface DnsLiveRecord {
  HostName: string
  rtype: string
  ttl: string
  data: string
}

export interface VirtualizationSource {
  id: string
  name: string
  kind: "proxmox" | "vcenter" | "vcloud" | "datalix" | "azure"
  kind_display: string
  host: string
  port: number
  verify_ssl: boolean
  credentials_set: boolean
  sync_mode: "auto" | "review" | "manual"
  poll_interval_minutes: number
  sync_disks: boolean
  sync_networks: boolean
  match_existing_vlans: boolean
  /** Create each hypervisor node/host as a Device. Off by default. */
  sync_hosts: boolean
  /** Enrich those Devices with model, vendor and serial over vSphere SOAP.
   * vCenter only, and off by default - it mints catalog rows. */
  sync_host_hardware: boolean
  /** Copy the hypervisor's MTU onto a VM interface, and diff it. */
  sync_vm_interface_mtu: boolean
  /** Powered-off guests are left alone - but still count as present. */
  skip_offline_vms: boolean
  /** Cloud Director only. The API version to ask for; blank negotiates. */
  api_version: string
  /** What the last pass actually spoke. Blank until it has run. */
  api_version_used: string
  /** The newest API this release was tested against. Blank off Cloud
   * Director. Served so the page need not repeat the number. */
  api_version_tested: string
  /** Record a guest's external address as a NAT rule. Off by default. */
  sync_nat: boolean
  /** Mirror the hypervisor's own VM grouping (a vApp) as a VM group. */
  sync_vm_groups: boolean
  /** Import vApp templates as if they were VMs. Off by default. */
  sync_templates: boolean
  /** Proxmox: a VNet with exactly two NICs on this source's VMs becomes a
   * cable between their devices' interfaces. Off by default. */
  cables_from_vnets: boolean
  /** Proxmox: the zone the network plan proposes new VNets in. */
  vnet_zone: string
  /** Proxmox: names a VNet for a cable with none, e.g. `c{n:04}`. Plan only. */
  vnet_name_pattern: string
  /** Proxmox: tags the plan allocates to new VNets, e.g. `1000-1999`. */
  vnet_tag_range: string
  /** Remove a VM that has vanished from the hypervisor. */
  auto_prune: boolean
  /** Days it must stay missing first. 0 = on the next sync. */
  auto_prune_after_days: number
  /** Map the guest OS onto a Platform, creating rows on demand. Off by
   * default - it writes into a catalog you curate. */
  sync_platforms: boolean
  /** CIDRs guest-reported IPs must fall inside to be recorded; [] = all.
   * Container guests (Docker) otherwise flood the sync with bridge IPs. */
  sync_allowed_networks: string[]
  /** Where addresses this connection discovers may land. Empty vrf_id =
   * the Global VRF, a real routing context rather than "unset". */
  vrf_id: string | null
  vrf_name: string
  vrf_mode: "pinned" | "search"
  /** What the last run saw but couldn't record - an address with no
   * prefix, a host with no matching site. Not errors. */
  last_sync_skipped: string[]
  /** Where servers go when no placement rule matches. */
  site_id: string | null
  site_name: string | null
  /** A sync that waits or runs, and how far it is. */
  syncing: {
    state: "waiting" | "running"
    done: number | null
    of: number | null
  } | null
  /** Failed several times in a row: when it is tried again by itself. */
  resting: { times: number; until: string } | null
  /** Places nobody said the site of. */
  unplaced: { scope: string; name: string; count: number }[]
  last_sync_counts: Partial<
    Record<
      | "vms"
      | "hosts"
      | "vms_created"
      | "devices_created"
      | "networks"
      | "public_ips"
      | "scale_sets"
      | "scale_set_vms"
      | "address_blocks"
      | "changes",
      number
    >
  >
  /** Azure: the app registration. Its two ids are no secret. */
  directory_id: string
  client_id: string
  /** Azure: every virtual network gets a VRF of its own. */
  vrf_per_network: boolean
  /** Azure: list the DNS zones too. */
  sync_dns: boolean
  /** Datalix: services brought in, and servers nobody decided on yet.
   * Azure: subscriptions. */
  services_chosen: number
  services_new: number
  enabled: boolean
  pending_count: number
  last_sync_at: string | null
  last_sync_status: string
  last_sync_error: string
  /** Everything the last run logged - copyable for bug reports. */
  last_sync_log: string
  created_at: string
  updated_at: string
}

/** A service of a Datalix account. Only chosen ones are ever read. */
export interface DatalixService {
  id: string
  name: string
  product: string
  /** Blank for a service that is no server. */
  kind: "kvm" | "dedicated" | ""
  /** Unix seconds; 0 when Datalix gives none. */
  expires: number
  gone: boolean
  /** Null until somebody decides. */
  chosen: boolean | null
  /** `other` is no server; `place` waits for somebody to say its site. */
  state: "other" | "off" | "unread" | "place" | "review" | "ignored" | "here"
  power_state: string
  record: {
    type: "vm" | "device"
    id: string
    name: string
    status: StatusMini | null
  } | null
}

/** A subscription an Azure application sees. Only chosen ones are read. */
export interface AzureSubscription {
  id: string
  name: string
  /** As Azure writes it: Enabled, Disabled, Warned. "" without access. */
  state: string
  gone: boolean
  /** Null until somebody decides. */
  chosen: boolean | null
  /** How much of it is in Danbyte. */
  networks: number
  machines: number
}

/** "Where is Frankfurt am Main?", with the sites it may be. */
export interface VirtPlaceQuestion {
  scope: string
  name: string
  /** What people call it: Azure's region "denmarkeast" is Denmark East. */
  label: string
  count: number
  /** Azure: how many of them are networks. The others are VMs. */
  networks?: number
  similar: { id: string; name: string }[]
}

export interface VirtPlacementRule {
  id: string
  source: string
  scope: "datacenter" | "cluster" | "folder" | "host"
  scope_display: string
  /** Glob, or a regular expression when prefixed with `regex:`. */
  pattern: string
  site: { id: string; name: string }
  location: { id: string; name: string } | null
  weight: number
  created_at: string
  updated_at: string
}

export interface VirtChange {
  id: string
  source: string
  source_name: string
  kind:
    | "new_guest"
    | "spec_change"
    | "removed_guest"
    | "iface_extra"
    | "iface_change"
    | "new_device"
    | "match_device"
    | "new_prefix"
    | "match_prefix"
    | "gone"
  kind_display: string
  /** Null on a hypervisor that keys guests by string. */
  vmid: number | null
  /** Whichever identity this guest's hypervisor uses, as text. */
  guest_key: string
  node: string
  /** Azure: the virtual network it is about. */
  network: string | null
  /** Some of that network is in Danbyte already. */
  network_known: boolean
  vm: string | null
  device: string | null
  /** The VM's or the device's name. */
  vm_name: string
  detail: Record<string, unknown>
  /** match_device: the devices it may be, those you may see. */
  candidates: { id: string; name: string }[]
  ignored: boolean
  last_seen_at: string | null
}

export interface DnsRecord {
  id: string
  zone: string
  zone_name: string
  connection: string | null
  connection_name: string
  source: string | null
  source_name: string
  /** Azure: why the address isn't matched. "" when no prefix holds it. */
  unlinked: "" | "several" | "waiting" | "no_vrf"
  name: string
  record_type: DnsRecordType
  data: string
  ip: string | null
  ip_address: string | null
  /** The IPAM row, expanded. Null when the address isn't in IPAM. */
  ip_detail: DnsRecordIP | null
  ttl: string
  /** Authored in Danbyte (editable) vs mirrored from a DNS server (read-only). */
  managed: boolean
  last_seen_at: string | null
}

/** Just enough of an IPAM row for a DNS addresses table. Everything here is
 * covered by the viewset's select_related, so it costs no extra query. */
export interface DnsRecordIP {
  id: string
  ip_address: string
  status: { id: string; name: string; color: string; text_color: string } | null
  prefix: string | null
  prefix_cidr: string | null
  assigned_to: { kind: "device" | "vm"; id: string; name: string } | null
}

export type DnsRecordType =
  "A" | "AAAA" | "CNAME" | "MX" | "TXT" | "NS" | "SRV" | "PTR" | "CAA"

export interface DnsRecordWritePayload {
  zone: string
  name: string
  record_type: DnsRecordType
  data: string
  ttl?: string
}

// ─── Backups (/api/backups/, deployment admins) ───────────────────────────────

export type BackupComponent = "db" | "media" | "config"
export type BackupRunStatus = "queued" | "running" | "success" | "failed"

export interface StorageKindField {
  name: string
  label: string
  type: "text" | "password" | "checkbox" | "number" | "textarea"
  placeholder?: string
  secret?: boolean
  default?: boolean
  /** Shown in the (i) popover beside the label. */
  info?: string
  mono?: boolean
}

/** POST /api/backups/targets/{id}/test/ - an SFTP target with no trusted
 * host key answers with the key to confirm instead of testing. */
export interface BackupTargetTestResult {
  ok: boolean
  detail: string
  confirm_host_key?: boolean
  host_key?: { fingerprint: string; algorithm: string }
}

export interface StorageKind {
  kind: string
  label: string
  fields: StorageKindField[]
}

export interface BackupsStatus {
  deployment_name: string
  backup_dir: string
  storage_kinds: StorageKind[]
  maintenance: { reason: string; run_id: string; since: string } | null
  restore_in_progress: boolean
  backup_in_progress: boolean
}

export interface BackupTarget {
  id: string
  name: string
  kind: string
  config: Record<string, unknown>
  has_credentials: boolean
  location: string
  is_default: boolean
  enabled: boolean
  last_error: string
  backups_count: number
  created_at: string
  updated_at: string
}

export interface BackupCadence {
  frequency: "hourly" | "daily" | "weekly" | "monthly"
  at: string
  weekday: number
  day: number
}

export interface BackupRetention {
  max_count: number | null
  max_age_days: number | null
}

export interface BackupSchedule {
  id: string
  name: string
  components: BackupComponent[]
  target: string
  target_name: string
  cadence: BackupCadence
  cadence_label: string
  retention: BackupRetention
  notify_channels: string[]
  enabled: boolean
  last_run_at: string | null
  next_run_at: string | null
  last_backup: string | null
  last_backup_status: BackupRunStatus | null
  created_at: string
  updated_at: string
}

export interface BackupStep {
  name: string
  status: "running" | "success" | "failed"
  started_at: string
  finished_at: string | null
  detail: string
}

export interface Backup {
  id: string
  kind: "manual" | "scheduled" | "pre_upgrade" | "pre_restore" | "uploaded"
  schedule: string | null
  schedule_name: string | null
  target: string
  target_name: string
  target_kind: string
  components: BackupComponent[]
  status: BackupRunStatus
  steps: BackupStep[]
  filename: string
  location: string
  size: number | null
  checksum: string
  summary: {
    version: string | null
    created_at: string | null
    deployment_name: string | null
    hostname: string | null
    media_files: number | null
    counts: Record<string, number>
  }
  error: string
  protected: boolean
  created_by_name: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
}

export interface RestorePreviewCheck {
  name: string
  ok: boolean
  detail: string
}

export interface RestorePreview {
  backup: string
  manifest: Record<string, unknown>
  components: BackupComponent[]
  checks: RestorePreviewCheck[]
  can_restore: boolean
  counts: Record<string, number>
  media_files: number | null
}

export interface RestoreRun {
  id: string
  backup: string
  backup_filename: string
  components: BackupComponent[]
  status: BackupRunStatus
  steps: BackupStep[]
  safety_backup: string | null
  error: string
  created_by_name: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
}

// ─── Scripts (/api/scripts/) ─────────────────────────────────────────────────

export type ScriptLanguage = "python"
export type ScriptVisibility = "owner" | "users" | "groups" | "global"
export type ScriptRunStatus =
  "queued" | "running" | "success" | "failed" | "timeout" | "canceled"
export type ScriptParamType =
  "string" | "text" | "integer" | "decimal" | "boolean" | "choice" | "object"

export interface ScriptParam {
  name: string
  label: string
  type: ScriptParamType
  required: boolean
  default: unknown
  choices: string[]
  help: string
  object_type: string
}

export interface Script {
  id: string
  name: string
  slug: string
  description: string
  language: ScriptLanguage
  source: string
  params_schema: ScriptParam[]
  token_scope: WriteMode
  timeout_seconds: number
  trusted: boolean
  run_as: "caller" | "owner"
  owner: string | null
  owner_name: string | null
  visibility: ScriptVisibility
  shared_users: string[]
  shared_groups: string[]
  schedule_enabled: boolean
  cadence: BackupCadence
  cadence_label: string
  next_run_at: string | null
  retention: BackupRetention
  schedule_params: Record<string, unknown>
  /** When the schedule last fired. */
  last_run_at: string | null
  /** The newest run of any kind. */
  last_run_time: string | null
  last_run_status: ScriptRunStatus | null
  run_count: number
  enabled: boolean
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

export interface ScriptOutput {
  id: string
  name: string
  content_type: string
  size: number
  created_at: string
}

export interface ScriptRun {
  id: string
  script: string
  script_name: string
  status: ScriptRunStatus
  params: Record<string, unknown>
  exit_code: number | null
  error: string
  scheduled: boolean
  trusted: boolean
  started_by_name: string | null
  run_as_name: string | null
  rq_job_id: string
  started_at: string | null
  finished_at: string | null
  duration_seconds: number | null
  truncated: boolean
  outputs: ScriptOutput[]
  created_at: string
}

export interface ScriptRunDetail extends ScriptRun {
  log: string
  source: string
  /** What it proposed, when it only proposes. */
  change_set: { id: string; name: string } | null
}

// ─── Agent access (MCP) (/api/agent/) ────────────────────────────────────────

export interface AgentSettings {
  allowed_types: string[]
  max_rows: number
  log_retention_days: number
  enabled: boolean
  mode: WriteMode
  writes_enabled: boolean
  known_types: string[]
}

export interface AgentCall {
  id: string
  tool: string
  object_type: string
  arguments: Record<string, unknown>
  rows: number
  wrote: boolean
  ms: number
  error: string
  client: string
  token_name: string
  user_name: string | null
  created_at: string
}

export interface AgentClientSnippet {
  id: string
  label: string
  kind: "shell" | "json"
  path?: string
  snippet: string
}

export interface AgentConnect {
  url: string
  enabled: boolean
  writes_enabled: boolean
  clients: AgentClientSnippet[]
}

// ─── In-app chat (/api/assistant/, /ws/chat/) ────────────────────────────────

export interface ChatStatus {
  enabled: boolean
  configured: boolean
  model: string
  writes_enabled: boolean
  /** The forms it can fill in for this person. */
  forms?: string[]
  conversations: number
}

export interface ChatConversation {
  id: string
  title: string
  model: string
  message_count: number
  last_message_at: string | null
  created_at: string
}

export interface ChatMessageRow {
  id: string
  role: "user" | "assistant" | "tool" | "error"
  text: string
  tool: Record<string, unknown>
  tokens_in: number
  tokens_out: number
  created_at: string
}

export interface ChatConversationDetail extends ChatConversation {
  messages: ChatMessageRow[]
}

export interface ChatProviderOption {
  kind: string
  label: string
  default_model: string
  default_base_url: string
  needs_key: boolean
  hint: string
}

export interface ChatConnection {
  ai_provider: string
  ai_model: string
  ai_base_url: string
  ai_verify_tls: boolean
  ai_api_key_set: boolean
  /** Only for Azure OpenAI, whose `ai_model` is the name of a deployment. */
  ai_auth: "entra" | "key"
  ai_directory_id: string
  ai_client_id: string
  ai_authority: string
  ai_client_secret_set: boolean
  providers: ChatProviderOption[]
}

// ─── Service level agreements ───────────────────────────────────────────────

export type SlaPeriod =
  "month" | "quarter" | "year" | "rolling_7" | "rolling_30" | "rolling_90"

export type SlaState = "ok" | "at_risk" | "breached" | "no_data" | "not_started"

/** An agreement's headline for a period. Percentages are 0-100. */
export interface SlaFigures {
  availability: number | null
  coverage: number | null
  state: SlaState
  target: number
  warning: number | null
  units: number
  members: number
  down_s: number
  budget_s: number
  budget_left_s: number
  budget_spent_pct: number
  elapsed_pct: number
  burn_rate: number | null
  incidents: number
  since: string
  until: string
  period_end: string
  /** The open period's end, if the rest goes like the trailing week. */
  forecast?: SlaForecast | null
  /** The service credit this figure earns; null without tiers, or for a
   * caller without `view_credits`. */
  credit?: SlaCredit | null
  /** Each latency objective's figure; null for a limited view. */
  objectives?: SlaObjectiveFigure[] | null
  /** The state from availability alone, when objectives may change `state`. */
  availability_state?: SlaState
}

export interface SlaObjective {
  kind: string
  threshold_ms: number
  target_pct: number
}

export interface SlaObjectiveFigure extends SlaObjective {
  /** Probes with a latency histogram, and how many answered within. */
  probes: number
  within: number
  pct: number | null
  budget_probes: number
  slow: number
  budget_spent_pct: number
  state: SlaState
}

export interface SlaCredit {
  pct: number
  amount: number | null
  currency: string
}

export interface SlaCreditTier {
  below: number
  credit_pct: number
}

export interface SlaForecast {
  availability: number
  /** The trailing seven days' figure the rest is assumed to repeat. */
  trailing: number
  state: SlaState
}

export interface SlaBurnRule {
  name: string
  long_min: number
  short_min: number
  burn: number
  on: boolean
}

export interface SlaBurnState {
  /** Burn over each window; null when nothing in it was measured. 1e9 = a
   * 100 % target with any down time. */
  long: number | null
  short: number | null
  long_min: number
  short_min: number
  threshold: number
  firing: boolean
  since: string | null
  at: string
}

export interface SlaTemplateChange {
  field: string
  /** The agreement's value, and the template's. */
  here: string
  template: string
}

export interface SlaAgreement {
  id: string
  name: string
  description: string
  /** Who it is for; `for_label` says it in one line. */
  provided_for: "tenant" | "sites" | "contact" | "name"
  sites: string[]
  sites_detail: { id: string; name: string }[]
  for_label: string
  customer: string | null
  customer_detail: { id: string; name: string; hidden?: boolean } | null
  customer_name: string
  target_pct: string
  warning_pct: string | null
  period: SlaPeriod
  timezone: string
  /** {"mon": [["08:00", "17:00"]], ...}; empty = around the clock. */
  service_hours: Record<string, [string, string][]>
  holiday_calendar: string | null
  holiday_calendar_detail: { id: string; name: string } | null
  count_degraded_as: "up" | "down"
  count_stale_as: "unmeasured" | "down"
  /** From before 0.22: stale counts as down from here on. Null: nothing waits. */
  stale_down_from: string | null
  /** The same with both figures, null for a reader who sees a part. `done`: a
   * rolling agreement that changed already. */
  stale_change: {
    from: string
    now: number | null
    then: number | null
    done: boolean
  } | null
  count_unknown_as: "unmeasured" | "down"
  exclude_maintenance: boolean
  min_outage_seconds: number
  aggregation: "mean" | "worst" | "all"
  latency_objectives: Record<string, number>
  objectives: SlaObjective[]
  /** The state is the worst of availability and the objectives. */
  objectives_in_state: boolean
  /** Channels that get this agreement's alerts. */
  notify_channels: string[]
  /** At risk once budget burns this many times faster than time passes. */
  alert_burn_rate: number | null
  /** Multi-window burn-rate alerts: fire while both windows burn >= burn. */
  burn_alerts: SlaBurnRule[]
  /** Money: absent for a caller without `view_credits`. */
  credit_tiers?: SlaCreditTier[]
  /** One period's fee, for the credit as an amount. */
  period_fee?: string | null
  currency?: string
  /** Alert when less than this share of the time was measured. */
  alert_coverage_pct: string | null
  /** Emailed each period's report when it freezes. */
  report_recipients: string[]
  report_format: "pdf" | "csv" | "both"
  /** The template it was made from. */
  template: string | null
  template_detail: {
    id: string
    name: string
    differs: string[]
    /** Both values of each field that differs, as they read. */
    changes: SlaTemplateChange[]
  } | null
  status: "draft" | "active" | "archived"
  effective_from: string | null
  revision: number
  group_count: number
  member_count: number
  current: {
    period_key: string
    computed_at: string
    figures: SlaFigures
    limited: { hidden_members: number } | null
    /** Each burn rule as last evaluated; null for a limited viewer. */
    burn: Record<string, SlaBurnState> | null
    /** Of the last twelve finished periods, how many met the target. */
    history: { met: number; of: number } | null
  } | null
  created_at: string
  updated_at: string
}

export interface SlaCheckItem {
  id?: string
  template: string
  template_name?: string
  template_kind?: string
  counts: boolean
  weight: number
  required: boolean
}

export interface SlaCheckGroup {
  id: string
  agreement: string
  name: string
  position: number
  target: "primary" | "all"
  combine: "all" | "weighted"
  weight: number
  use_selector: boolean
  match_sites: string[]
  match_roles: string[]
  match_device_types: string[]
  match_platforms: string[]
  match_tags: string[]
  match_name: string
  items: SlaCheckItem[]
  member_count: number
}

export type SlaObjectType =
  | "api.device"
  | "api.virtualmachine"
  | "api.ipaddress"
  | "api.prefix"
  | "api.circuit"
  | "api.virtualchassis"

/** A switch stack counted once: the devices folded into its row, and every
 * member row behind it. Absent on a row that stands for one object. */
export interface SlaStackFold {
  via?: { id: string; name: string }[]
  member_ids?: string[]
}

export interface SlaMember {
  id: string
  agreement: string
  group: string
  object_type: SlaObjectType
  object_id: string
  object: { id: string; name: string } | null
  object_site: string | null
  redundancy_group: string
  /** A circuit's checks read from this address instead of its cabled ends. */
  monitor_ip: string | null
  monitor_ip_detail: { id: string; address: string } | null
  excluded: boolean
  joined_at: string
  left_at: string | null
}

export interface SlaExclusion {
  id: string
  agreement: string
  member: string | null
  starts_at: string
  ends_at: string
  reason: string
  created_by_name: string | null
  created_at: string
}

/** One day of a holiday calendar. A yearly day repeats on its month and day
 * in every year; `date` is where it was entered. */
export interface HolidayDay {
  date: string
  name: string
  yearly: boolean
}

export interface HolidayCalendar {
  id: string
  name: string
  description: string
  dates: HolidayDay[]
  agreement_count: number
}

/** A member's figure in a period, with its checks. */
export interface SlaMemberFigure extends SlaStackFold {
  member: true
  member_id: string | null
  key: string
  object_type: SlaObjectType
  object_id: string
  name: string
  group_id: string
  group: string
  redundancy_group: string
  /** Joined by the group's selector rather than added. */
  selected: boolean
  availability: number | null
  coverage: number | null
  up_s: number
  down_s: number
  service_s: number
  incidents: number
  worst_item: string | null
  items: {
    template_id: string
    /** The CheckState behind it, for a link to the check's page. */
    state_id: string | null
    name: string
    kind: string
    ip_id: string
    /** The address checked - a prefix member has several. */
    address?: string
    counts: boolean
    availability: number | null
    coverage: number | null
    down_s: number
    incidents: number
  }[]
}

export interface SlaIncident {
  unit: string
  label: string
  start: string
  end: string
  seconds: number
  members: string[]
  /** Cause, ticket, note and dispute; null until someone adds them. */
  follow_up?: SlaIncidentFollowUp | null
}

/** An entry of the tenant's incident cause catalog. */
export interface SlaIncidentCause {
  id: string
  name: string
  description: string
  color: string
  incident_count: number
  created_at: string
  updated_at: string
}

export interface SlaIncidentFollowUp {
  id: string
  cause: string | null
  cause_detail: { id: string; name: string; color: string } | null
  ticket_url: string
  note: string
  /** Shown on the incident; the figure still counts it. */
  disputed: boolean
  updated_at: string | null
  updated_by: string | null
}

/** Down time per cause; `cause` null is the incidents with none. */
export interface SlaCauseRow {
  cause: string | null
  name: string
  color: string
  down_s: number
  incidents: number
  disputed_s: number
}

export interface SlaReportSchedule {
  id: string
  /** Null: the overview report of every agreement. */
  agreement: string | null
  agreement_name: string | null
  frequency: "weekly" | "monthly"
  /** 0 = Monday. */
  weekday: number
  day_of_month: number
  hour: number
  period: "current" | "previous"
  recipients: string[]
  report_format: "pdf" | "csv" | "both"
  enabled: boolean
  report_sent_at: string | null
  last_error: string
  last_attempt_at: string | null
  failures: number
  next_at: string | null
  created_at: string
  updated_at: string
}

/** A tier such as Gold: the rules an agreement is made from and synced with. */
export interface SlaTemplate {
  id: string
  name: string
  description: string
  target_pct: string
  warning_pct: string | null
  period: SlaPeriod
  timezone: string
  service_hours: Record<string, [string, string][]>
  holiday_calendar: string | null
  holiday_calendar_detail: { id: string; name: string } | null
  count_degraded_as: "up" | "down"
  count_stale_as: "unmeasured" | "down"
  count_unknown_as: "unmeasured" | "down"
  exclude_maintenance: boolean
  min_outage_seconds: number
  aggregation: "mean" | "worst" | "all"
  objectives: SlaObjective[]
  objectives_in_state: boolean
  credit_tiers?: SlaCreditTier[]
  period_fee?: string | null
  currency?: string
  agreement_count: number
  created_at: string
  updated_at: string
}

export interface SlaTemplateAgreement {
  id: string
  name: string
  status: "draft" | "active" | "archived"
  revision: number
  /** Fields where the agreement no longer matches the template. */
  differs: string[]
  changes: SlaTemplateChange[]
}

export interface SlaFiguresResponse {
  period_key: string | null
  computed: boolean
  state?: "open" | "closed" | "frozen" | "rolling"
  period_start?: string
  period_end?: string
  revision?: number
  computed_at?: string
  closed_at?: string | null
  frozen_at?: string | null
  figures?: SlaFigures
  limited?: { hidden_members: number } | null
  members?: SlaMemberFigure[]
  incidents?: SlaIncident[]
  by_cause?: SlaCauseRow[]
  days?: { date: string; availability: number | null; down_s: number }[]
}

export interface SlaPeriodSummary {
  period_key: string
  state: "open" | "closed" | "frozen" | "rolling"
  revision: number
  period_start: string
  period_end: string
  figures: SlaFigures
  limited: { hidden_members: number } | null
}

export type AvailabilityFrame =
  "24h" | "7d" | "30d" | "90d" | "mtd" | "qtd" | "ytd"

/** One object's figure in one agreement's current period. */
export interface SlaStatusAgreement {
  agreement: { id: string; name: string }
  period_key: string
  target: number
  availability: number | null
  coverage: number | null
  state: SlaState
  down_s: number
  worst_item: string | null
  budget_left_s: number
  /** A device in a stack: the stack whose figure this is. */
  via_stack?: { id: string; name: string }
}

export interface SlaStatusEntry {
  sla: SlaStatusAgreement[]
  /** The strictest of `sla`: furthest below its target. */
  lowest: SlaStatusAgreement | null
  /** Plain availability over the frame, SLA or not. */
  availability: { availability: number | null; coverage: number | null } | null
  /** A stack (kind vc): the member and address that stand for it. */
  measured?: {
    device: { id: string; name: string }
    ip: { id: string; address: string } | null
  } | null
}

export interface SlaStatusResponse {
  frame: AvailabilityFrame
  results: Record<string, SlaStatusEntry>
}

// ─── Named dashboards ───────────────────────────────────────────────────────

export type DashboardScopeKey =
  "site" | "region" | "role" | "device_type" | "tag" | "sla"

export interface NamedDashboard {
  id: string
  name: string
  description: string
  owner_name: string
  /** The caller owns it - only then can they change it. */
  mine: boolean
  /** Shipped with Danbyte: `id` is its name, and it can only be read and
   * duplicated. */
  built_in?: boolean
  visibility: "private" | "tenant" | "groups"
  groups: number[]
  layout:
    | { v: 2; items: import("@/lib/dashboard-layout").DashItem[] }
    | Record<string, never>
  scope: Partial<Record<DashboardScopeKey, string[]>>
  frame: "24h" | "7d" | "30d" | "90d"
  refresh_seconds: number
  /** Null on a built-in one. */
  created_at: string | null
  updated_at: string | null
}

/** The dashboards list: the named ones, and beside them the built-in ones
 * the reader is offered. */
export interface DashboardList extends Paginated<NamedDashboard> {
  built_in?: NamedDashboard[]
}

/** The dashboard "/" opens, and who chose it; null is the own layout or the
 * default. */
export interface HomeDashboard {
  id: string | null
  source?: "own" | "group" | null
}

/** Where a group's members can start in the active tenant. */
export interface GroupStartDashboards {
  value: string | null
  options: { id: string; name: string; built_in: boolean }[]
}

/** A slice of an agreement over a window - the analysis view. */
export interface SlaBreakdownRow {
  key: string | null
  name: string
  availability: number | null
  down_s: number
  incidents: number
}

export interface SlaAnalysisMember extends SlaBreakdownRow, SlaStackFold {
  key: string
  member_id: string | null
  object_type: SlaObjectType
  object_id: string
  group: string
  group_id: string
  site_id: string | null
  coverage: number | null
  worst_item: string | null
  items: SlaMemberFigure["items"]
}

export interface SlaAnalysis {
  period_key: string | null
  bucket: "day" | "hour"
  since: string
  until: string
  period_end: string
  limited: boolean
  figures: SlaFigures
  /** Set while the window is still running; `buckets` are the days to come. */
  forecast: (SlaForecast & { buckets?: string[] }) | null
  previous: {
    since: string
    until: string
    availability: number | null
    coverage: number | null
    down_s: number | null
    incidents: number | null
    budget_spent_pct: number | null
    state: SlaState | null
  }
  series: {
    t: string
    end: string
    availability: number | null
    down_s: number
    measured_s: number
    incidents: number
  }[]
  burn: { t: string; spent_s: number; pace_s: number; budget_s: number }[]
  by_member: SlaAnalysisMember[]
  by_group: SlaBreakdownRow[]
  by_site: SlaBreakdownRow[]
  by_kind: SlaBreakdownRow[]
  strips: {
    key: string
    name: string
    availability: number | null
    segments: [string, string, "up" | "down" | "unmeasured"][]
  }[]
  heatmap: { dow: number; hour: number; down_s: number }[]
  durations: { label: string; count: number }[]
  incidents: SlaIncident[]
  by_cause: SlaCauseRow[]
  latency: {
    kind: string
    /** The p95 alert line, in ms. */
    objective: number | null
    /** Latency objectives on this kind; `points[].within` is keyed by threshold. */
    objectives: { threshold_ms: number; target_pct: number }[]
    points: {
      t: string
      p95: number | null
      p50: number | null
      within: Record<string, number | null>
    }[]
  }[]
  /** Each latency objective over this window and slice. */
  objectives: SlaObjectiveFigure[]
  options: {
    groups: { id: string; name: string; count: number }[]
    sites: { id: string; name: string; count: number }[]
    members: { id: string; object_type: SlaObjectType; name: string }[]
    kinds: string[]
    redundancy: { name: string; count: number }[]
  }
}

// ─── ServiceNow ─────────────────────────────────────────────────────────────

export interface ServiceNowTableCheck {
  table: string
  label: string
  status: "readable" | "not_allowed" | "not_found"
  /** Rows ServiceNow counts. Null when it did not say. */
  rows: number | null
  /** Some of the counted rows were held back from the account. */
  partial: boolean
  detail: string
}

export interface ServiceNowConnection {
  id: string
  name: string
  /** Bare host name, e.g. dev12345.service-now.com. */
  instance: string
  auth_kind: "oauth" | "basic"
  auth_kind_display: string
  credentials_set: boolean
  /** Open review rows this reader may see (list and detail); null when
   * the reader may not see the review. */
  open_review?: number | null
  verify_ssl: boolean
  sync_mode: "review" | "auto" | "manual"
  enabled: boolean
  vrf_mode: "pinned" | "search"
  vrf_id?: string | null
  vrf_name: string
  poll_interval_minutes: number
  grace_days: number
  /** When the import setup was finished; null before that. */
  setup_at: string | null
  import_tables: ServiceNowImportTable[]
  /** Asset model categories read from alm_hardware; empty: none. */
  import_assets: ServiceNowAssetCategory[]
  last_sync_at: string | null
  last_sync_status: "" | "ok" | "failed"
  last_sync_error: string
  last_sync_skipped: string[]
  last_sync_counts: ServiceNowSyncCounts
  last_full_at: string | null
  /** Set while a run is queued or under way. */
  queued_at: string | null
  /** The newest run's record. */
  last_run: Pick<
    ServiceNowRun,
    "id" | "started_at" | "finished_at" | "state" | "counts"
  > | null
  last_test_at: string | null
  last_test_status: "" | "ok" | "partial" | "failed"
  last_test_error: string
  last_test_tables: ServiceNowTableCheck[]
  created_at: string
  updated_at: string
}

/** POST /api/servicenow-connections/<id>/test/ - 200 also when it failed. */
export interface ServiceNowTestResult {
  ok: boolean
  status: "ok" | "partial" | "failed"
  error: string
  tables: ServiceNowTableCheck[]
}

export interface ServiceNowColumn {
  name: string
  label: string
  /** ServiceNow's own type name; blank when the definition is unreadable. */
  type: string
  /** The table a reference column points at. */
  reference: string
  /** The table that defines it: the one asked for, or a parent. */
  table: string
  choices: { value: string; label: string }[]
  samples: string[]
}

/** GET /api/servicenow-connections/<id>/columns/?table= */
export interface ServiceNowColumns {
  table: string
  parents: string[]
  definitions_read: boolean
  columns: ServiceNowColumn[]
}

export interface ServiceNowImportTable {
  table: string
  label: string
  /** Role id new devices of this table get. */
  role: string | null
}

/** A hardware asset model category. */
export interface ServiceNowAssetCategory {
  sys_id: string
  name: string
  /** The CI class its assets are. */
  ci_class: string
}

/** GET /api/servicenow-connections/<id>/asset-categories/?table=… */
export interface ServiceNowAssetCategories {
  /** False: the categories table is closed; these come from the assets. */
  readable: boolean
  assets_readable: boolean
  categories: (ServiceNowAssetCategory & { suggested: boolean })[]
}

/** What an asset row does: plan, stock, link, receive, install, fill or
 * unstock (the stock item goes; its device stands for it). */
export type ServiceNowAssetAction =
  "plan" | "stock" | "link" | "receive" | "install" | "fill" | "unstock"

export interface ServiceNowAssetPlan {
  action: ServiceNowAssetAction
  label: string
  /** What will happen and why, in one or two sentences. */
  summary: string
  status?: {
    id: string
    name: string
    color: string
    text_color: string
  } | null
  from?: { id: string; name: string } | null
  fills?: Record<string, string>
  item?: { id: string; name: string } | null
  location?: { id: string; name: string } | null
}

export interface ServiceNowSyncCounts {
  full?: boolean
  complete?: boolean
  read?: number
  hidden?: number
  skipped?: number
  missing?: number
  applied?: number
  skipped_by?: Record<string, number>
}

export type ServiceNowRule = "danbyte" | "servicenow" | "merge"

/** GET and PUT /api/servicenow-connections/<id>/setup/ */
export interface ServiceNowImportSetup {
  setup_at: string | null
  offered_tables: { table: string; label: string }[]
  tables: ServiceNowImportTable[]
  assets: ServiceNowAssetCategory[]
  locations: {
    sys_id: string
    name: string
    create: boolean
    site: { id: string; name: string } | null
  }[]
  fields: {
    field: string
    label: string
    column: string
    /** ServiceNow's label of the column, e.g. Model for model_id. */
    column_label: string
    rule: ServiceNowRule
  }[]
  /** ServiceNow columns brought over into device custom fields or tags. */
  columns: {
    column: string
    label: string
    rule: ServiceNowRule
    /** Null for a tag column. */
    custom_field: ServiceNowCustomField | null
    /** Into a tag per record, named `prefix` + the value. */
    tag: boolean
    prefix: string
    /** Values a run met that are no choice of the field yet. */
    new_choices: string[]
  }[]
}

export interface ServiceNowCustomField {
  id: string
  key: string
  label: string
  type: string
  choices: string[]
  /** Applies to devices already. */
  device: boolean
}

/** One column the Fields step offers. */
export interface ServiceNowFieldColumn {
  name: string
  label: string
  /** ServiceNow's type; blank when the definitions are not readable. */
  type: string
  reference: string
  tables: string[]
  samples: string[]
  /** Choice labels: ServiceNow's list, else samples, plus values runs met. */
  choices: string[]
  /** The Danbyte type it most likely is. */
  guess: string
  /** Key for a new field: free in the tenant. */
  key: string
  /** The custom field it most likely goes into. */
  match: string | null
  /** Has values, and is the instance's own or a commonly used column. */
  suggested: boolean
}

/** GET /api/servicenow-connections/<id>/fields/?table=… */
export interface ServiceNowFields {
  definitions_read: boolean
  unreadable: string[]
  columns: ServiceNowFieldColumn[]
  custom_fields: ServiceNowCustomField[]
  types: { value: string; label: string }[]
}

/** A tag a tag column would put on records, in the preview. */
export interface ServiceNowTagPlan {
  name: string
  /** Records that get it. */
  count: number
  /** No such tag yet: made on accept. */
  new: boolean
  color: string
  text_color: string
}

/** What saving the setup does to one custom field, or a tag column. */
export interface ServiceNowFieldPlan {
  column: string
  key: string
  label: string
  type: string
  action: "create" | "extend" | "use" | "tag"
  /** A new field's choices, or the ones an existing field gains. */
  choices: string[]
  adds_device: boolean
  /** Tag columns only. */
  prefix?: string
  tags?: ServiceNowTagPlan[]
}

export interface ServiceNowLocation {
  sys_id: string
  name: string
  path: string
  parent: string
  depth: number
  /** The site it most likely is: same name, else same code. */
  match: { id: string; name: string } | null
  match_by: "" | "name" | "code"
  /** Records of the asked tables in this location itself. */
  records: number
}

/** GET /api/servicenow-connections/<id>/locations/?table=… */
export interface ServiceNowLocations {
  locations: ServiceNowLocation[]
  truncated: boolean
  /** Records were counted (tables were given). */
  counted: boolean
  /** Every record was counted. */
  counts_complete: boolean
  /** Why there are no counts, when tables were given. */
  note?: string
}

export type ServiceNowRunState = "running" | "ok" | "failed" | "stopped"

/** An object a run made. */
export interface ServiceNowMade {
  id: string
  name: string
}

/** GET /api/servicenow-connections/<id>/runs/ - one row per run. */
export interface ServiceNowRun {
  id: string
  started_at: string
  finished_at: string | null
  state: ServiceNowRunState
  full: boolean
  counts: { created: number; updated: number; skipped: number; waiting: number }
  made: Record<"sites" | "custom_fields" | "tags", ServiceNowMade[]>
  /** Per kind, how many more it made that the reader may not see. */
  made_hidden?: Partial<Record<"sites" | "custom_fields" | "tags", number>>
  /** Records it could not match; empty without the right to see the review. */
  unmatched: { sys_id: string; name: string; table: string; reason: string }[]
  unmatched_count: number
  error: string
}

export type ServiceNowChangeKind =
  "site" | "new" | "link" | "update" | "ambiguous" | "missing"

export interface ServiceNowPreviewRow {
  sys_id: string
  name: string
  kind: ServiceNowChangeKind | "skipped"
  table: string
  reason: string
  notes: string[]
  device: { id: string; name: string } | null
  site: string
  device_type: string
  model: string
  fields: string[]
  /** Custom-field values a new device gets. */
  custom: { label: string; value: string }[]
  /** Set on a hardware asset's row. */
  asset: Pick<ServiceNowAssetPlan, "action" | "label" | "summary"> | null
}

export interface ServiceNowUnmatchedModel {
  manufacturer: string
  model: string
  count: number
}

/** POST /api/servicenow-connections/<id>/preview/ */
export interface ServiceNowPreview {
  counts: Record<
    "read" | "new" | "link" | "update" | "ambiguous" | "same" | "skipped",
    number
  >
  sites: number
  /** New records that would wait in review for want of a site. */
  no_site: number
  total: number
  hidden: number
  /** Time ran out: only `counts.read` of `total` records were looked at. */
  stopped: boolean
  truncated: boolean
  unmatched_models: ServiceNowUnmatchedModel[]
  custom_fields: ServiceNowFieldPlan[]
  /** The reader may add tags: tag columns can make the ones missing. */
  may_add_tags: boolean
  /** Values per field label that are no choice yet. */
  new_choices: Record<string, string[]>
  rows: ServiceNowPreviewRow[]
}

/** One side of a difference. A tag (`tag:<column>`) carries its colours,
 * or `new` when it does not exist yet. */
export interface ServiceNowSide {
  value: string
  label: string
  field?: string
  color?: string
  text_color?: string
  new?: boolean
}

export interface ServiceNowEntry {
  field: string
  label: string
  /** `fill` a blank, `set` ServiceNow's value, or `choose`. */
  mode: "fill" | "set" | "choose"
  required?: boolean
  danbyte: ServiceNowSide
  servicenow: ServiceNowSide
}

export interface ServiceNowChange {
  id: string
  connection: string
  kind: ServiceNowChangeKind
  kind_display: string
  name: string
  table: string
  sys_id: string
  url: string
  device: { id: string; name: string } | null
  site: { id: string; name: string } | null
  info: Partial<
    Record<"class" | "manufacturer" | "model" | "location" | "status", string>
  >
  notes: string[]
  reason: string
  role: { id: string; name: string } | null
  matched_by: string
  /** The site that has to be accepted before this device. */
  waits_for: string
  missing_since: string | null
  /** Keys `cf:<key>` are custom fields, `tag:<column>` tags; `field` is
   * their label. */
  values: Record<string, ServiceNowSide | undefined>
  entries: ServiceNowEntry[]
  candidates: { id: string; name: string }[]
  /** Names what was shown; an accept sends it back. */
  version: string
  /** Set on a hardware asset's row. */
  asset: ServiceNowAssetPlan | null
  needs_choice: boolean
  ignored: boolean
  error: string
  created_at: string
  updated_at: string
}

/** GET /api/<catalyst|servicenow>-connections/<id>/accepting/: an accept that runs by
 * itself, as anybody who sees the review list may see it. */
export interface ImportAccepting extends Pick<
  BackgroundRun,
  | "id"
  | "state"
  | "waiting"
  | "done"
  | "counts"
  | "detail"
  | "cancelling"
  | "started_by"
  | "mine"
  | "created_at"
  | "started_at"
  | "finished_at"
> {
  total: number
  may_stop: boolean
}

/** POST /api/<catalyst|servicenow>-changes/accept-selected/ */
export interface ImportBulkResult {
  accepted: number
  needs_choice: number
  failed: { id: string; name: string; detail: string }[]
  /** Not reached in time: send them again. */
  left?: string[]
}

export interface ServiceNowLink {
  id: string
  connection: string
  connection_name: string
  sys_id: string
  table: string
  name: string
  url: string
  device: { id: string; name: string } | null
  matched_by: string
  matched_by_display: string
  last_seen_at: string | null
  missing_since: string | null
  last_sync_at: string | null
  created_at: string
}

/** GET /api/servicenow-connections/setup-script/?user= */
export interface ServiceNowSetupScripts {
  user: string
  setup: string
  undo: string
}

// ─── Cisco Catalyst Center ──────────────────────────────────────────────────

/** One kind of data the connection test tried to read. */
export interface CatalystCheck {
  key: "version" | "devices" | "sites" | "assigned" | "interfaces" | "modules"
  label: string
  status: "readable" | "not_allowed" | "not_found" | "failed"
  rows: number | null
  detail: string
}

export interface CatalystCounts {
  read?: number
  devices?: number
  stacks?: number
  interfaces?: number
  new?: number
  link?: number
  update?: number
  ambiguous?: number
  same?: number
  skipped?: number
  not_chosen?: number
  left_out?: number
  hidden?: number
  missing?: number
  waiting?: number
  calls?: number
  complete?: boolean
  skipped_by?: Record<string, number>
  /** Step → why it could not be read. */
  not_read?: Record<string, string>
  applied?: Record<string, number>
}

export interface CatalystConnection {
  id: string
  name: string
  address: string
  credentials_set: boolean
  verify_ssl: boolean
  sync_mode: "review" | "auto" | "manual"
  enabled: boolean
  open_review: number | null
  /** The controller's release; blank until a test or run read it. */
  version: string
  vrf_mode: "pinned" | "search"
  vrf_id?: string | null
  vrf_name: string
  last_sync_skipped: string[]
  poll_interval_minutes: number
  grace_days: number
  setup_at: string | null
  groups: { key: string; role: string | null }[]
  read_interfaces: boolean
  read_modules: boolean
  last_sync_at: string | null
  last_sync_status: "" | "ok" | "failed"
  last_sync_error: string
  last_sync_counts: CatalystCounts
  last_full_at: string | null
  queued_at: string | null
  retry_at: string | null
  /** A run stopped part way and goes on by itself. */
  unfinished: boolean
  last_test_at: string | null
  last_test_status: "" | "ok" | "partial" | "failed"
  last_test_error: string
  last_test_checks: CatalystCheck[]
  created_at: string
  updated_at: string
}

/** POST /api/catalyst-connections/<id>/test/ - 200 also when it failed. */
export interface CatalystTestResult {
  ok: boolean
  status: "ok" | "partial" | "failed"
  error: string
  version: string
  checks: CatalystCheck[]
}

export type CatalystRule = "danbyte" | "catalyst" | "ask"

/** GET and PUT /api/catalyst-connections/<id>/setup/ */
export interface CatalystSetup {
  setup_at: string | null
  groups: { key: string; label: string; read: boolean; role: string | null }[]
  read_interfaces: boolean
  read_modules: boolean
  places: {
    id: string
    name: string
    create: boolean
    site: { id: string; name: string } | null
  }[]
  fields: { field: string; label: string; rule: CatalystRule }[]
}

export interface CatalystPlace {
  id: string
  name: string
  path: string
  parent: string
  type: string
  match: { id: string; name: string } | null
  devices: number
}

/** GET /api/catalyst-connections/<id>/places/ */
export interface CatalystPlaces {
  places: CatalystPlace[]
  counted: boolean
  note: string
  truncated: boolean
}

export type CatalystChangeKind =
  "site" | "new" | "link" | "update" | "ambiguous" | "missing"

export interface CatalystPreviewRow {
  key: string
  name: string
  kind: CatalystChangeKind | "skipped"
  reason: string
  notes: string[]
  device: { id: string; name: string } | null
  site: string
  device_type: string
  model: string
  serial: string
  stack: string
  fields: string[]
}

export interface CatalystModuleType {
  id: string
  name: string
  part_number: string
}

/** Where a module's type comes from; blank: nothing is known. */
export type CatalystModuleSource =
  "" | "controller" | "ports" | "before" | "likely" | "only"

/** One empty bay of a single change's device. */
export interface CatalystBay {
  bay: string
  type: CatalystModuleType | null
  serial: string
  source: CatalystModuleSource
  source_label: string
  /** A reported part number no module type has. */
  unknown: string
  options: CatalystModuleType[]
  /** What to search the library for when nothing fits. */
  find: string
}

/** Alike bays of one device type, over all devices of an accept. */
export interface CatalystBayLine {
  bays: string[]
  label: string
  /** Certain already, and never changed by the choice. */
  found: (CatalystModuleType & { count: number })[]
  likely: (CatalystModuleType & { count: number })[]
  unknown: string[]
  /** How many devices the choice is for. */
  open: number
  chosen: string | null
  source: CatalystModuleSource
  options: CatalystModuleType[]
  find: string
}

/** POST /api/catalyst-changes/module-models/ */
export interface CatalystModuleModel {
  device_type: { id: string; name: string }
  devices: number
  bays: CatalystBayLine[]
}

export interface CatalystUnmatchedModel {
  kind: "device" | "module"
  manufacturer: string
  model: string
  count: number
}

/** POST /api/catalyst-connections/<id>/preview/ */
export interface CatalystPreview {
  counts: Record<
    | "read"
    | "new"
    | "link"
    | "update"
    | "ambiguous"
    | "same"
    | "skipped"
    | "not_chosen"
    | "left_out",
    number
  >
  skipped_by: Record<string, number>
  sites: number
  no_site: number
  stopped: boolean
  not_read: string[]
  truncated: boolean
  unmatched_models: CatalystUnmatchedModel[]
  rows: CatalystPreviewRow[]
}

export interface CatalystSide {
  value: string
  label: string
}

export interface CatalystEntry {
  field: string
  label: string
  /** `fill` a blank, `set` the controller's value, or `choose`. */
  mode: "fill" | "set" | "choose"
  required?: boolean
  danbyte: CatalystSide
  catalyst: CatalystSide
}

export interface CatalystChange {
  id: string
  connection: string
  kind: CatalystChangeKind
  kind_display: string
  name: string
  device: { id: string; name: string } | null
  site: { id: string; name: string } | null
  info: Partial<
    Record<
      | "model"
      | "hostname"
      | "family"
      | "role"
      | "location"
      | "status"
      | "software"
      | "kind",
      string
    >
  >
  notes: string[]
  reason: string
  matched_by: string
  waits_for: string
  missing_since: string | null
  proposed_status: { id: string; name: string; color: string } | null
  values: Record<string, CatalystSide | undefined>
  entries: CatalystEntry[]
  candidates: { id: string; name: string }[]
  stack: { size: number; member: number; master: boolean; name: string } | null
  interface_count: number
  /** Only on a single change. */
  interfaces: {
    add: { name: string; description: string }[]
    set: { name: string; fields: Record<string, string | number | boolean> }[]
    add_count: number
    set_count: number
  } | null
  /** Only on a single change. */
  modules: CatalystBay[] | null
  version: string
  needs_choice: boolean
  ignored: boolean
  error: string
  created_at: string
  updated_at: string
}

export interface CatalystLink {
  id: string
  connection: string
  connection_name: string
  name: string
  member: number
  device: { id: string; name: string } | null
  site: { id: string; name: string } | null
  device_type: { id: string; name: string } | null
  role: { id: string; name: string; color: string; icon: string } | null
  stack: { id: string; name: string } | null
  /** Whether Catalyst Center reached it; "" when it does not say. */
  reachable: "yes" | "no" | ""
  matched_by: string
  matched_by_display: string
  last_seen_at: string | null
  missing_since: string | null
  last_sync_at: string | null
  created_at: string
}

export type CatalystRunState =
  "running" | "ok" | "failed" | "stopped" | "paused"

/** GET /api/catalyst-connections/<id>/runs/ */
export interface CatalystRun {
  id: string
  started_at: string
  finished_at: string | null
  state: CatalystRunState
  counts: CatalystCounts
  error: string
  problems: { name: string; reason: string }[]
  problem_count: number
}

// ─── Oxidized config backups (#35) ──────────────────────────────────────────

export interface OxidizedConnection {
  id: string
  name: string
  url: string
  username: string
  password_set: boolean
  verify_tls: boolean
  enabled: boolean
  match_by: "address_name" | "address" | "name"
  /** Automatic node sync (#385). */
  auto_sync: boolean
  sync_interval_minutes: 5 | 10 | 15 | 30 | 60
  last_checked_at: string | null
  last_error: string
  node_count: number | null
  /** The last successful node sync. */
  last_sync_at: string | null
  last_sync_attempt_at: string | null
  /** Null while automatic sync is off. */
  next_sync_at: string | null
  link_count: number
  sync: {
    nodes: number | null
    linked: number | null
    pinned: number | null
    /** Matched links waiting for confirmation (#399). */
    proposed: number | null
    unmatched_count: number | null
    /** Links kept despite a namesake (#400). */
    warning_count: number | null
    missing_pinned: number | null
    error: string | null
  }
}

export interface OxidizedNodeLink {
  id: string
  connection: string
  connection_name: string
  /** Exactly one of device / virtual_machine is set (#384). */
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  full_name: string
  node_name: string
  node_group: string
  node_ip: string
  node_model: string
  matched_by: "address" | "name" | "manual"
  /** A sync's match that serves no config until confirmed (#399). */
  proposed: boolean
  last_seen_at: string | null
  created_at: string
}

export interface OxidizedUnmatchedNode {
  full_name: string
  name: string
  ip: string
  model: string
  reason: string
}

export interface OxidizedDeviceLink {
  id: string
  connection: string
  connection_name: string
  full_name: string
  node_ip: string
  node_model: string
  matched_by: string
  last_seen_at: string | null
}

export interface OxidizedConfig {
  link: OxidizedDeviceLink
  config: string
  bytes: number
  lines: number
  cached: boolean
  /** Equal for equal texts; says which one the rules checked. */
  text_id: string
}

export interface OxidizedVersion {
  oid: string
  date: string | null
  author: string
  email: string
  message: string
}

export interface OxidizedDiff {
  from: string
  to: string
  diff: string
  too_large: boolean
  added: number
  removed: number
}

// ─── Stored device configs (/api/devices/<id>/stored-configs/) ─────────────

/** One stored version of a device's config. The list omits `config`. */
export interface DeviceConfigVersion {
  id: string
  device: string
  source: "upload" | "manual"
  file_name: string
  note: string
  /** Bytes of UTF-8 text. */
  size: number
  sha256: string
  created_by: number | null
  created_by_name: string
  created_at: string
  config?: string
  /** With `config`; as on OxidizedConfig. */
  text_id?: string
}

/** A diff between two stored versions; same shape as the Oxidized one. */
export type DeviceConfigVersionDiff = OxidizedDiff

// ─── PRTG monitoring ────────────────────────────────────────────────────────

/** One PRTG core server Danbyte reads from. The API key is write-only. */
export interface PrtgConnection {
  id: string
  name: string
  /** The classic web interface; the API lives under /api/ on it. */
  url: string
  /** Blank derives it from `url`; `v2_base` is what is used. */
  api_v2_url: string
  v2_base: string
  api_key_set: boolean
  verify_tls: boolean
  enabled: boolean
  status_interval_seconds: number
  provision_scope: "checks" | "policies"
  /** The PRTG monitoring engines whose `prtg` checks this answers. */
  engines: string[]
  engine_names: { id: string; name: string }[]
  /** PRTG status code -> Danbyte state; stored cleaned, so every code is in
   * it once saved. Empty = the defaults. */
  state_map: Record<string, string>
  link_mode: "auto" | "review"
  push_enabled: boolean
  /** Whether a push token exists. The token is shown once, by
   * rotate-hook-token. */
  hook_token_set: boolean
  /** Acknowledgements both ways: Danbyte → PRTG and PRTG → Danbyte. */
  write_acknowledgements: boolean
  /** Pause linked PRTG devices for Danbyte's maintenance windows. */
  sync_maintenance: boolean
  last_maintenance_sync_at: string | null
  /** Propose a Danbyte device for every PRTG device nothing answers to. */
  adopt_devices: boolean
  adopt_site: string | null
  adopt_role: string | null
  adopt_device_type: string | null
  adopt_names: {
    site: string | null
    role: string | null
    device_type: string | null
  }
  /** Read PRTG's system information into the drift inbox. */
  read_inventory: boolean
  last_inventory_at: string | null
  version: string
  supported: boolean
  /** Whether API v2 answered the last test; null until one has run. */
  v2_available: boolean | null
  last_checked_at: string | null
  last_error: string
  last_status_at: string | null
  last_status_summary: Record<string, number | string>
  /** Register every device and VM (less the usual exclusions). */
  register_all: boolean
  register_profile: string | null
  register_profile_name: string
  register_group_id: string
  register_group_path: string
  groups_read_at: string | null
  /** Group trees built from Danbyte's sites, locations and roles. */
  group_layout: PrtgGroupLayout
  layout_regions: boolean
  layout_locations: boolean
  /** The probe or group the layout is built under; "" = the registration
   * group. */
  layout_root_id: string
  layout_root_path: string
  last_plan_at: string | null
  last_plan_summary: Record<string, number | string>
  /** Writing to PRTG. */
  seed_device_objid: string
  send_credentials: boolean
  logins_held: boolean
  /** Where they go, in words; said back to let them go again. */
  logins_to: string
  /** Send the object's Danbyte tags to PRTG. */
  send_tags?: boolean
  /** Also site-<slug> and role-<slug>. */
  tag_site_role?: boolean
  auto_apply_registration: boolean
  prune_devices: boolean
  /** Tick "Also remove from PRTG" by default in the delete dialogs. */
  delete_default_remove?: boolean
  /** What this PRTG can create: v2, seed (copies), none, or "" before a
   * check. */
  write_mode: "" | "v2" | "seed" | "none"
  write_detail: string
  write_checked_at: string | null
  last_apply_at: string | null
  last_apply_summary: Record<string, unknown>
  created_at: string
  updated_at: string
}

/** Whether PRTG should monitor a device or VM, set on the object. */
export type PrtgSync = "inherit" | "always" | "never"

export type PrtgGroupLayout = "none" | "sites" | "roles" | "sites_roles"

/** GET /api/prtg/connections/<id>/layout-preview/ */
export interface PrtgLayoutPreview {
  root: { objid: string; path: string; name: string; kind: string } | null
  layout: PrtgGroupLayout
  rows: {
    object: { kind: "device" | "virtual_machine"; id: string; name: string }
    path: {
      name: string
      kind: "region" | "site" | "location" | "role"
      exists: boolean
      matched_by: "" | "tag" | "name"
    }[]
  }[]
  groups: { path: string; names: string[]; objects: string[] }[]
  /** How many devices and VMs the caller may view; the rows cover the
   * first 500. */
  total?: number
}

/** Where a profile puts the credentials one PRTG settings section holds. */
export type PrtgCredentialMode = "inherit" | "group" | "device"

export interface PrtgCredentialPlacementEntry {
  mode: PrtgCredentialMode
  credential?: string
  snmp_profile?: string
}

export type PrtgCredentialPlacement = Record<
  string,
  PrtgCredentialPlacementEntry
>

/** A credential section a profile's sensors need. */
export interface PrtgCredentialSection {
  section: string
  label: string
  /** Danbyte can set it; otherwise only Inherit. */
  writable: boolean
  kinds: string[]
}

/** What PRTG has in effect for a credential section. */
export interface PrtgCredentialState {
  set: boolean | null
  inherited: boolean | null
  source: string
  text?: string
}

/** GET /api/prtg/connections/<id>/credential-state/ */
export interface PrtgCredentialStates {
  objid: string
  sections: Record<string, PrtgCredentialState>
  error?: string
}

/** /api/prtg/credentials/ - secrets are write-only. */
export interface PrtgCredential {
  id: string
  connection: string
  name: string
  kind: "proxmox" | "vmware" | "windows_login" | "ssh"
  kind_display: string
  params: {
    user?: string
    realm?: string
    token_id?: string
    domain?: string
    port?: number
  }
  description: string
  password_set: boolean
  token_secret_set: boolean
  private_key_set: boolean
  created_at: string
  updated_at: string
}

/** A probe or group a PRTG device can live under. */
export interface PrtgGroup {
  objid: string
  name: string
  kind: "probe" | "group"
  path: string
  probe: string
  parent_id: string
  tags?: string[]
}

/** GET /api/prtg/groups/?connection= */
export interface PrtgGroups {
  connection: string
  read_at: string | null
  groups: PrtgGroup[]
  error: string
}

export interface PrtgSensorKindParam {
  name: string
  type: "str" | "int" | "bool" | "choice"
  label: string
  default: string | number | boolean | null
  required: boolean
  choices: string[]
  minimum: number | null
  maximum: number | null
}

export interface PrtgSensorKind {
  value: string
  label: string
  needs: "snmp" | "windows" | null
  per: "device" | "interface"
  default_name: string
  params: PrtgSensorKindParam[]
}

/** A sensor kind PRTG offers to add by hand
 * (`/api/prtg/connections/<id>/sensor-kinds/`). */
export interface PrtgAddableKind {
  /** PRTG's kind id ("ping", "paessler.snmp.traffic_sensor"), or Danbyte's
   * kind when the list is Danbyte's own (seed copies). */
  id: string
  name: string
  description: string
  help: string
  category: string
  /** `danbyte`: Danbyte's parameter form; `generic`: PRTG's schema. */
  form: "danbyte" | "generic"
  danbyte_kind: string | null
  /** Picks rows from PRTG's metascan first (one sensor per row). */
  scan: boolean
  credentials: string
  manual: string
  copy_from_seed: boolean
  /** The same facts under the picker's names (the server sends both). */
  danbyte_form?: boolean
  needs_scan?: boolean
  credential_group?: string
}

export interface PrtgAddableKinds {
  mode: "" | "v2" | "seed" | "none"
  source: "prtg" | "danbyte"
  read_at: string | null
  kinds: PrtgAddableKind[]
  danbyte_forms: number
  detail: string
}

/** One field of PRTG's create form for a kind. */
export interface PrtgSchemaField {
  key: string
  section: string
  section_title: string
  name: string
  label: string
  type: "text" | "password" | "number" | "select" | "multi" | "checkbox"
  default: unknown
  required: boolean
  options: { value: string; label: string }[]
  minimum: number | null
  maximum: number | null
  help: string
}

export interface PrtgSensorSchema {
  kind: string
  fields: PrtgSchemaField[]
  scan: { section: string; field: string } | null
  /** Set when no linked device could describe the kind: no fields. */
  note?: string
}

export interface PrtgScanRow {
  value: string
  name: string
  status: string
  connected: boolean | null
  info: Record<string, unknown>
}

export interface PrtgDeviceTemplates {
  source: "prtg" | "defaults"
  read_at: string | null
  templates: { file_name: string; name: string; id: string }[]
}

export interface PrtgAddSensorResult {
  detail: string
  objids: string[]
  failed: string[]
  sensors: PrtgSensor[]
}

/** GET /api/prtg/profiles/kinds/ */
export interface PrtgSensorKinds {
  kinds: PrtgSensorKind[]
  intervals: number[]
}

export interface PrtgSensorDefinition {
  id?: string
  position?: number
  kind: string
  kind_label?: string
  /** `danbyte`: Danbyte's own kind and form; `generic`: a PRTG kind id with
   * PRTG's create form as `section.field` params. */
  form?: "danbyte" | "generic"
  name: string
  params: Record<string, unknown>
  interval_seconds: number | null
  required: boolean
  tags: string[]
}

export interface PrtgSensorProfile {
  id: string
  connection: string
  name: string
  description: string
  definitions: PrtgSensorDefinition[]
  policy_count: number
  credential_placement?: PrtgCredentialPlacement
  credential_sections?: PrtgCredentialSection[]
  created_at: string
  updated_at: string
}

export type PrtgPolicyScope =
  | "global"
  | "region"
  | "site"
  | "location"
  | "platform"
  | "device_type"
  | "device_role"

export interface PrtgPolicy {
  id: string
  connection: string
  name: string
  enabled: boolean
  priority: number
  scope: PrtgPolicyScope
  scope_display: string
  region: string | null
  target_site: string | null
  location: string | null
  platform: string | null
  device_type: string | null
  device_role: string | null
  target_name: string
  match_tags: string[]
  match_name: string
  match_hardware: string
  applies_to_devices: boolean
  applies_to_vms: boolean
  profile: string | null
  profile_name: string
  group_id: string
  group_path: string
  /** Place matched objects by the connection's group layout. */
  use_layout?: boolean
  /** Overrides the profiles' credential placement, section by section. */
  credential_placement?: PrtgCredentialPlacement
  created_at: string
  updated_at: string
  /** Only on GET /api/prtg/policies/<id>/: how many objects it matches. */
  match_count?: number
}

/** Why an object is left out of PRTG's plan or a planned row cannot be
 * written: the sentence, and what the SPA links it to. */
export interface PrtgIssue {
  code:
    | "excluded"
    | "retired"
    | "address_excluded"
    | "no_check"
    | "no_match"
    | "already_linked"
    | "no_group"
    | "group_gone"
    | "no_snmp"
    | "no_windows"
    | "no_windows_vm"
    | "no_address"
    | "unwanted_sensor"
    | "not_created_sensor"
    | "no_writes"
    | "snmp_scan"
    | "group_writes"
    | "credentials_missing"
    | "no_credential"
    | "empty_group"
  text: string
  /** The policy that decides the group, for no_group / group_gone; the
   * policy that places a credential. */
  policy?: string
  /** The profile that places a credential, for credentials_missing and
   * no_credential. */
  profile?: string
  /** The PRTG settings section a credential issue is about. */
  section?: string
  /** The object whose tab fixes it. */
  object?: { kind: "device" | "virtual_machine"; id: string }
}

/** GET /api/prtg/policies/<id>/matches/ - one device or VM a policy hits. */
export interface PrtgPolicyMatch {
  kind: "device" | "virtual_machine"
  id: string
  name: string
  site: { id: string; name: string } | null
  role: { id: string; name: string } | null
  platform: { id: string; name: string } | null
  prtg_sync: PrtgSync
  linked: boolean
  link: { objid: string; name: string; url: string } | null
  managed: boolean
  via: "" | "never" | "always" | "policy" | "register_all"
  reason: string
  /** The policy that decides the object's group, when a policy does. */
  group_policy: { id: string; name: string } | null
  wins_group: boolean
  policies: { id: string; name: string }[]
}

/** What registers an object in PRTG, in the plan's words. */
export type PrtgRegistrationMode =
  "never" | "always" | "policies" | "register_all" | "none"

/** GET /api/prtg/plan/?device=|virtual_machine= - one per connection.
 * `linked` says whether it is in PRTG, `managed` whether Danbyte created
 * that PRTG device, `registration` what registers it and `planned` what
 * the next plan proposes. */
/** What a device or VM save made of a changed PRTG setting. */
export interface PrtgSavePlan {
  state: "applying" | "planned" | "attention" | "excluded" | "none"
  connections: string[]
  /** The saved object, for the toast's links. */
  object?: { kind: "device" | "virtual_machine"; id: string }
  /** With attention: the first thing blocking its rows. */
  issue?: PrtgIssue | null
}

/** POST /api/prtg/changes/apply-object/ - one entry per connection. */
export interface PrtgApplyObjectResult {
  connection: { id: string; name: string }
  applied: number
  failed: { id: string; kind: string; ok: boolean; detail: string }[]
  results: {
    id: string
    kind: string
    ok: boolean
    detail: string
    status: PrtgChangeStatus
  }[]
  link: { id: string; objid: string; name: string; url: string } | null
}

export interface PrtgPlanEntry {
  connection: {
    id: string
    name: string
    /** Apply automatically is on for the connection. */
    auto_apply?: boolean
    write_mode?: string
  }
  prtg_sync: PrtgSync
  /** Danbyte created the linked PRTG device. */
  managed: boolean
  /** Something registers the object (Monitor in PRTG, a policy, Register
   * all). */
  registers: boolean
  registration: {
    mode: PrtgRegistrationMode
    policies: { id: string; name: string }[]
    group: PrtgPlanEntry["group"]
  }
  planned: {
    create_device: boolean
    sensors: {
      key: string
      name: string
      kind: string
      kind_label: string
      interface: { id: string; name: string } | null
    }[]
    move: {
      from: { objid: string; path: string } | null
      to: { objid: string; path: string; kind?: string } | null
    } | null
    remove: { objid: string; name: string; kind: string }[]
    /** Why nothing is planned, when nothing registers it. */
    reasons: PrtgIssue[]
    /** Planned rows for this object waiting in the review queue. */
    queued: number
    /** Of those, the ones Add to PRTG now would write. */
    ready?: number
    /** How the queued rows stand. */
    statuses?: PrtgChangeStatus[]
    /** An apply of this object's rows is queued or running. */
    applying?: boolean
  }
  via: "" | "never" | "always" | "policy" | "register_all"
  reason: string
  linked: {
    objid: string
    name: string
    group: string
    url: string
    host?: string
    matched_by?: string
    created_here?: boolean
    created_at?: string
    sent_tags?: string[]
  } | null
  group: {
    objid: string
    path: string
    kind?: string
    source: string
    policy?: string
    policy_id?: string
  } | null
  policies: { id: string; name: string }[]
  profiles: string[]
  sensors: {
    key: string
    definition: string
    profile: string
    kind: string
    kind_label: string
    name: string
    params: Record<string, unknown>
    interval_seconds: number | null
    tags: string[]
    required: boolean
    interface: { id: string; name: string } | null
    template: string
    present: boolean
    sensor: { objid: string; name: string } | null
  }[]
  credentials: { kind: string; name: string; version?: string }[]
  /** Where each credential section its sensors need is set, and for
   * Inherit what PRTG had in effect at the last read. */
  credential_placement?: {
    section: string
    label: string
    mode: PrtgCredentialMode
    credential: string
    state: PrtgCredentialState | null
    text: string
  }[]
  problems: string[]
  last_apply?: PrtgLastApply | null
  /** The reason as an issue, when the object is left out. */
  reason_issue?: PrtgIssue | null
  /** The problems as issues, with their link targets. */
  issues?: PrtgIssue[]
  /** Per wanted sensor, where it stands, and the sensors no policy wants. */
  coverage?: PrtgCoverage
}

/** Where one sensor a policy wants stands for an object. */
export type PrtgCoverageStatus =
  "present" | "planned" | "failed" | "waiting" | "skipped" | "off"

/** A wanted sensor turned off (or on) for one device or VM. */
export interface PrtgSensorOverride {
  enabled: boolean
  /** Who set it. */
  by: string
  at: string
  note: string
}

/** The plan entry's `coverage`: the sensors the matching policies and
 * profiles want for the object, and the PRTG sensors none of them wants. */
export interface PrtgCoverage {
  policies: {
    id: string
    name: string
    profile: { id: string; name: string } | null
  }[]
  group: PrtgPlanEntry["group"]
  wanted: {
    key: string
    definition: string
    profile: { id: string; name: string } | null
    policy: { id: string; name: string } | null
    name: string
    kind: string
    kind_label: string
    required: boolean
    interface: { id: string; name: string } | null
    status: PrtgCoverageStatus
    /** Set for this object against what the policies say. */
    override?: PrtgSensorOverride | null
    sensor_id?: string
    sensor_objid?: string
    /** The queue row that would write it (or did, and failed). */
    change_id?: string
    reason?: string
    issue?: PrtgIssue | null
  }[]
  /** How many of `wanted` PRTG has; sensors turned off are not counted. */
  present: number
  extra: {
    sensor_id: string
    objid: string
    name: string
    kind_label: string
    /** manual: added by hand in Danbyte; danbyte: an old definition;
     * prtg: made in PRTG. */
    origin: "manual" | "danbyte" | "prtg"
  }[]
}

/** GET /api/prtg/connections/defaults/ - what the state map editor needs. */
export interface PrtgDefaults {
  codes: { value: string; label: string; fixed: boolean; reason: string }[]
  default_map: Record<string, string>
  statuses: {
    value: string
    label: string
    color: string
    text_color: string
  }[]
}

export interface PrtgDeviceLink {
  id: string
  connection: string
  /** The Danbyte tags Danbyte last wrote onto the PRTG device. */
  sent_tags?: string[]
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  objid: string
  name: string
  host: string
  probe_name: string
  group_path: string
  matched_by: string
  created_here: boolean
  tagged: boolean
  status_raw: number | null
  /** The roll-up of the device's sensors; "" until a read has seen it. */
  state: CheckStatus | ""
  sensor_counts: Record<string, number>
  status_read_at: string | null
  last_seen_at: string | null
  /** The device's page in PRTG. */
  url: string
  /** Set while Danbyte holds the PRTG device paused for a maintenance
   * window: when it paused it, until when, and for which windows. */
  maintenance_paused_at: string | null
  maintenance_paused_until: string | null
  /** Paused in PRTG, by anyone. */
  paused?: boolean
  maintenance_events: { id: string; name: string }[]
  maintenance_note: string
  /** What Danbyte last wrote to PRTG for this device. */
  last_apply?: PrtgLastApply | Record<string, never>
  /** How the connection creates objects in PRTG: sensors can be added by
   * hand under `v2` and `seed`. */
  write_mode?: "" | "v2" | "seed" | "none"
  /** Set while a retirement rule holds the PRTG device paused. */
  rule_paused_at?: string | null
  rule_paused_name?: string
  /** The connection's default for "Also remove from PRTG". */
  delete_default_remove?: boolean
}

export type PrtgRetireAction = "pause" | "delete" | "nothing"

/** What happens in PRTG to a linked object that retires. */
export interface PrtgRetireRule {
  id: string
  connection: string
  name: string
  position: number
  /** Status slugs: any of them matches. */
  statuses: string[]
  /** Tag slugs: any of them matches. */
  tags: string[]
  action: PrtgRetireAction
  action_display: string
  /** Deletes the beat may apply by itself. */
  allow_auto: boolean
  /** Deletes reach PRTG devices Danbyte did not create. */
  delete_any: boolean
  created_at: string
  updated_at: string
}

/** What a delete did in PRTG, one row per linked PRTG device. */
export interface PrtgDeleteResult {
  connection: string
  objid: string
  name: string
  object: string
  action: "remove" | "pause"
  ok: boolean
  queued: boolean
  detail: string
}

/** Where an adopted PRTG device lands, by what it looks like. */
export interface PrtgAdoptionRule {
  id: string
  connection: string
  scope: "name" | "group" | "probe" | "ip"
  scope_display: string
  /** Glob by default, `regex:` for a regular expression, a CIDR for an
   * address rule. */
  pattern: string
  site: string
  site_name: string
  role: string | null
  role_name: string
  device_type: string | null
  device_type_name: string
  weight: number
  enabled: boolean
  created_at: string
  updated_at: string
}

export interface PrtgChange {
  id: string
  kind:
    | "link_device"
    | "adopt"
    | "ambiguous"
    | "create_device"
    | "add_sensor"
    | "remove_sensor"
    | "move_device"
    | "update_host"
    | "remove_device"
    | "create_group"
    | "rename_group"
    | "remove_group"
    | "group_creds"
    | "pause_device"
    | "resume_device"
  kind_display: string
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  key: string
  detail: Record<string, unknown>
  ignored: boolean
  applicable: boolean
  /** A write to PRTG from the planning pass. */
  planned: boolean
  /** Where the row stands in the inbox. */
  status: PrtgChangeStatus
  /** Deletes something in PRTG: applied row by row, never by Apply all. */
  destructive: boolean
  /** A decision row's extra choice: a separate PRTG device for its object. */
  decision?: { can_create: boolean } | null
  created_at: string
  updated_at: string
}

export type PrtgChangeStatus =
  "ready" | "attention" | "applied" | "failed" | "decision"

/** GET /api/prtg/changes/counts/ - the queue's rows by where they stand. */
export interface PrtgChangeCounts {
  open: number
  applied: number
  dismissed: number
}

/** One entry of a planned row's apply log (`detail.log`). */
export interface PrtgApplyLogEntry {
  at: string
  by: string
  ok: boolean
  detail: string
  steps: string[]
  /** PRTG's own words, when the detail is Danbyte's reading of them. */
  prtg?: string
  issue?: PrtgIssue
}

/** A Danbyte object a decision row could link its PRTG device to. */
export interface PrtgDecisionCandidate {
  kind: "device" | "virtual_machine"
  id: string
  name: string
  site: string
  address: string
}

/** A PRTG device on a decision row. */
export interface PrtgDecisionRemote {
  objid: string
  name: string
  host: string
  group?: string
}

/** What Danbyte last wrote to PRTG for an object. */
export interface PrtgLastApply {
  at: string
  kind: string
  ok: boolean
  detail: string
  result: Record<string, unknown>
  by: string
}

/** POST /api/prtg/changes/apply-selected/ and apply-all/. */
export interface PrtgApplyResults {
  applied: number
  failed: { id: string; detail: string }[]
  results: { id: string; ok: boolean; detail: string; status?: string }[]
}

/** GET /api/prtg/device-states/ - one entry per linked device. */
export interface PrtgDeviceState {
  state: CheckStatus | null
  down: number
  warning: number
  name: string
  url: string
}

/** One imported PRTG sensor (GET /api/prtg/sensors/). Read-only: the row is
 * PRTG's, rewritten by every status read. Belongs to a device or a VM. */
export interface PrtgSensor {
  id: string
  connection: string
  connection_name: string
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  /** The link (PRTG device) the sensor sits on. */
  link?: string
  /** The PRTG device the sensor sits on. */
  prtg_device: string
  objid: string
  name: string
  /** PRTG's raw type ("ping", "paessler.http.http_sensor.51"). */
  kind: string
  /** Its display name ("Ping v2"). */
  kind_label: string
  status_raw: number | null
  /** PRTG's own word ("Paused by Dependency"). */
  status: string
  /** The Danbyte state the connection's map gives it. */
  state: CheckStatus | ""
  paused: boolean
  /** Down (Acknowledged) in PRTG. */
  acknowledged: boolean
  /** Danbyte can acknowledge it in PRTG now: down, and the connection
   * writes acknowledgements. */
  ackable?: boolean
  message: string
  tags: string[]
  active: boolean
  last_value: string
  last_value_raw: number | null
  unit: string
  interval_seconds: number | null
  uptime_pct: number | null
  downtime_pct: number | null
  priority: number | null
  last_check_at: string | null
  last_up_at: string | null
  last_down_at: string | null
  probe_name: string
  group_path: string
  last_seen_at: string | null
  /** The sensor's page in PRTG. */
  url: string
  /** The PRTG device's page. */
  device_url: string
  channels_at: string | null
  /** The address PRTG reaches the device on (the link's host). */
  ip_address: { id: string; address: string; dns_name: string } | null
  /** The port an SNMP traffic sensor measures: a device interface or, with
   * `kind: "vm_interface"`, a VM's; `parent` is the device or VM. */
  interface: {
    id: string
    name: string
    kind: "interface" | "vm_interface"
    parent: string
  } | null
  /** The service an HTTP or SSL sensor checks, by its port. */
  service: { id: string; name: string; ports: string } | null
}

/** GET /api/prtg/sensors/summary/ - counts for a status strip. The four
 * states count sensors that are not paused; `paused` counts the rest. */
export interface PrtgSensorSummary {
  total: number
  down: number
  degraded: number
  up: number
  unknown: number
  paused: number
  acknowledged: number
  read_at: string | null
}

/** PRTG's lookup vocabulary for one lookup value. */
export type PrtgLookupState = "ok" | "warning" | "error" | "none" | "unknown"

export interface PrtgChannel {
  id: string
  name: string
  /** PRTG's display string ("0.03 Mbit/s", "No"). */
  value: string
  /** The number in the displayed unit, or a lookup channel's key. */
  value_raw: number | null
  unit: string
  kind: "number" | "percent" | "lookup" | "text"
  state: CheckStatus
  /** PRTG's word for the channel's status. */
  status: string
  lookup_label: string
  limits: {
    warn_min: number | null
    warn_max: number | null
    error_min: number | null
    error_max: number | null
  }
  /** Every value the lookup knows; `to` is set for a range. */
  lookup_states: {
    value: number
    to: number | null
    label: string
    state: PrtgLookupState
  }[]
  min: number | null
  max: number | null
  primary: boolean
}

/** GET /api/prtg/sensors/<id>/channels/ - read on demand, cached for one
 * status interval. `stale` when PRTG failed and the last read is served. */
export interface PrtgChannels {
  fetched_at: string
  stale?: boolean
  summary: {
    message?: string
    status?: string
    last_value?: string
    uptime_for?: string
    downtime_for?: string
  }
  rows: PrtgChannel[]
}

export type PrtgHistoryRange = "1h" | "24h" | "7d"

/** GET /api/prtg/sensors/<id>/history/?range=&channel= */
export interface PrtgHistory {
  range: PrtgHistoryRange
  avg: number | null
  fetched_at: string | null
  stale: boolean
  channels: {
    id: string
    name: string
    unit: string
    points: { t: string; v: number | null }[]
  }[]
}

/** How a pinned channel is drawn: `auto` follows the channel (a gauge for
 * a number, the lookup bar for a lookup, the text for text). */
export type PrtgPinDisplay = "auto" | "gauge" | "lookup" | "value"

/** GET /api/prtg/sensor-pins/?device=|virtual_machine= - a sensor or channel pinned
 * to a device's or VM's Overview. */
export interface PrtgSensorPin {
  id: string
  sensor: string
  /** Blank: the whole sensor is pinned. */
  channel_id: string
  display: PrtgPinDisplay
  position: number
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  /** Exactly one of the six names the pin's object. */
  ip_address: { id: string; name: string } | null
  interface: { id: string; name: string } | null
  vm_interface: { id: string; name: string } | null
  service: { id: string; name: string } | null
  sensor_info: {
    name: string
    kind_label: string
    state: CheckStatus
    status: string
    paused: boolean
    url: string
    last_value: string
    last_check_at: string | null
  }
  created_at: string
}

export interface PrtgHookToken {
  token: string
  path: string
}

export interface PrtgTestResult {
  ok: boolean
  detail: string
  version: string
  probes: number | null
  sensors: number | null
  v2_available: boolean | null
  v2_detail: string
}

// ─── Object reports (api/object_report.py) ──────────────────────────────────

/** The types a PDF report covers, by RBAC slug. */
export type ObjectReportKind = "device" | "prefix" | "ipaddress"

/** Every report the report dialog makes: the object reports and the
 * topology report (api/reports/kinds/topology.py). */
export type ReportKind = ObjectReportKind | "topology"

export interface ObjectReportColumn {
  key: string
  label: string
}

export interface ObjectReportSection {
  key: string
  label: string
  kind: string
  /** On when nothing was chosen before. */
  default: boolean
  /** False when the reader may not view it; `note` says why. */
  available: boolean
  note?: string
  /** A section of the latest N entries (journal, change log). */
  last: boolean
  columns: ObjectReportColumn[]
  default_columns: string[]
}

/** `GET /api/<type>/report/`: what a report can hold for this reader. */
export interface ObjectReportSchema {
  type: ReportKind
  label: string
  plural: string
  columns: ObjectReportColumn[]
  default_columns: string[]
  group_by: ObjectReportColumn[]
  /** The grouping a list starts with (prefixes: `vrf`), else null. */
  default_group_by?: string | null
  sections: ObjectReportSection[]
  papers: string[]
  /** The list can show each prefix's IP addresses (`options.show_ips`). */
  show_ips?: boolean
  /** The cover page: the tenant's name (the project line's default), whether
   * it has an uploaded image, and its default background. */
  cover?: {
    project: string
    upload: boolean
    background: ReportCoverStyle
  }
  limits: {
    objects: number
    object_pages: number
    section_rows: number
    total_rows: number
    columns: number
    last: number
    /** Table cells a report may hold before it renders in the background. */
    cells?: number
    /** Table cells a background report may hold before it is refused. */
    background_cells?: number
    /** The topology report: devices a view's tables list. */
    devices?: number
  }
}

/** One topology view in a topology report, drawn by the browser as the
 * map's Export ▸ PDF draws it (lib/diagram/pdf-drawing.ts). */
export interface TopologyReportView {
  /** The saved view, when it is one. */
  view?: string | null
  title: string
  filters: string
  /** The drawing (sanitised on the server); "" for an estimate. */
  svg: string
  /** The devices the drawing shows. */
  device_ids: string[]
}

/** `POST /api/topology/report/`'s body. */
export interface TopologyReportRequest {
  views: TopologyReportView[]
  sections?: string[]
  columns?: Record<string, string[]>
  options?: {
    title?: string
    paper?: "a4" | "letter" | "a3"
    orientation?: "portrait" | "landscape"
    diagram_orientation?: "portrait" | "landscape"
    title_block?: boolean
    toc?: boolean | null
    dividers?: "auto" | "full" | "compact"
    /** Several views: one PDF with a chapter each, or a ZIP of PDFs. */
    output?: "pdf" | "zip"
    cover?: boolean
    cover_title?: string
    cover_subtitle?: string
    cover_project?: string
    cover_background?: ReportCoverBackground
    /** This report's cover and chapter banner colours. */
    cover_colors?: { horizon: string; wave: string; crest: string }
    /** The sensitivity label every page is marked with. */
    sensitivity_label?: string
  }
}

/** `POST /api/<type>/report/?estimate=1`: what the report would cost. */
export interface ObjectReportEstimate {
  cells: number
  /** Objects with details, and the cover page. */
  pages: number
  seconds: number
  mode: "now" | "background" | "too_large"
  /** Table cells that fit now and in the background. */
  fits: { now: number; background: number }
  /** Too large: what fits. */
  detail?: string
}

/** `POST /api/<type>/report/?print=1`: a link now, or a background job
 * (202) to poll at `status`. */
export type ObjectReportStarted =
  | { url: string }
  | { job: string; status: string; state: string; seconds: number }

/** `GET /api/<type>/report/job/<token>/`. */
export interface ObjectReportJobStatus {
  state: "queued" | "waiting" | "running" | "done" | "failed"
  /** 0-95, the render's time so far against its estimate. */
  progress?: number
  url?: string
  detail?: string
}

/** `POST /api/<type>/report/`'s body. */
export interface ObjectReportRequest {
  ids?: string[]
  filters?: Record<string, string | string[]>
  sections?: string[]
  /** Per section, and `list` for the objects' table. */
  columns?: Record<string, string[]>
  options?: {
    title?: string
    paper?: "a4" | "letter" | "a3"
    orientation?: "portrait" | "landscape"
    group_by?: string | null
    include_summary?: boolean
    list_table?: boolean
    per_object?: boolean
    /** Prefixes: each list row followed by its IP addresses. */
    show_ips?: boolean
    last?: number
    /** A cover page before the report (api/report_cover.py). */
    cover?: boolean
    cover_title?: string
    /** Blank for none; absent for the generated one. */
    cover_subtitle?: string
    cover_project?: string
    cover_background?: ReportCoverBackground
    /** This report's cover colours, in place of the tenant's. */
    cover_colors?: { horizon: string; wave: string; crest: string } | null
    /** The sensitivity label the report is marked with; null for none. */
    sensitivity_label?: string | null
  }
}

/** GET /api/virtualization-sources/<id>/network-plan/ - read-only. */
export interface NetworkPlanRef {
  id: string
  name: string
}
export interface NetworkPlanCable {
  id: string
  numid: number | null
  label: string
}
export interface NetworkPlanNic {
  vm: NetworkPlanRef
  device: NetworkPlanRef
  interface: NetworkPlanRef
  cable: NetworkPlanCable
  nic: string | null
  mac: string
  current: string | null
  wanted: string
}
export interface NetworkPlan {
  source: NetworkPlanRef
  device: NetworkPlanRef | null
  zone: string
  generated_at: string
  counts: Record<string, number>
  vnets_to_create: {
    name: string
    zone: string
    tag: number | null
    suggested: boolean
    cables: NetworkPlanCable[]
  }[]
  nics_wrong_vnet: NetworkPlanNic[]
  nics_without_vnet: NetworkPlanNic[]
  unused_vnets: {
    name: string
    zone: string
    tag: number | null
    alias: string
  }[]
  duplicates: { vnet: string; cables: NetworkPlanCable[] }[]
  conflicts: {
    kind: string
    detail: string
    cable?: NetworkPlanCable
    vm?: NetworkPlanRef
    interface?: NetworkPlanRef
  }[]
  cables_skipped: { cable: NetworkPlanCable; reason: string }[]
  notes: string[]
}

// ─── Known vulnerabilities (#451) ────────────────────────────────────────

export type VulnUpdateSource = "upload" | "server" | "browser"
export type VulnImportKind = "nvd" | "osv" | "msrc" | "kev" | "epss"
export type VulnPriority = "fix_first" | "high" | "medium" | "low"
export type VulnSeverity = "critical" | "high" | "medium" | "low" | "none" | ""
export type VulnConfidence = "exact" | "range" | "partial" | "banner"
export type VulnRunStatus = "running" | "ok" | "failed" | "abandoned"
/** DRF sends decimals as strings. */
export type DecimalValue = string | number

export interface VulnSyncRun {
  id: string
  via: VulnUpdateSource
  status: VulnRunStatus
  started_at: string
  finished_at: string | null
  started_by: string | null
  plan: Record<string, unknown> | null
  counts: Record<string, unknown> | null
  error: string
}

/** GET /api/vulnerabilities/settings/ - everyone reads `enabled`; the rest
 * is there for a deployment admin only (`can_manage`). */
export interface VulnSettings {
  enabled: boolean
  can_manage?: boolean
  update_source?: VulnUpdateSource
  update_sources?: VulnUpdateSource[]
  nvd_url?: string
  epss_url?: string
  kev_url?: string
  osv_url?: string
  sync_epss?: boolean
  sync_kev?: boolean
  /** Microsoft's monthly documents (server and upload modes only). */
  sync_msrc?: boolean
  msrc_url?: string
  msrc?: { months: number; newest: string | null; last_read_at: string | null }
  nvd_api_key_set?: boolean
  last_sync_at?: string | null
  last_sync_status?: string
  last_sync_error?: string
  last_sync_via?: string
  last_run?: VulnSyncRun | null
  records?: number
  records_by_kind?: { cpe: number; purl: number; msrc?: number }
  import_kinds?: VulnImportKind[]
  import_max_bytes?: number
}

export interface VulnSettingsPatch {
  enabled?: boolean
  update_source?: VulnUpdateSource
  nvd_url?: string
  epss_url?: string
  kev_url?: string
  osv_url?: string
  sync_epss?: boolean
  sync_kev?: boolean
  sync_msrc?: boolean
  msrc_url?: string
  nvd_api_key?: string
  nvd_api_key_clear?: boolean
}

export interface VulnRecordBrief {
  vuln_id: string
  aliases: string[]
  summary: string
  published: string | null
  cvss_version: string
  cvss_score: DecimalValue | null
  cvss_severity: VulnSeverity
  attack_vector: string
  kev: boolean
  kev_added: string | null
  kev_due: string | null
  epss: DecimalValue | null
  epss_percentile: DecimalValue | null
  analysed: boolean
}

export interface VulnRef {
  id: string
  name: string
}

export interface VulnMatch {
  id: string
  cve: VulnRecordBrief
  priority: VulnPriority
  confidence: VulnConfidence
  /** `os_build`: the host's Windows build against Microsoft's fixed builds
   * (no mapping, no package; `version` is the build). */
  via: "platform" | "application" | "package" | "os_build"
  version: string
  device: VulnRef | null
  virtual_machine: VulnRef | null
  installed_software: {
    id: string
    version: string
    application: VulnRef | null
  } | null
  /** Null for a match through an inventoried package (`via: "package"`). */
  mapping: { id: string; identifier: string; platform?: VulnRef | null } | null
  /** The package discovery read from the host (`via: "package"`). */
  host_package?: {
    id: string
    name: string
    version: string
    arch: string
    source_name: string
    ecosystem: string
    purl: string
  } | null
  /** The exception that covers it, if one does. */
  exception: VulnExceptionBrief | null
  first_seen_at: string
  last_seen_at: string
  resolved_at: string | null
}

export type VulnExceptionStatus = "not_applicable" | "risk_accepted"
export type VulnExceptionScope =
  "device" | "virtual_machine" | "platform" | "application" | "tenant"

export interface VulnExceptionBrief {
  id: string
  numid: number | null
  status: VulnExceptionStatus
  scope: VulnExceptionScope
  expires_on: string | null
  owner_name: string
}

export type VulnVersionScheme =
  | "auto"
  | "cisco_ios"
  | "cisco_iosxe"
  | "cisco_nxos"
  | "junos"
  | "arista_eos"
  | "semver"
  | "pep440"
  | "dpkg"
  | "apk"
  | "rpm"
  | "winbuild"
  | "dotted"
  | "generic"

export interface ProductMapping {
  id: string
  numid: number | null
  subject_type: "platform" | "devicetype" | "application"
  platform: VulnRef | null
  device_type: VulnRef | null
  application: VulnRef | null
  kind: "cpe" | "purl"
  part: "" | "o" | "a" | "h"
  vendor: string
  product: string
  identifier: string
  version_scheme: VulnVersionScheme
  /** The scheme in force (`auto` resolved). */
  scheme: VulnVersionScheme
  /** How it was chosen when no person did, "Named by the scan rule …". */
  automatic?: string
  enabled: boolean
  coverage: Record<string, number>
  matched_at: string | null
  created_at: string
  updated_at: string
}

export interface ProductMappingWrite {
  platform?: string
  device_type?: string
  application?: string
  identifier?: string
  version_scheme?: VulnVersionScheme
  enabled?: boolean
}

export interface VulnCoverageRow {
  mapping: ProductMapping
  objects: number
  matched: number
  blank_version: number
  version_not_understood: number
  records: Record<string, number>
  /** Null when every record could be compared. */
  not_compared: VulnNotCompared | null
}

/** Records that were neither matched nor ruled out, and why. */
export interface VulnNotCompared {
  records: number
  candidates: number
  reason: "build" | "exact_only" | "scheme" | "bounds" | "version"
  /** `version`: how many hosts or installs have such a version. */
  hosts?: number
}

/** What an object's vulnerability list could not tell. */
export interface VulnComparison {
  compared: boolean
  not_compared: (VulnNotCompared & {
    name: string
    mapping: string
    scheme: VulnVersionScheme
  })[]
}

export interface VulnCoverage {
  results: VulnCoverageRow[]
  /** A platform's hosts that are matched by their Windows build. */
  windows?: { hosts: number; loaded: boolean } | null
}

export interface CpeSearchRow {
  part: string
  vendor: string
  product: string
  cpe: string
  /** Local: records in the store naming it. */
  cves?: number
  /** Remote: an example title and how many CPE names NVD has for it. */
  example_title?: string
  names?: number
  deprecated?: boolean
}

export interface CpeSearchResult {
  query: string
  typed: CpeSearchRow | null
  local: CpeSearchRow[]
  remote: CpeSearchRow[]
  remote_status: "ok" | "cached" | "off" | "limited" | "error"
  remote_error: string
  retry_after?: number
  /** Where the store's records come from; NVD is asked only for `server`. */
  update_source?: VulnUpdateSource
}

/** A device's or VM's open vulnerability records (the list column). */
export interface HostVulnerabilities {
  open: number
  /** The worst priority among them; "" when none is open. */
  priority: VulnPriority | ""
  kev: boolean
  /** Records by a banner's version alone, in none of the others. */
  version_only?: number
}

/** `vulnerability_summary` on device and VM table rows and detail reads
 * (#451): the open matches no exception covers - what the host's
 * Vulnerabilities tab lists by default. Null while the feature is off and
 * on the plain list. */
export interface HostVulnerabilitySummary {
  open: number
  /** The worst CVSS severity among them; "" when none is open or scored. */
  worst_severity: VulnSeverity
  max_cvss: number | null
  fix_first: number
  kev: number
  /** Matches by a banner's version alone, in none of the others. */
  version_only?: number
}

/** GET /api/vulnerabilities/ - one row per record matched in the tenant. */
export interface VulnRecordRow extends VulnRecordBrief {
  /** The record id again, as every list row's key. */
  id: string
  priority: VulnPriority | ""
  devices: number
  virtual_machines: number
  installs: number
  matches: number
  /** Its matches an exception covers (not in the other counts). */
  excepted: number
  /** Its matches by a banner's version alone (not in the other counts). */
  version_only?: number
  first_seen_at: string
}

/** GET /api/vulnerabilities/<id>/ - the record with its open matches. */
export interface VulnRecordDetail extends VulnRecordBrief {
  last_modified: string | null
  vuln_status: string
  rejected: boolean
  cvss_vector: string
  cvss_verified: boolean
  cwes: string[]
  references: { url: string; tags?: string[] }[]
  fixed_in: {
    part?: string
    vendor?: string
    product?: string
    version: string
  }[]
  osv_fixed_in: { ecosystem: string; name: string; version: string }[]
  /** Microsoft's fixed builds per Windows product. */
  msrc_fixed_in?: {
    product: string
    month: string
    fixed: string[]
    kbs: string[]
  }[]
  kev_action: string
  kev_ransomware: string
  epss_date: string | null
  source: string
  fetched_at: string | null
  priority: VulnPriority
  affected_count: number
  excepted_count: number
  /** By a banner's version alone, not in `affected_count`. */
  version_only_count?: number
  affected: VulnMatch[]
}

/** GET /api/vulnerabilities/summary/ - the dashboard widget's numbers. */
export interface VulnSummary {
  records: number
  devices: number
  virtual_machines: number
  matches: number
  kev: number
  critical: number
  new_this_week: number
  excepted: number
  excepted_records: number
  /** Matches and records by a banner's version alone, in no other count. */
  version_only?: number
  version_only_records?: number
  by_priority: Record<VulnPriority, number>
}

export type VulnAnalysisState =
  "not_affected" | "false_positive" | "exploitable"
export type VulnAnalysisJustification =
  | ""
  | "code_not_present"
  | "code_not_reachable"
  | "requires_configuration"
  | "requires_dependency"
  | "requires_environment"
  | "protected_by_compiler"
  | "protected_at_runtime"
  | "protected_at_perimeter"
  | "protected_by_mitigating_control"
export type VulnAnalysisResponse =
  | "can_not_fix"
  | "will_not_fix"
  | "update"
  | "rollback"
  | "workaround_available"

/** GET /api/vulnerability-exceptions/ - a decision about one record. */
export interface VulnException {
  id: string
  numid: number | null
  cve: {
    id: string
    vuln_id: string
    aliases: string[]
    cvss_score: DecimalValue | null
    cvss_severity: VulnSeverity
    kev: boolean
    summary: string
  }
  scope: VulnExceptionScope
  device: VulnRef | null
  virtual_machine: VulnRef | null
  platform: VulnRef | null
  application: VulnRef | null
  status: VulnExceptionStatus
  reason: string
  owner: {
    id: number
    username: string
    display_name: string
    hidden?: boolean
  } | null
  owner_name: string
  expires_on: string | null
  active: boolean
  analysis_state: VulnAnalysisState
  analysis_justification: VulnAnalysisJustification
  analysis_response: VulnAnalysisResponse[]
  cyclonedx: Record<string, unknown>
  /** Open matches it covers that you may see. */
  matches: number
  created_by: { id: number; username: string; display_name: string } | null
  expiry_notified_at: string | null
  created_at: string
  updated_at: string
}

/** POST/PATCH /api/vulnerability-exceptions/. Record and scope only on
 * create. */
export interface VulnExceptionWrite {
  vuln_id?: string
  status?: VulnExceptionStatus
  reason?: string
  owner_id?: number | null
  expires_on?: string | null
  device_id?: string
  virtual_machine_id?: string
  platform_id?: string
  application_id?: string
  analysis_state?: VulnAnalysisState
  analysis_justification?: VulnAnalysisJustification
  analysis_response?: VulnAnalysisResponse[]
}

/** GET /api/vulnerability-exceptions/scopes/ - what the caller may create. */
export interface VulnExceptionScopes {
  scopes: VulnExceptionScope[]
  site_limited: boolean
  /** May name another owner (the people picker's rule); else it is `you`. */
  can_pick_owner: boolean
  you: { id: number; username: string; display_name: string }
}

export type VulnNotifyOn = "fix_first" | "critical" | "kev"

export interface VulnPolicy {
  kev_is_fix_first: boolean
  fix_first_epss: DecimalValue
  fix_first_cvss: DecimalValue
  high_cvss: DecimalValue
  high_epss: DecimalValue
  high_epss_cvss: DecimalValue
  medium_cvss: DecimalValue
  notify_on: VulnNotifyOn[]
  notify_enabled: boolean
  updated_at: string
  can_change: boolean
}

// ─── Discovery (#451 B2) ─────────────────────────────────────────────────

export interface DiscoveryStatus {
  /** The deployment switch, whichever way it is set. */
  deployment_enabled: boolean
  deployment: {
    enabled: boolean
    /** `env`: DANBYTE_DISCOVERY_ENABLED locks it; `setting`: stored, changed
     * on the Discovery card by deployment admins. */
    source: "env" | "setting"
    changed_by: string
    changed_at: string | null
    can_change: boolean
  }
  /** The tenant's Discovery integration toggle. */
  enabled: boolean
  /** Both on. */
  active: boolean
  can_manage: boolean
  /** Run now may offer "Accept new host keys" on this deployment. */
  first_use_keys_allowed: boolean
}

/** Which findings are accepted without a person, by their confidence. */
export type AutoAccept = "off" | "high" | "medium" | "all"

/** Which accepted software is mapped to its product without a person. */
export type AutoMap = "off" | "named" | "name"

export interface DiscoverySettings {
  auto_map: AutoMap
  /** For profiles without a setting of their own. */
  auto_accept: AutoAccept
  deny_subnets: string[]
  /** The transports discovery may log in with, tried in this order. */
  transports: { ssh_key: boolean; ssh_password: boolean; winrm: boolean }
  winrm: {
    /** WinRM can be switched on: built in and not forbidden. */
    available: boolean
    /** Badge text when it cannot: "Not available in this build", … */
    label: string
    reason: string
  }
  /** Service scans may use an nmap the admin installed (#451 B4). */
  nmap: {
    /** Found, runnable and not forbidden by the deployment. */
    available: boolean
    enabled: boolean
    path: string
    version: string
    /** "nmap 7.95 at /usr/bin/nmap", "Not found", … */
    label: string
    reason: string
    /** Outposts whose agent found an nmap it may run. */
    outposts?: string[]
  }
  can_change: boolean
  updated_at: string
  /** There is a login a profile could sign in with. */
  logins: boolean
}

export type InventoryRunStatus =
  | "queued"
  | "running"
  | "ok"
  | "partial"
  | "failed"
  | "skipped"
  | "nothing_read"
  | "cancelled"

export type InventoryHostStatus =
  | "ok"
  | "auth_failed"
  | "host_key_refused"
  | "tls_refused"
  | "unreachable"
  | "timeout"
  | "unsupported"
  | "failed"
  | "no_credential"
  | "no_address"
  | "exempt"
  | "denied"
  | "maintenance"
  | "blocked"
  /** A run on Outposts: why a host was not handed to one. */
  | "no_outpost"
  | "outpost_offline"
  | "outpost_unsupported"
  /** Following neighbours. */
  | "outside"
  | "not_followed"
  | "limit"

export interface InventoryRunCounts {
  hosts?: number
  ok?: number
  packages?: number
  changed?: number
  [status: string]: number | undefined
}

/** `inventory` logs in and reads packages; `service_scan` scans TCP ports
 * (#451 B3). */
export type DiscoveryProfileKind = "inventory" | "service_scan"

/** Where a profile runs: the server, one Outpost, or each host's Outpost. */
export type DiscoveryRunsOn = "server" | "outpost" | "host"

export interface DiscoveryOutpostAbility {
  ok: boolean
  /** The host status a run would record when it cannot ("" when it can). */
  status: "" | "no_outpost" | "outpost_offline" | "outpost_unsupported"
  reason: string
}

/** An Outpost as the Runs on picker shows it (`/api/discovery/outposts/`). */
export interface DiscoveryOutpost {
  id: string
  name: string
  enabled: boolean
  transport: "pull" | "ssh"
  online: boolean
  last_seen_at: string | null
  agent_version: string
  /** The discovery kinds its agent advertised; empty for an older agent. */
  kinds: DiscoveryProfileKind[]
  nmap_version: string
  can: {
    inventory: DiscoveryOutpostAbility
    service_scan: DiscoveryOutpostAbility
    nmap: DiscoveryOutpostAbility
  }
}

export interface InventoryProfile {
  id: string
  numid: number | null
  name: string
  description: string
  enabled: boolean
  /** From before a profile could do both: the first it was given. */
  kind: DiscoveryProfileKind
  /** What it does, in the order it runs. */
  kinds: DiscoveryProfileKind[]
  /** Service scan: ports and "a-b" ranges; empty = the default list. */
  ports: (number | string)[]
  /** Service scan: new connections per second across a run. */
  connects_per_second: number
  /** The deployment's ceiling on connects_per_second. */
  rate_cap: number
  /** Service scan engine (#451 B4). */
  scan_engine: "builtin" | "nmap"
  /** nmap only: --version-intensity 0-5 and the timing template -T2..-T4. */
  nmap_version_intensity: number
  nmap_timing: number
  /** Where it runs; a run on Outposts never falls back to the server. */
  runs_on: DiscoveryRunsOn
  /** Neighbours may be followed into its ranges (#581); switching it on
   * clears the authorisation unless a new statement comes with it. */
  follow_neighbours: boolean
  /** Reads a host at the address outside of a static 1:1 NAT rule for its
   * primary one. On the server only. */
  use_public_address: boolean
  /** Its own setting; "" = the tenant's. */
  auto_accept: AutoAccept | ""
  /** What the next run accepts: never more than was authorised. */
  accepts: AutoAccept
  auto_map: AutoMap | ""
  /** What the next run maps; "off" while it accepts nothing. */
  maps: AutoMap
  /** What stands in the way of accepting; "" when nothing does. */
  accept_note: string
  outpost_id: string | null
  outpost: DiscoveryOutpost | null
  site_ids: string[]
  prefix_ids: string[]
  device_ids: string[]
  virtual_machine_ids: string[]
  /** The monitoring policy scope kinds, resolved by the monitoring resolver. */
  region_ids: string[]
  vrf_ids: string[]
  platform_ids: string[]
  device_type_ids: string[]
  device_role_ids: string[]
  /** Everything in the tenant; set only with `confirm_global: true`. */
  scope_global: boolean
  scope: {
    sites: { id: string; name: string }[]
    prefixes: { id: string; name: string }[]
    devices: { id: string; name: string }[]
    virtual_machines: { id: string; name: string }[]
    regions: { id: string; name: string }[]
    vrfs: { id: string; name: string }[]
    platforms: { id: string; name: string }[]
    device_types: { id: string; name: string }[]
    device_roles: { id: string; name: string }[]
    global: boolean
    /** It covers more than you may view. */
    hidden?: boolean
  }
  interval_hours: number
  window_start: string | null
  window_end: string | null
  max_concurrency: number
  timeout_seconds: number
  authorisation: string
  authorised: boolean
  authorised_by_name: string
  authorised_at: string | null
  /** A shared credential tried right after each host's own. */
  shared_credential_id: string | null
  shared_credential: { id: string; name: string; kind: string } | null
  /** Why it cannot run now; "" when it can. */
  blocked_reason: string
  /** The caller's change/delete rights on this profile. */
  permissions?: ObjectPerms
  last_run_at: string | null
  last_run: {
    id: string
    status: InventoryRunStatus
    created_at: string
    finished_at: string | null
    counts: InventoryRunCounts
  } | null
  /** The last run of each of its kinds. */
  last_runs: {
    id: string
    kind: DiscoveryProfileKind
    status: InventoryRunStatus
    created_at: string
    finished_at: string | null
    counts: InventoryRunCounts
  }[]
  /** When it starts by itself; null when it doesn't. */
  next_run_at: string | null
  created_at: string
  updated_at: string
}

/** A monitoring policy's scope as profile fields, for the profile dialog's
 * copy (`/api/discovery/policy-scope/<id>/`). A copy, not a link. */
export interface DiscoveryPolicyScope {
  id: string
  scope: string
  scope_label: string
  target: { id: string; name: string } | null
  global: boolean
  /** The profile field the target lands in, e.g. "device_role_ids". */
  field: string | null
  /** The policy narrows its scope with filters or a target, not copied. */
  filters: boolean
  copyable: boolean
  reason: string
}

export interface InventoryRun {
  id: string
  profile: { id: string; name: string }
  trigger: "manual" | "schedule"
  kind: DiscoveryProfileKind | "follow"
  /** Following neighbours: how far, and how many devices at most. */
  options?: { steps?: number; limit?: number }
  started_by_name: string
  /** The profile's authorisation when the run was queued, and who
   * recorded it; blank on runs from before it was kept. */
  authorisation?: string
  authorised_by_name?: string
  engine: string
  status: InventoryRunStatus
  created_at: string
  started_at: string | null
  finished_at: string | null
  counts: InventoryRunCounts
  /** One line by reason: "61 without a credential". */
  summary: string
  /** Run now with "Accept new host keys" ticked. */
  accept_new_host_keys: boolean
  errors: string[]
  /** A run on Outposts: hosts still waiting for or with their Outpost. */
  outstanding?: number
  /** Detail only: whether the store has advisory data for the packages
   * this run brought; null when that does not apply. */
  advisories?: PackageAdvisoryState | null
}

/** Whether the vulnerability store holds advisory data for packages read
 * after its last fetch (#451, `discovery.advisories`). */
export interface PackageAdvisoryState {
  mode: "upload" | "server" | "browser" | ""
  /** `no_source`: OSV publishes no advisories for the host's distribution,
   * so its packages are never matched. */
  state: "fetched" | "not_fetched" | "queued" | "running" | "no_source"
  last_fetch: string | null
  /** With `no_source`: the distribution, "Fedora". */
  distribution?: string
  /** The caller may sync or import (deployment admin). */
  can_sync?: boolean
}

/** How discovery read a host, most secure first; `ssh` is an older run. */
export type InventoryTransport = "ssh_key" | "ssh_password" | "winrm" | "ssh"

/** `GET /api/discovery/follow/`: what a follow run can ride on. */
export interface FollowOptions {
  /** Those that allow it. `reason`: why it can't carry one now, "" when it
   * can. */
  profiles: { id: string; name: string; reason: string }[]
  steps: { default: number; max: number }
  limit: { default: number; max: number }
}

export interface InventoryHostResult {
  id: string
  /** Following neighbours: what the neighbour is called, and its distance
   * from the start. */
  name?: string
  step?: number | null
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  address: string
  /** The host's own address, when `address` is its public one. */
  inside_address?: string
  status: InventoryHostStatus
  transport: InventoryTransport | ""
  /** Each transport considered, in order: skipped (and why) or what it
   * answered. */
  attempts: { transport: InventoryTransport; outcome: string; reason: string }[]
  /** "host", "shared: <name>", or "" when nothing was tried. */
  credential_source: string
  /** The host's key was accepted on first use by this run. */
  key_first_use: boolean
  message: string
  /** Who can accept its host key, when that is why no login was sent. */
  can_accept_key?: string
  packages: number
  added: number
  removed: number
  updated: number
  finished_at: string | null
  /** Service scan: the address scanned, open ports, connections made. */
  ip_address?: string | null
  services?: number
  connects?: number
  /** What read it: "server", or "outpost: <name>"; "" when nothing did. */
  engine?: string
}

export type ServiceConfidence = "high" | "medium" | "low"

/** An open TCP port a service scan found (`/api/discovery/services/`). */
export interface ObservedService {
  id: string
  address: string
  port: number
  protocol: string
  ip_address: string
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  service_name: string
  banner: string
  product: string
  vendor: string
  version: string
  cpe: string
  os_guess: string
  source: "danbyte" | "recog" | "nmap" | "banner" | "port"
  rule: string
  confidence: ServiceConfidence
  http: {
    status?: number
    server?: string
    powered_by?: string
    location?: string
    title?: string
  }
  tls: {
    subject_cn?: string
    issuer_cn?: string
    not_after?: string
    fingerprint_sha256?: string
    self_signed?: boolean
  }
  certificate: string | null
  first_seen: string
  last_seen: string
  gone_at: string | null
  run: string | null
}

export type FindingPlace =
  | "services"
  | "software"
  // A field of the host itself.
  | "platform"
  | "software_version"
  | "serial_number"
  | "dns_name"

export type FindingKind =
  | "service"
  | "software"
  | "join"
  | "cpe"
  // From the package inventory (#451).
  | "platform"
  | "application"
  | "link"
  // What a source read about the host.
  | "version"
  | "serial"
  | "dns_name"
  // From either: an application without an end-of-life product.
  | "eol"

/** A host and the package that put it in an `application`/`link` finding. For
 * `eol` the application itself. */
export interface FindingPackageEvidence {
  kind: "device" | "virtual_machine"
  id: string
  name: string
  package: string
  version: string
}

export interface FindingEvidence {
  observed_id: string
  address: string
  port: number
  protocol: string
  service_name: string
  banner: string
  source: ObservedService["source"]
  rule: string
  confidence: ServiceConfidence
  product: string
  vendor: string
  version: string
  cpe: string
  last_seen: string
}

/** A proposal in the review queue (`/api/discovery/findings/`). */
export interface DiscoveryFinding {
  id: string
  kind: FindingKind
  /** `ip_address`: an address without a device or VM. */
  host: {
    kind: "device" | "virtual_machine" | "ip_address"
    id: string
    name: string
  } | null
  title: string
  proposal: {
    name?: string
    protocol?: string
    port?: number
    application?: { id: string; name: string } | null
    application_name?: string
    version?: string
    identifier?: string
    /** `platform`: the tenant's platform (null: create one), its name, the
     * host's platform now and the end-of-life cycle it gets. */
    platform?: { id: string; name: string } | null
    platform_name?: string
    current?: { id: string; name: string } | string | null
    eol?: { product: string; cycle: string } | null
    /** `eol`: the end-of-life product the application gets. */
    product?: { source: string; name: string; label: string }
    /** `application` / `link`. */
    software?: string
    package_names?: string[]
    /** Also `eol`. */
    hosts?: number
    /** `version`, `serial`, `dns_name`: what was read, what is recorded now is
     * in `current`, and who read it, the most trusted first. */
    value?: string
    sources?: { source: string; label: string; seen_at: string }[]
    /** What a new platform gets. */
    manufacturer_id?: string | null
    ip_address?: string | { id: string; ip_address: string }
  }
  /** `platform`: what the read found. */
  os?: {
    os_id: string
    version_id: string
    pretty_name: string
    collected_at: string
  }
  /** `software` of a host that runs an Outpost, in place of `evidence`: the
   * address it calls from and the name it gives. */
  outpost?: { address: string; hostname: string; last_seen: string }
  /** `application` / `link`: up to 20 hosts with the package. */
  packages?: FindingPackageEvidence[]
  confidence: ServiceConfidence
  ignored: boolean
  /** Whether the reader may accept it. */
  can_accept: boolean
  /** Where on the host's page its result would stand. */
  place: FindingPlace
  /** `platform`: the shared logins that cover the host once it is accepted;
   * "" for one the reader may not see. */
  logins?: string[]
  evidence: FindingEvidence[]
}

/** `POST /api/discovery/findings/accept/`. */
export interface FindingsAccepted {
  created: { finding: string; kind: FindingKind; accepted: string }[]
  /** Findings whose object was there already. */
  already: string[]
  refused: { id: string; title: string; reason: string }[]
}

export interface FindingsPage extends Paginated<DiscoveryFinding> {
  totals: Record<FindingKind, number>
  /** Open ports on addresses that no device or VM has. */
  without_host: { ports: number; addresses: number }
}

/** A finding that was accepted and not taken back. */
export interface AcceptedFinding {
  id: string
  kind: FindingKind
  title: string
  confidence: ServiceConfidence | ""
  host: DiscoveryFinding["host"]
  /** By a profile, without a person; `accepted_by` authorised it. */
  automatic: boolean
  profile: string
  accepted_by: string
  accepted_at: string
}

/** What a new device or VM for an address starts from. */
export interface AddressHostStart {
  id: string
  ip_address: string
  name: string
  name_from: "dns" | "certificate" | ""
  site_id: string | null
}

/** A host as a profile's scope resolves now (`.../hosts/`). */
export interface InventoryScopeHost {
  kind: "device" | "virtual_machine" | "ipaddress"
  ip_address?: { id: string; address: string }
  id: string
  name: string
  address: string
  /** The host's own address, when `address` is its public one. */
  inside_address?: string
  status: InventoryHostStatus | "ready"
  message: string
  credential: { id: string; name: string } | null
  credential_source: string
  scan_exempt: boolean
  /** "server", or the "outpost: <name>" that would read it. */
  engine?: string
  /** Whether the caller may set its scan_exempt. */
  permissions?: { change: boolean }
}

/** `POST /api/discovery/exempt/` with `objects`. */
export interface ScanExemptManyResult {
  updated: { kind: string; id: string }[]
  scan_exempt: boolean
  not_found: number
}

/** An observed SSH host key nobody has accepted yet (`…/host-keys/`). */
export interface PendingHostKey {
  id: string
  device: { id: string; name: string } | null
  virtual_machine: { id: string; name: string } | null
  address: string
  /** The host's own address, when `address` is its public one. */
  inside_address?: string
  key_type: string
  fingerprint: string
  first_seen: string | null
  last_seen: string | null
  /** For a key accepted elsewhere: the addresses it was accepted for. */
  accepted_for: string[]
  /** The host has an accepted key of this type and this one differs. */
  mismatch: boolean
  can_accept: boolean
}

export interface HostKeyAcceptResult {
  accepted: string[]
  refused: { id: string; reason: string }[]
  not_found: number
}

export type SharedCredentialKind =
  | "ssh_password"
  | "ssh_key"
  | "https_login"
  | "windows_login"
  | "proxmox"
  | "vmware"
  | "winrm_cert"

/** A login shared by every host its scope matches (DCIM → Device access). */
export interface SharedCredential {
  id: string
  name: string
  kind: SharedCredentialKind
  username: string
  port: number | null
  secret_managed: boolean
  secret_provider: string
  secret_path: string
  secret_set: boolean
  description: string
  enabled: boolean
  weight: number
  fall_through: boolean
  applies_to_devices: boolean
  applies_to_vms: boolean
  all_hosts: boolean
  role_ids: string[]
  device_type_ids: string[]
  platform_ids: string[]
  site_ids: string[]
  tag_ids: string[]
  scope: {
    roles: { id: string; name: string; color: string }[]
    device_types: { id: string; name: string }[]
    platforms: { id: string; name: string }[]
    sites: { id: string; name: string }[]
    tags: { id: string; name: string; color: string }[]
  }
  /** Hosts it was set on by hand, besides the scope. */
  named_hosts: number
  /** The hosts it is used on that one sees, and how many more there are. Null
   * in the answer to a save. */
  hosts: { count: number; hidden: number } | null
  last_used_at: string | null
  times_used: number | null
  /** Asked for one host: what brings it there. */
  why: SharedLoginReason[] | null
  created_at: string
  updated_at: string
}

export interface SharedLoginReason {
  /** "host": set on it by hand. */
  by: "host" | "all" | "role" | "device_type" | "platform" | "site" | "tag"
  name: string
  color: string
}

/** A host a shared login is used on (monitoring/shared_login_hosts.py). */
export interface SharedLoginHost {
  id: string
  kind: "device" | "virtualmachine"
  name: string
  address: string
  role: { id: string; name: string; color: string } | null
  site: { id: string; name: string; color: string } | null
  platform: { id: string; name: string; color: string } | null
  why: SharedLoginReason[]
  by_hand: boolean
  may_change: boolean
  last_used_at: string | null
  times_used: number
  /** Null for a login that is not for SSH, or a host without an address. */
  key: "accepted" | "not_accepted" | null
}

export interface SharedLoginHosts {
  count: number
  total: number
  hidden: number
  page: number
  results: SharedLoginHost[]
  facets: Record<
    "kind" | "site" | "role",
    { id: string; name: string; count: number }[]
  >
}

export interface SharedLoginHolder {
  kind: "user" | "group"
  id: number
  name: string
  /** Null: not allowed. A list: only at these sites; empty: anywhere. */
  use: string[] | null
  reveal: string[] | null
}

export interface SharedCredentialMatches {
  count: number
  sample: { kind: "device" | "virtual_machine"; id: string; name: string }[]
}

export interface HostPackage {
  id: string
  name: string
  version: string
  arch: string
  source_name: string
  source_version: string
  /** `generic`: a Windows program - inventory only, never matched. */
  type: "deb" | "rpm" | "apk" | "generic"
  ecosystem: string
  purl: string
  publisher: string
  first_seen: string
  last_seen: string
  /** The application whose package names take it (#451); null when none,
   * or without application view. */
  application?: { id: string; name: string } | null
  /** Open matches through this package no exception covers, with the
   * worst CVSS severity; null while vulnerability data is off. */
  cves?: { count: number; severity: VulnSeverity | "" } | null
}

export interface WindowsHotfix {
  /** "KB5044281"; "" for a cumulative update from the registry, which has a
   * `build` ("26300.10251") and no KB number. */
  id: string
  build?: string
  description: string
  installed_on: string
}

export type WindowsPartName =
  | "hotfixes"
  | "features"
  | "architecture"
  | "programs"
  | "framework"
  | "dotnet"
  | "antivirus"
  | "defender"

/** Where a value was read. */
export type WindowsSource =
  "" | "cim" | "registry" | "files" | "services" | "process"

/** One antivirus program of a Windows host (discovery/host_antivirus.py). */
export interface HostAntivirus {
  name: string
  /** Comes with Windows: being there says nothing about being on. */
  builtin: boolean
  /** "" when not known. */
  state: "on" | "off" | "passive" | ""
  signatures_at: string | null
  sources: Partial<Record<"name" | "state" | "signatures", WindowsSource>>
}

export interface WindowsPart {
  state: "read" | "refused" | "failed" | "not_applicable"
  source: WindowsSource
  /** Windows' own code, short. */
  error: string
}

export interface HostOsFact {
  os_id: string
  version_id: string
  codename: string
  pretty_name: string
  ecosystem: string
  package_manager: string
  /** Windows: build and UBR (`version_id` holds 10.0.<build>.<ubr>). */
  build: string
  ubr: number | null
  edition: string
  display_version: string
  /** Windows: registry InstallationType (`Server` = Desktop Experience,
   * `Server Core`, `Client`) and the OS architecture (`x64`, `arm64`, `x86`). */
  installation_type: string
  architecture: string
  hotfixes: WindowsHotfix[]
  features: string[]
  /** Windows: the updates on it, and how many. */
  updates?: HostUpdatesState & { count: number }
  /** Windows: whether each part was read. Empty for a read from before that
   * was asked. */
  windows_parts: Partial<Record<WindowsPartName, WindowsPart>>
  /** Windows: found, looked and found none, could not look; "" for a read that
   * didn't ask. */
  antivirus?: "found" | "none" | "unknown" | ""
  antivirus_programs?: HostAntivirus[]
  transport: InventoryTransport | ""
  collected_at: string
}

/** What is known about the updates of a host (discovery/host_updates.py). */
export interface HostUpdatesState {
  /** Of the last read of the host; `unknown` when nobody noted it. */
  state: "read" | "refused" | "failed" | "unknown"
  source: WindowsPart["source"]
  /** Windows' own code, short. */
  error: string
  /** When the list was last read; null when it never was. */
  read_at: string | null
  /** The day of the newest update. */
  last_updated_on: string | null
}

/** One row of /api/devices/<id>/updates/. */
export interface HostUpdate {
  id: string
  /** Empty for a cumulative update only known by its build. */
  kb: string
  build: string
  kind: string
  installed_on: string | null
  /** Microsoft's page of the KB. */
  url: string
}

export interface HostUpdatePage extends Paginated<HostUpdate> {
  /** Null for a host that is not Windows. */
  updates: HostUpdatesState | null
}

/** One row of /api/windows-updates/: an update some host has. */
export interface WindowsUpdateRow {
  /** The KB, else the build: what its page is opened with. */
  id: string
  kb: string
  build: string
  kind: string
  hosts: number
  first_installed_on: string | null
  last_installed_on: string | null
  url: string
}

/** Whether a host has one update (discovery/windows_updates.py). */
export type UpdateVerdict =
  | "installed"
  | "newer"
  /** Its build is older. */
  | "missing"
  /** Only that its list does not have it: no build to go by. */
  | "not_listed"
  | "unknown"
  | "other_release"

/** /api/windows-updates/<KB or build>/. */
export interface WindowsUpdateDetail {
  id: string
  kb: string
  build: string
  url: string
  hosts: Record<UpdateVerdict, number>
  /** The builds that brought it, one per release; empty when not known. */
  builds: string[]
}

/** One row of /api/windows-updates/<KB or build>/hosts/. */
export interface WindowsUpdateHost {
  id: string
  host: { kind: "device" | "virtual_machine"; id: string; name: string }
  site: { id: string; name: string } | null
  os: string
  build: string
  verdict: UpdateVerdict
  installed_on: string | null
  last_updated_on: string | null
  updates_read_at: string | null
}

/** One row of /api/program-hosts/?name=: a host that has the program now. */
export interface ProgramHost {
  id: string
  host: { kind: "device" | "virtual_machine"; id: string; name: string }
  site: { id: string; name: string } | null
  version: string
  arch: string
  publisher: string
  first_seen: string
  last_seen: string
}

export interface HostPackagePage extends Paginated<HostPackage> {
  os: HostOsFact | null
  /** Windows: the Microsoft product it matches as (blank with a `flag`
   * when it cannot be placed) and its open OS-build CVEs. */
  os_build?: {
    product: string
    build: string
    flag: "" | "product_unknown" | "ubr_unknown"
    open: number
  } | null
  /** Whether the store holds advisory data for these packages yet; null
   * while vulnerability data is off or nothing is matched. */
  advisories?: PackageAdvisoryState | null
}

// ─── Device dependencies (#450) ─────────────────────────────────────────────

export type DependencyLineStyle = "solid" | "dashed" | "dotted"

/** /api/dependency-media/ - what a dependency runs over (editable catalog). */
export interface DependencyMedium {
  id: string
  name: string
  slug: string
  /** #rrggbb or "" for none. */
  color: string
  text_color: string
  /** Lucide icon name, or "". */
  icon: string
  line_style: DependencyLineStyle
  description: string
  weight: number
  usage_count: number
  owning_site: { id: string; name: string } | null
  permissions?: ObjectPerms
  created_at: string
  updated_at: string
}

/** `?picker=1` on /api/dependency-media/, and a dependency's `medium`. */
export type DependencyMediumRef = Pick<
  DependencyMedium,
  "id" | "name" | "slug" | "color" | "text_color" | "icon" | "line_style"
>

export interface DependencyMediumWritePayload {
  name: string
  slug?: string
  color: string
  icon: string
  line_style: DependencyLineStyle
  weight: number
  description: string
}

export type DependencyKind = "dependency" | "peer"

/** One end of a dependency; null when the caller may not view the device. */
export interface DependencyEnd {
  id: string
  name: string
  site: { id: string; name: string } | null
}

/** /api/device-dependencies/ - the downstream depends on the upstream. */
export interface DeviceDependency {
  id: string
  numid: number | null
  upstream: DependencyEnd | null
  downstream: DependencyEnd | null
  kind: DependencyKind
  kind_display: string
  medium: DependencyMediumRef | null
  redundancy_group: string
  description: string
  comments: string
  tags: Tag[]
  custom_fields: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface DeviceDependencyWritePayload {
  upstream_id?: string
  downstream_id?: string
  kind?: DependencyKind
  medium_id?: string | null
  redundancy_group?: string
  description?: string
}

export type ImpactLevel = "outage" | "reduced_redundancy"

/** GET /api/devices/<id>/impact/ and /api/device-dependencies/impact/. */
export interface DependencyImpact {
  root: { id: string; name: string }[]
  devices: {
    id: string
    name: string
    level: ImpactLevel
    depth: number
    via: { id: string; name: string }[]
    site: { id: string; name: string } | null
    rack: { id: string; name: string } | null
  }[]
  counts: Record<ImpactLevel, number>
  truncated: boolean
  impacts: { object_type: string; object_id: string; level: string }[]
}

export interface DependencyTreeNode {
  /** The device id, or `hidden-N` for a device the caller may not view. */
  id: string
  name: string
  hidden: boolean
  site: { id: string; name: string } | null
  role: { id: string; name: string; color: string } | null
  status: StatusMini | null
  /** Worst live check status of the device's addresses. */
  check: string | null
}

export interface DependencyTreeEdge {
  id: string
  upstream: string
  downstream: string
  kind: DependencyKind
  medium: DependencyMediumRef | null
  redundancy_group: string
  description: string
}

/** One proposal of POST /api/device-dependencies/suggest/. */
export interface DependencyProposal {
  /** `<upstream id>:<downstream id>`. */
  key: string
  upstream: DependencyEnd
  downstream: DependencyEnd
  /** Hops from the core to the downstream. */
  distance: number
  /** How the direction was read: one hop closer to the core, or an uplink
   * port on one side of two devices at one distance. */
  direction: "distance" | "uplink"
  evidence: "cable" | "lldp"
  medium_guess: string
  medium: DependencyMediumRef | null
  redundancy_group: string
  ports: { downstream: string; upstream: string; evidence: "cable" | "lldp" }[]
}

export interface DependencySuggestion {
  core: DependencyEnd
  max_depth: number
  /** Devices the walk reached, the core included. */
  reached: number
  skipped_existing: number
  truncated: boolean
  proposals: DependencyProposal[]
}

/** POST /api/device-dependencies/suggest/confirm/ - one result per row. */
export interface DependencyConfirmResult {
  created: number
  results: (
    | { index: number; ok: true; id: string }
    | { index: number; ok: false; errors: Record<string, unknown> }
  )[]
}

/** GET /api/devices/<id>/dependencies/. */
export interface DependencyTree {
  root: DependencyTreeNode
  nodes: DependencyTreeNode[]
  edges: DependencyTreeEdge[]
  depth: number
  truncated: { up: boolean; down: boolean }
  /** The root-cause hold (#450); null with root-cause alerting off. */
  hold_seconds?: number | null
  /** Upstreams whose fastest check runs less often than the hold. */
  slow_upstreams?: { id: string; name: string; interval_seconds: number }[]
}

// ─── 3D model packs (/api/model-packs/) ─────────────────────────────────────

export type ModelPackStatus =
  | "checking"
  | "checked"
  | "refused"
  | "installing"
  | "installed"
  | "failed"
  | "replaced"

/** One finding of the pack checker. */
export interface ModelPackFinding {
  level: "error" | "warning"
  path: string
  message: string
}

/** One type's row of the pack checker's table. */
export interface ModelPackPart {
  kind:
    | "device-type"
    | "module-type"
    | "accessory-type"
    | "rack-kit"
    | "rack-type"
    | "port-part"
  path: string
  part: string
  triangles: number | null
  far_triangles: number | null
  bytes: number | null
  far_bytes: number | null
  bays: number
  ports: number
  leds: number
  errors: number
  warnings: number
}

/** A type the dry run or the install matched or created. */
export interface ModelPackType {
  kind:
    | "device-type"
    | "module-type"
    | "accessory-type"
    | "rack-kit"
    | "rack-type"
    | "port-part"
  path: string
  name: string
  action: "matched" | "created" | "error"
  /** Set once installed. */
  id: string
  notes: string[]
  /** Device and module types: what the import changed on the type. */
  changes?: { added: number; updated: number; removed: number; kept: number }
}

export interface ModelPackImport {
  created: number
  matched: number
  errors: number
  types: ModelPackType[]
  unused_models: string[]
}

/** A pack a pack needs (pack.yaml `requires`) and where it stands. */
export interface ModelPackNeed {
  id: string
  state: "installed" | "bundle" | "missing"
  /** The installed version, if any. */
  installed: string | null
  /** Missing: the zip to get. */
  zip?: string
  /** Missing, and the pack catalog offers it: "Install with it". */
  available?: {
    url: string
    name: string
    version: string
    sha256: string
    size: number | null
  }
}

export interface ModelPackCheck {
  ok: boolean
  errors: number
  warnings: number
  pack: Record<string, string | string[]>
  parts: ModelPackPart[]
  findings: ModelPackFinding[]
}

/** One pack of a bundle in its check. */
export interface ModelPackSection {
  id: string
  name: string
  version: string
  license: string
  author: string
  description: string
  requires: string[]
  files: { path: string; size: number }[]
  check: ModelPackCheck
  import: ModelPackImport | null
  installed: { id: string; version: string; sha256: string } | null
  needs: ModelPackNeed[]
  installable: boolean
  status: "ready" | "errors" | "installed" | "update"
}

/** What the install did with one pack of a bundle, or a required pack. */
export interface ModelPackOutcome {
  id: string
  name: string
  version: string
  status: "installed" | "skipped" | "failed" | "refused"
  reason: string
  via?: "requires"
  /** The pack's record, once installed. */
  record?: string
  superseded?: string[]
  created?: number
  matched?: number
  errors?: number
}

export interface ModelPack {
  id: string
  kind: "pack" | "bundle"
  slug: string
  name: string
  version: string
  license: string
  author: string
  source: "upload" | "url"
  source_url: string
  filename: string
  sha256: string
  size: number
  status: ModelPackStatus
  progress: {
    phase?: string
    done?: number
    total?: number
    /** A bundle: the pack at work. */
    pack?: string
    index?: number
    count?: number
  }
  error: string
  replace_photos: boolean
  /** Update from pack: the YAML replaced what was changed here. */
  overwrite: boolean
  /** Installs by itself once the check finds nothing to review. */
  auto_install: boolean
  requires: string[]
  /** The bundle a pack was installed from. */
  bundle: {
    id: string | null
    slug: string
    name: string
    version: string
  } | null
  types: number
  installable: boolean
  check_errors: number
  check_warnings: number
  created_at: string
  created_by: string | null
  installed_at: string | null
  installed_by: string | null
}

export interface ModelPackDetail extends ModelPack {
  report: {
    refusals?: string[]
    check?: ModelPackCheck
    import?: ModelPackImport
    installed?: { id: string; version: string; sha256?: string } | null
    needs?: ModelPackNeed[]
    catalog_error?: string
    /** A bundle: bundle.yaml, its own problems and a section per pack. */
    bundle?: {
      id?: string
      name?: string
      description?: string
      version?: string
      packs: { id: string; name: string; version: string }[]
    }
    problems?: { level: "error" | "warning"; message: string }[]
    packs?: ModelPackSection[]
    /** An auto install: where it stands, and why it waits for review. */
    auto?: {
      state: "review" | "waiting" | "installing" | ModelPackStatus
      reasons?: string[]
    }
  }
  result: Partial<ModelPackImport> & {
    packs?: ModelPackOutcome[]
    requires?: ModelPackOutcome[]
  }
  files: { path: string; size: number }[]
  /** The packs this one requires, as they stand now. */
  needs: ModelPackNeed[]
  history: {
    id: string
    version: string
    status: ModelPackStatus
    installed_at: string | null
    installed_by: string | null
  }[]
}

/** A pack or bundle in the public device library, as this tenant stands
 * with it (GET /api/model-packs/library/). */
export type LibraryPackStatus =
  "not_installed" | "installed" | "update_available"

export interface LibraryPack {
  id: string
  kind: "pack" | "bundle"
  name: string
  description: string
  version: string
  license: string
  author: string
  requires: string[]
  includes: string[]
  counts: Record<string, number>
  types: number
  size: number | null
  installed_version: string | null
  status: LibraryPackStatus
  /** The oldest Danbyte that can use it, "" for any. */
  min_danbyte: string
  /** Why this Danbyte can't install it, "" when it can. */
  refused: string
}

/** One type in the library, slimmed to what the Devices table shows. */
export interface LibraryDevice {
  id: string
  kind: string
  vendor: string
  model: string
  part_number: string
  family: string
  category: string
  packs: string[]
}

export type ModelPackLibrary =
  | { offline: true; detail: string; can_install: boolean }
  | {
      offline: false
      can_install: boolean
      generated: string
      fetched_at: string
      packs: LibraryPack[]
      devices: LibraryDevice[]
      /** How many types the list holds, community ones included. */
      types: number
    }

/** One row of the library's list of types: a pack's, or a community one. */
export interface LibraryType {
  id: string
  kind: "device" | "module" | "pluggable" | "rack-kit" | "rack-type"
  vendor: string
  model: string
  part_number: string
  family: string
  category: string
  u_height: number | null
  ports: number
  bays: number
  has_3d: boolean
  packs: string[]
  /** A community type: added by itself, without a 3D model. */
  community: boolean
  /** A community type's YAML in the library. */
  file: string
  /** The device or module type a community type already is here. */
  added: { id: string; name: string } | null
}

export type LibrarySource = "server" | "browser" | "file"

/** What a reset changes on one interface (POST /api/interfaces/reset/). */
export interface PortResetPlan {
  id: string
  name: string
  device: string
  /** Why it can't be reset, or "". */
  error: string
  changes: { field: string; label: string; old: string; new: string }[]
}

/** A pack in the copy a browser read: with its zip, for the browser to get. */
export interface OfferedPack extends LibraryPack {
  url: string
  sha256: string
}

/** The library as this user brought it (GET /api/model-packs/library/offer/). */
export interface LibraryOffer {
  catalog_url: string
  /** The same files at a second address, or "". */
  backup_url: string
  can_install: boolean
  can_add: ("device" | "module")[]
  offer: {
    source: "browser" | "file"
    file: string
    fetched_at: string
    types: number
    packs: OfferedPack[]
  } | null
}

/** One community type's outcome (POST /api/model-packs/library/add/). */
export interface LibraryAddResult {
  id: string
  name: string
  vendor?: string
  ok: boolean
  error: string | null
  type?: {
    kind: "device" | "module"
    id: string
    name: string
    created: Record<string, number>
    notes: string[]
  }
}

export interface ModelPackLimits {
  max_bytes: number
  source_url: string
  catalog_url: string
  allowed_hosts: string[]
  downloads: boolean
  can_install: boolean
}

/** First-time setup (GET /api/setup/, core/setup.py). */
export type SetupStep =
  | "welcome"
  | "connectivity"
  | "use"
  | "site"
  | "access"
  | "library"
  | "integrations"
  | "done"

export interface SetupState {
  /** Why the wizard opens by itself for this user, or null. */
  auto_open: "deployment" | "tenant" | null
  /** The steps this user may edit, in order. */
  steps: SetupStep[]
  deployment: {
    completed_at: string | null
    online: boolean
    auto_update_enabled: boolean
    default_theme: "system" | "light" | "dark"
    default_menu_style: "standard" | "side"
  } | null
  tenant: {
    dismissed: boolean
    has_sites: boolean
    interests: string[]
    netbox_import: boolean
    /** What local IT may see in a tenant that chose local IT, else null. */
    site_access: SiteAccessSee | null
  } | null
  interest_choices: { id: string; label: string }[]
}

/** Getting started (GET /api/setup/checklist/, core/setup_checklist.py). */
export interface ChecklistItem {
  id: string
  title: string
  detail: string
  to: string
  docs: string
  done: boolean
}

export interface Checklist {
  items: ChecklistItem[]
  done: number
  total: number
  dismissed: boolean
}

// ─── Sites overview (docs/features/site-overview.md) ─────────────────────

/** A row of a site's Equipment tab (`/api/sites/<id>/equipment/`): a device,
 * a part, or an installed module (read only here). */
export interface SiteEquipmentRow {
  id: string
  kind: "device" | "part" | "module"
  group: "arriving" | "ready"
  name: string
  type: { id: string; name: string } | null
  part_id: string
  role: { id: string; name: string; color: string } | null
  status: StatusMini | null
  expected_on: string | null
  arrival: Arrival | null
  order_ref: string
  serial_number: string
  asset_tag: string
  rack: { id: string; name: string } | null
  position: number | null
  face: string
  location: { id: string; name: string } | null
  /** The device a part is on; null in stock. */
  device: { id: string; name: string } | null
  home: "port" | "bay" | "device" | "stock" | null
  /** No place in a rack yet, and of a type that takes one. */
  needs_position: boolean
  u_height: number
  half_width: boolean
  full_depth: boolean
  can_change: boolean
  /** On its way in a delivery the reader may view (arriving rows). */
  delivery?: DeliveryBadge | null
}

export interface SiteEquipmentGroup {
  /** All of them; `rows` holds the first 500. */
  count: number
  late: number
  rows: SiteEquipmentRow[]
}

export interface SiteEquipment {
  arriving: SiteEquipmentGroup
  ready: SiteEquipmentGroup
  /** Counted, not listed. Null when the reader may not view devices. */
  installed: { count: number; statuses: string[] } | null
  /** The device statuses that mean ready in this answer. */
  ready_statuses: string[]
  planned_devices_marked: boolean
  can_add: boolean
  add_max: number
}

/** A name of the Add planned preview, with what stands in its way. */
export interface SiteEquipmentName {
  name: string
  position: number | null
  rack_side: "" | "left" | "right"
  error: string | null
}

export type RiskLevel = "high" | "medium" | "low" | "no_data"

export type RiskCode =
  | "fix_first"
  | "critical_alerts"
  | "past_support"
  | "high_cves"
  | "violations"
  | "ending"
  | "past_coverage"
  | "capacity"
  | "few_versions"
  | "vulnerabilities_off"
  | "no_devices"
  | "not_visible"

export interface RiskReason {
  code: RiskCode
  level: RiskLevel
  /** How many - for `capacity`, the percentage used. */
  count: number | null
  /** Its list shows the same number. */
  linked: boolean
}

/** One site of `/api/sites/overview/`. A number is null where the reader may
 * not view what it counts. */
export interface SiteOverviewRow {
  id: string
  name: string
  region: { id: string; name: string } | null
  risk: { level: RiskLevel; reasons: RiskReason[] }
  cves: number | null
  fix_first: number | null
  devices: number | null
  devices_planned: number
  racks: number | null
  racks_planned: number
  capacity: { used: number; total: number; pct: number | null } | null
  arriving: {
    devices: number | null
    parts: number | null
    late_devices: number
    late_parts: number
    /** The earliest expected date of what is on its way. */
    first_expected_on: string | null
  }
  stock: number | null
  stock_planned: number
  alerts: number | null
  ending: number | null
  tasks: number | null
  coverage: { known: number; total: number } | null
  /** The site's address blocks; null where no prefix there is visible. */
  address_space?: SiteAddressSpace | null
  /** The numbers whose filtered list shows the same. */
  linked: string[]
}

export interface SiteAddressSpace {
  /** The first top-level block, IPv4 first. */
  first: string | null
  /** How many top-level blocks. */
  blocks: number
  family: 4 | 6 | null
  /** The share of the blocks split into smaller prefixes. */
  used_pct: number | null
  /** Each role's share, largest first; `size` as prefix lengths ("/19"). */
  roles: { id: string; name: string; color: string; size: string }[]
  /** Space held for later, as prefix lengths; out of the other figures. */
  reserved?: string
  /** Some of the blocks carry no role. */
  unlabelled: boolean
}

export interface SiteOverview {
  count: number
  results: SiteOverviewRow[]
  vulnerabilities_enabled: boolean
  /** A status offered to devices is marked planned. */
  planned_devices_marked: boolean
  installed_rack_statuses: string[]
  min_version_coverage_pct: number
}

// ─── Deliveries (docs/features/deliveries.md) ────────────────────────────

export type DeliveryState =
  "preparing" | "sent" | "partly_delivered" | "delivered" | "cancelled"

export type DeliveryItemState =
  "pending" | "missing" | "damaged" | "delivered" | "returned" | "removed"

export interface DeliveryPerson {
  id: number
  username: string
  display_name: string
}

/** A delivery's site; ``id`` is null once the site is deleted. */
export interface DeliverySite {
  id: string | null
  name: string
}

export interface Delivery {
  id: string
  numid: number | null
  display: string
  state: DeliveryState
  state_label: string
  destination: DeliverySite | null
  origin: DeliverySite | null
  supplier: string
  from_name: string
  to_name: string
  responsible: DeliveryPerson | null
  carrier: string
  tracking: string
  expected_on: string | null
  note: string
  sent_by: DeliveryPerson | null
  sent_at: string | null
  closed_by: DeliveryPerson | null
  closed_at: string | null
  declined: boolean
  reason: string
  arrival: "due" | "late" | null
  counts: {
    devices: number
    parts: number
    open: number
    delivered: number
    missing: number
    damaged: number
  }
  can: {
    edit: boolean
    send: boolean
    cancel: boolean
    confirm: boolean
    decline: boolean
    delete: boolean
  }
  /** In the list only: the last thing somebody did to it. */
  last_activity: { label: string; at: string; by: string | null } | null
  created_at: string
  updated_at: string
}

export interface DeliveryItemRow {
  id: string
  kind: "device" | "part"
  state: DeliveryItemState
  state_label: string
  note: string
  /** The device or part, when the reader may view it. */
  object_id: string | null
  name: string
  type: string
  serial_number: string
  asset_tag: string
  status: StatusMini | null
  /** Sent with its own status: confirming leaves status, serial and asset tag. */
  keeps_status: boolean
  can_change: boolean
  confirmed_by: DeliveryPerson | null
  confirmed_at: string | null
}

export interface DeliveryDetail extends Delivery {
  items: DeliveryItemRow[]
  /** Rows the reader may not view: counted, not named. */
  hidden: number
}

/** One line of what happened to a delivery (`…/activity/`), latest first. */
/** One line of what happened to something, with who was told: a delivery's
 * activity, a change set's. */
export interface ActivityLine {
  id: string
  kind: string
  label: string
  at: string
  by: ActivityActor | null
  text: string
  /** What they wrote: a reason, a note, a comment. */
  comment: string
  /** `short: false`: the values are long, only that it changed is said. */
  changes: {
    field: string
    label: string
    from: string
    to: string
    short?: boolean
  }[]
  told: {
    person: ActivityActor | null
    name: string
    /** Only for whoever may see it. */
    address: string
    bell: boolean
    mail:
      | ""
      | "sent"
      | "failed"
      | "no_address"
      | "turned_off"
      | "no_server"
      | "recent"
    mail_label: string
  }[]
  /** A mail to one of them failed. */
  failed: boolean
  /** Something a person wrote, that they may change. */
  note: { id: string; can_edit: boolean; edited_at?: string | null } | null
}

export interface DeliveryActivity extends ActivityLine {
  kind:
    | "made"
    | "sent"
    | "changed"
    | "confirmed"
    | "removed"
    | "declined"
    | "cancelled"
    | "closed"
    | "late"
    | "told"
    | "note"
  rows: {
    id: string
    kind: "device" | "part"
    name: string
    state: DeliveryItemState | "added"
    outcome: string
    note: string
    object_id: string | null
  }[]
  /** Rows the reader may not view: counted, not named. */
  hidden: number
  due: string | null
}

export interface ChangeSetActivity extends ActivityLine {
  kind:
    | ChangeSetEvent["kind"]
    | "made"
    | "reviewed"
    | "changed"
    | "told"
    | "comment"
  /** The change set that undid it or merged it again. */
  round: { id: string; name: string } | null
  /** The change a comment is about; no id once it was taken out. */
  about: { id: string | null; name: string } | null
}

export type ActivityActor = DeliveryPerson & { avatar?: UserAvatarInfo | null }

/** "On the way from X, due 3 Jan" on a device or an Equipment row. */
export interface DeliveryBadge {
  id: string
  numid: number | null
  from: string
  to: string
  due: string | null
  late: boolean
  state: DeliveryItemState | null
}

/** A row of a send preview: what happens, and what is in the way. */
export interface DeliverySendRow {
  id: string
  kind: "device" | "part"
  name: string | null
  blocked: string[]
  notes: string[]
}

export interface DeliverySendResult {
  rows: DeliverySendRow[]
  blocked: number
  from: string
  to: string
  status: { id: string; name: string } | null
  /** Who would be told at the destination. */
  told: { people: number; mailbox: boolean }
  checks_keep_running: boolean
  detail?: string
  delivery?: { id: string; numid: number | null; state: DeliveryState }
}

export interface DeliveryCard {
  deliveries: number
  devices?: number
  parts?: number
  to?: string[]
  /** The one delivery, when there is only one. */
  first?: string | null
}

export interface DeliveryContacts {
  users: DeliveryPerson[]
  groups: { id: number; name: string }[]
  mailbox: string
  /** Everybody told about deliveries to the site, local IT included. */
  told: number
  can_change: boolean
}

// ─── Blueprints (#542, docs/features/blueprints.md) ────────────────────────────

export type BlueprintParameterType =
  "text" | "integer" | "boolean" | "choice" | "prefix" | "ip" | "object"

/** What an `object` parameter picks. */
export type BlueprintObjectType =
  | "devicetype"
  | "devicerole"
  | "platform"
  | "rackrole"
  | "racktype"
  | "vlangroup"
  | "vrf"
  | "traytype"
  // Objects at the target site, not catalog rows.
  | "device"
  | "vlan"
  | "prefix"
  | "floorplan"

export interface BlueprintParameter {
  name: string
  type: BlueprintParameterType
  label: string
  help: string
  required: boolean
  default: string | number | boolean | null
  min?: number | null
  max?: number | null
  min_length?: number | null
  max_length?: number | null
  pattern?: string | null
  choices?: string[]
  object?: BlueprintObjectType
}

/** `{kind: count}`: rack, device, interface, cable, vlan, prefix, ip. */
export type BlueprintSummary = Partial<Record<string, number>>

export interface Blueprint {
  id: string
  numid: number | null
  name: string
  slug: string
  description: string
  body: string
  version: number
  parameters: BlueprintParameter[]
  summary: BlueprintSummary
  summary_text: string
  owning_site: { id: string; name: string } | null
  deployment_count: number
  /** Holds `deploy` on blueprints at all; the site is checked on review. */
  can_deploy: boolean
  created_at: string
  updated_at: string
}

export interface BlueprintWritePayload {
  name: string
  slug?: string
  description?: string
  body?: string
  /** Kept on the version this save writes, when it changes the body. */
  version_note?: string
  /** On create, under site separation: the owning site; null = global. */
  owning_site_id?: string | null
}

/** One saved body of a blueprint; `body` only on the one-version read. */
export interface BlueprintVersion {
  id: string
  version: number
  note: string
  created_by: { id: number; username: string; name: string } | null
  created_at: string
  /** Deployments whose body is this version's. */
  deployments: number
  current: boolean
  body?: string
}

export interface BlueprintVersionDiff {
  from: number
  to: number
  diff: string
  too_large: boolean
  added: number
  removed: number
}

/** What a body may hold, from blueprints/schema.py (GET kinds/). Field kinds:
 * `str`, `int`, `num`, `bool`, `catalog:<slug>`, `ref:<kind>`, `end`, `iface`. */
export interface BlueprintKinds {
  kinds: Record<
    string,
    { fields: Record<string, string>; required: string[]; label: string }
  >
  entry_keys: string[]
  /** The keys of an `include` entry: blueprint, as, version, values, … */
  include_keys?: string[]
  /** How deep includes nest. */
  max_depth?: number
  parameter_types: string[]
  parameter_keys: Record<string, string[]>
  parameter_common: string[]
  object_types: Record<string, string>
  port_kinds: string[]
  max_objects: number
  max_parameters: number
}

/** A body as plain values: what the builder edits. */
export interface BlueprintDocument {
  parameters: Record<string, unknown>
  objects: unknown[]
}

export interface BlueprintDump extends BlueprintCheck {
  body: string
}

export type BlueprintCaptureKind =
  "rack" | "device" | "interface" | "cable" | "vlan" | "prefix" | "ip"

export interface BlueprintCaptureAvailable {
  /** Null when the site is too large to count it. */
  counts: Record<BlueprintCaptureKind, number | null>
  max_objects: number
}

export interface BlueprintCapture {
  name: string
  description: string
  body: string
  counts: Partial<Record<BlueprintCaptureKind, number>>
  notes: string[]
  errors: BlueprintError[]
}

export interface BlueprintError {
  where: string
  message: string
}

export interface BlueprintCheck extends TemplateCheck {
  parameters: BlueprintParameter[]
  summary: BlueprintSummary
  summary_text: string
  errors: BlueprintError[]
  /** What doesn't stop it, such as a rack outside its floor plan. */
  warnings?: BlueprintError[]
}

/** One object of a review or an apply. `id` is set only after apply. */
export interface BlueprintPlanObject {
  kind: string
  ref: string
  where: string
  name: string
  /** `[label, value]` rows: "Type", "Rack", … */
  detail: [string, string][]
  errors: string[]
  id: string | null
  object_type: string
  /** New, adopted (there already, left as it is), an existing one it only
   * uses, or an existing one it changes (a port cabled). */
  role: BlueprintRowRole
  /** One line each: what it does to or with the object. */
  notes: string[]
  /** A clash with an object that could be adopted instead. */
  adoptable?: boolean
  /** A next-free value the run picked, or the one typed in its place. */
  picked?: { value: string; within: string; override: boolean }
  /** The include it came from (`closet1`, `closet1.inner`); "" for the
   * blueprint's own entries. */
  include?: string
}

/** One include of a review or a deployment: where its objects came from. */
export interface BlueprintIncludeGroup {
  /** `closet1`, or `closet1.inner` for one nested inside it. */
  path: string
  as: string
  slug: string
  name: string
  version: number
  depth: number
}

/** A blueprint that includes another (GET used-by/). */
export interface BlueprintUsedBy {
  id: string
  numid: number | null
  name: string
  slug: string
  version: number
}

export type BlueprintRowRole = "created" | "adopted" | "existing" | "changed"

export interface BlueprintPlan {
  ok: boolean
  /** Hand back on deploy; empty while the review has errors. */
  token: string
  errors: BlueprintError[]
  value_errors: Record<string, string>
  objects: BlueprintPlanObject[]
  summary: BlueprintSummary
  summary_text: string
  /** How many objects it adopts, changes, or only uses. */
  counts: Partial<Record<"adopted" | "changed" | "existing", number>>
  /** The blueprints it includes, in order. */
  includes?: BlueprintIncludeGroup[]
  /** What it makes, counted; empty while the review has errors. */
  parts: BlueprintParts
  /** Space, power, cooling and weight of the racks it fills. */
  checks: BlueprintRackCheck[]
}

/** What a deploy makes, counted: nothing it adopts or only uses. */
export interface BlueprintParts {
  devices: {
    manufacturer: string
    model: string
    count: number
    u_each: number
    u_total: number
  }[]
  /** By rack type; `type` is empty for a rack without one. */
  racks: {
    manufacturer: string
    type: string
    u_height: number
    count: number
  }[]
  cables: { type: string; length: string; length_unit: string; count: number }[]
}

export type BlueprintCheckKind =
  "space" | "power" | "cooling" | "weight" | "floor_plan"

/** One physical check of a rack: a warning (apply still allowed) or a
 * note that figures are missing. A rack the caller can't view has no id,
 * no kind and no figures. */
export interface BlueprintRackCheck {
  rack: { id: string | null; name: string }
  kind: BlueprintCheckKind | null
  level: "warning" | "info"
  text: string
  used: number | null
  limit: number | null
}

export interface BlueprintDeployResult extends BlueprintPlan {
  deployment: BlueprintDeployment
}

/** The 409 body: why, and the fresh review. */
export interface BlueprintConflict {
  detail: string
  reason: string
  plan: BlueprintPlan
}

export interface BlueprintDeploymentObject {
  kind: string
  ref: string
  object_type: string
  /** Null when the caller may not view it. */
  id: string | null
  name: string
  hidden: boolean
  exists: boolean
  role: "created" | "adopted" | "changed"
  /** The include it came from; "" for the blueprint's own entries. */
  include?: string
}

export type BlueprintDeploymentState = "planned" | "applied" | "removed"

export interface BlueprintDeployment {
  id: string
  numid: number | null
  blueprint: { id: string; name: string; version: number } | null
  blueprint_name: string
  blueprint_version: number
  site: { id: string; name: string }
  location: { id: string; name: string } | null
  values: Record<string, unknown>
  summary: BlueprintSummary
  summary_text: string
  cause: string
  created_by: { id: number; username: string; name: string } | null
  created_at: string
  state: BlueprintDeploymentState
  applied_at: string | null
  removed_at: string | null
  removed_by: { id: number; username: string; name: string } | null
  /** On one deployment only: the planned change it was staged as. */
  planned_change: {
    id: string
    title: string
    state: string
    task: string | null
    board: string | null
  } | null
  /** On one deployment only: whether the caller may start a removal. */
  can_remove: boolean
  object_count: number
  /** On one deployment only. */
  objects: BlueprintDeploymentObject[] | null
  /** On one deployment only: what it made, counted. */
  parts: BlueprintParts | null
  body: string
  /** The saved version this body is; on one deployment only. */
  version: { id: string; version: number } | null
  /** The blueprints it included, as deployed. */
  includes?: BlueprintIncludeGroup[]
  /** On one deployment: a newer version of its blueprint, or of a
   * blueprint it includes; null when it is up to date. */
  upgrade?: BlueprintUpgradeAvailable | null
  /** On one deployment: whether the caller may upgrade it. */
  can_upgrade?: boolean
  /** On one deployment: its open planned upgrade. */
  planned_upgrade?: {
    id: string
    title: string
    state: string
    version: number | null
    task: string | null
    board: string | null
  } | null
  /** On one deployment: its upgrades, newest first. */
  revisions?: BlueprintDeploymentRevision[] | null
}

export interface BlueprintUpgradeAvailable {
  /** The blueprint's current version. */
  to: number
  /** How many versions the deployment is behind. */
  behind: number
  /** Included blueprints with a newer version. */
  includes: { slug: string; name: string; from: number; to: number }[]
}

export interface BlueprintDeploymentRevision {
  id: string
  from_version: number
  to_version: number
  created_at: string
  created_by: { id: number; username: string; name: string } | null
  changes: { made?: number; changed?: number; removed?: number }
  cause: string
}

export type BlueprintUpgradeState =
  "new" | "changed" | "conflict" | "gone" | "same"

/** One field an upgrade writes: what is there and what the new version
 * says; `was` is what the old version said (a conflict only). */
export interface BlueprintUpgradeField {
  field: string
  label: string
  from: string
  to: string
  was?: string
}

/** One row of the upgrade review. */
export interface BlueprintUpgradeRow extends BlueprintPlanObject {
  /** The recorded object (matched or gone), or the step's `where` (new). */
  key: string
  state: BlueprintUpgradeState
  /** How it was matched when not by ref: `name` or `position`. */
  match: "" | "name" | "position"
  fields: BlueprintUpgradeField[]
  conflicts: BlueprintUpgradeField[]
  /** A conflict ticked to overwrite the hand edit. */
  overwrite?: boolean
  /** Gone: whether it may be deleted, whether it is ticked, and why not. */
  removable?: boolean
  remove?: boolean
  reasons?: string[]
  deleted?: boolean
}

export interface BlueprintUpgradePlan {
  ok: boolean
  token: string
  /** Why there is nothing to apply, when no row says. */
  problem: string
  errors: BlueprintError[]
  value_errors: Record<string, string>
  from_version: number
  to_version: number
  /** The settings to ask for: new ones, and ones the new version refuses. */
  parameters: BlueprintParameter[]
  /** The settings it will use: the kept ones and any given. */
  values: Record<string, unknown>
  rows: BlueprintUpgradeRow[]
  /** Existing objects the new rows use or change. */
  others: BlueprintPlanObject[]
  counts: Partial<Record<BlueprintUpgradeState, number>>
  summary: BlueprintSummary
  summary_text: string
  parts: BlueprintParts
  checks: BlueprintRackCheck[]
  includes?: BlueprintIncludeGroup[]
}

export interface BlueprintUpgradeConflict {
  detail: string
  reason: string
  plan: BlueprintUpgradePlan
}

/** One object in the removal review. */
export interface BlueprintRemovalItem {
  key: string
  kind: string
  object_type: string
  id: string | null
  name: string
  role: string
  reasons: string[]
  /** Changed since the deployment: may be ticked to delete anyway. */
  changed: boolean
  ticked: boolean
}

export interface BlueprintRemoval {
  state: BlueprintDeploymentState
  delete: BlueprintRemovalItem[]
  keep: BlueprintRemovalItem[]
  gone: BlueprintRemovalItem[]
  ok: boolean
  problem: string
  token: string
}

export interface BlueprintCompareObject {
  key: string
  kind: string
  object_type: string
  role: string
  id: string | null
  name: string
  state: "unchanged" | "changed" | "missing" | "hidden"
  changes: { field: string; label: string; expected: string; actual: string }[]
}

export interface BlueprintCompare {
  ok: boolean
  error: string
  state: BlueprintDeploymentState
  deployed_version: number
  blueprint_version: number | null
  objects: BlueprintCompareObject[]
  not_made: { kind: string; name: string }[]
  counts: Partial<
    Record<"unchanged" | "changed" | "missing" | "hidden" | "not_made", number>
  >
  differs: boolean
}

/** A deployment that made or adopted one object. */
export interface BlueprintDeploymentRef {
  id: string
  numid: number | null
  blueprint_name: string
  state: BlueprintDeploymentState
  site: string
  role: string
}

export interface BlueprintStageResult {
  deployment: BlueprintDeployment
  planned_change: {
    id: string
    title: string
    task: string | null
    board: string | null
  }
}

/** One row of tags of a tag rule; with a version, only for the hosts it fits. */
export interface TagRuleStep {
  id: string
  version: VersionCond | null
  tags: Tag[]
}

/** /api/tag-rules/: a rule that tags devices and VMs by what they have. */
export interface TagRule {
  id: string
  name: string
  description: string
  enabled: boolean
  object_types: string[]
  condition: ComplianceExpr
  refs: Record<string, ComplianceRef>
  steps: TagRuleStep[]
  /** The tag stays when the rule no longer matches. */
  keep: boolean
  /** The tag also goes where somebody set it by hand. */
  take_over: boolean
  runs_as_name: string
  /** The compliance rule made from it with "Also not allowed". */
  not_allowed: {
    id: string
    name: string
    severity: ComplianceSeverity
    enabled: boolean
  } | null
  /** Hosts with a tag of this rule, of those you may view. */
  hosts: number
  checked_at: string | null
  /** Why it stands still, or "". */
  error: string
  created_at: string
  updated_at: string
}

/** What a tag decides besides being shown. */
export interface TagUse {
  key: string
  label: string
  count: number
  /** It gives access: no rule may set the tag. */
  door: boolean
}

/** Response of POST /api/tag-rules/preview/. */
export interface TagRulePreview {
  tag: number
  untag: number
  not_checked: number
  error: string | null
  notes?: string[]
  hosts: {
    object_type: string
    id: string
    name: string
    site_name: string
    change: "tag" | "untag"
    tags: string[]
    found: string
  }[]
  uses: Record<string, TagUse[]>
}

export type TagRuleHostState = "tagged" | "not_checked" | "exception"
/** GET /api/tag-rules/<id>/hosts/: one page of one state. */
export interface TagRuleHosts {
  count: number
  counts: Record<TagRuleHostState, number>
  results: {
    object_type: string
    object_id: string
    object_repr: string
    site_name: string
    detail: string
    link: string
    tags: Tag[]
    since: string | null
  }[]
}

/** What a ready-made rule waits for before it can be switched on. */
export type ReadyMadeNeed =
  "" | "programs" | "versions" | "roles" | "names" | "eol"
/** GET /api/tag-rules/ready-made/: one question with one rule. */
export interface ReadyMadeUse {
  key: string
  kind: "programs" | "versions" | "days" | "fixed" | "missing" | "eol"
  /** What the days are of, such as "The newest update". */
  days_of: string
  name: string
  about: string
  info: string
  needs: ReadyMadeNeed
  /** What it asks for is known of no host yet: not read, its ports not scanned, or
   * no platform with end-of-life data. */
  waits: "" | "read" | "scan" | "platform"
  /** Hosts it hits; null when nobody knows or you may not see it. */
  hosts: number | null
  error: string
  /** The tag it proposes. Without an id there is no such tag yet. */
  tag: Pick<Tag, "name" | "color"> & Partial<Tag>
  rule: {
    id: string
    kind: "tag" | "compliance"
    name: string
    enabled: boolean
    /** Somebody edited it since it was added. */
    changed: boolean
    keep: boolean
    tags: Tag[]
    /** Hosts that have its tag now. */
    tagged: number
    not_allowed: ComplianceSeverity | null
  } | null
  /** You may switch it. */
  may: boolean
}
export interface ReadyMade {
  uses: ReadyMadeUse[]
  may_ban: boolean
}
export interface ReadyMadeOptions {
  programs: string[]
  versions: Record<string, string>
  roles: string[]
  names: string[]
  days: number | null
}
/** /api/tag-rules/ready-made/<key>/: its choices and what it hits with them. */
export interface ReadyMadeDetail {
  key: string
  needs: ReadyMadeNeed
  options: ReadyMadeOptions
  programs: {
    key: string
    label: string
    looks_for: string[]
    one_user: boolean
    proposed: string
    why: "" | "supported" | "faults"
    year: boolean
    hosts: number | null
  }[]
  place: {
    name: string
    about: string
    guessed: boolean
    ref: NonNullable<ComplianceField["ref"]>
    refs: Record<string, ComplianceRef>
  } | null
  hosts: { object_type: string; id: string; name: string; found: string }[]
  total: number | null
  not_checked: number
  error: string
}
