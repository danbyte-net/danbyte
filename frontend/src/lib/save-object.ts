import { useNavigate, useRouterState } from "@tanstack/react-router"
import { useQueryClient } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { useWorkingSet } from "@/lib/change-set"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { isSafeReturn } from "@/lib/return-to"
import { patchVersioned, SaveStopped } from "@/lib/edit-conflict"
import { askPlanDetails } from "@/components/planning/plan-details-store"

/**
 * The one sanctioned object write.
 *
 * Every form in Danbyte ends the same way - build the complete payload, then
 * `PATCH` it if editing or `POST` it if creating. `useSaveObject()` replaces
 * those two calls with one, and that single seam is what lets **planning reuse
 * the real edit forms**: when the route carries `?plan=<taskId>`, the payload is
 * recorded on that task as a planned change instead of being written.
 *
 * The form learns nothing about planning. It calls `saveObject(...)`, and in
 * plan mode the helper reports the outcome itself and throws `PlanStaged`, which
 * `useFieldErrors().handleApiError` recognises as "not a failure" so no toast
 * fires and `onSaved` never runs.
 */

/** Thrown after a planned change is recorded, to stop the form's success path.
 *  Not an error the user should ever see - see `useFieldErrors`. */
export class PlanStaged extends SaveStopped {
  /** False when the plan-details dialog was closed and nothing was staged. */
  readonly recorded: boolean
  constructor(recorded = true) {
    super("Change planned")
    this.name = "PlanStaged"
    this.recorded = recorded
  }
}

/** Object types whose forms go through `useSaveObject`, so plan mode can be
 *  offered for them.
 *
 *  This is a **fail-safe**, not a feature flag: a form that still writes
 *  directly must never be reachable in plan mode, or saving it would change the
 *  live object while the banner promised nothing would be written. Add a type
 *  here only once its form is migrated - `save-object.test.ts` checks that every
 *  entry has one.
 *
 *  Deliberate absences: `api.cable`, whose payload carries `a`/`b` termination
 *  arrays rather than plain writable fields; anything whose "form" is a
 *  multi-step wizard; tags, whose integer primary keys a planned change cannot
 *  reference (`object_id` is a UUID column); and users, groups and
 *  permissions, which the server refuses to plan - they are changed directly. */
export const PLAN_CAPABLE: ReadonlySet<string> = new Set([
  "api.aggregate",
  "api.application",
  "api.applicationgroup",
  "api.asn",
  "api.cabinet",
  "api.cabinetrole",
  "api.cabinettype",
  "api.cabletype",
  "api.traytype",
  "api.circuit",
  "api.circuittermination",
  "api.circuittype",
  "api.cluster",
  "api.clustergroup",
  "api.clustertype",
  "api.configbundle",
  "api.configcontext",
  "api.consoleport",
  "api.consoleserverport",
  "api.contact",
  "api.contactgroup",
  "api.contactrole",
  "api.coolingfeed",
  "api.coolingsource",
  "api.device",
  "api.devicerole",
  "api.devicetype",
  "api.devicetypeservice",
  "api.exporttemplate",
  "api.fhrpgroup",
  "api.floorplan",
  "api.floortiletype",
  "api.frontport",
  "api.interface",
  "api.inventoryitem",
  "api.ipaddress",
  "api.iprange",
  "api.iosystem",
  "api.iprole",
  "api.prefixrole",
  "api.ipsecprofile",
  "api.location",
  "api.locationtype",
  "api.areatype",
  "api.buildingmaterial",
  "api.sensitivitylabel",
  "api.macaddress",
  "api.manufacturer",
  "api.module",
  "api.moduleinterfacetemplate",
  "api.modulepowerporttemplate",
  "api.moduletype",
  "api.platform",
  "api.platformgroup",
  "api.powerfeed",
  "api.poweroutlet",
  "api.powerpanel",
  "api.powerport",
  "api.prefix",
  "api.provider",
  "api.providernetwork",
  "api.rack",
  "api.rackrole",
  "api.racktype",
  "api.racktypeaccessory",
  "api.rearport",
  "api.region",
  "api.rir",
  "api.room",
  "api.routetarget",
  "api.service",
  "api.servicetemplate",
  "api.site",
  "api.station",
  "api.status",
  "api.tunnel",
  "api.tunnelgroup",
  "api.tunneltermination",
  "api.virtualchassis",
  "api.virtualmachine",
  "api.vlan",
  "api.vlangroup",
  "api.vminterface",
  "api.vrf",
  "api.wirelesslan",
  "api.wirelesslangroup",
  "api.zone",
  "routing.prefixlist",
  "routing.community",
  "routing.communitylist",
  "routing.aspathlist",
  "routing.routingpolicy",
  "routing.routingkeychain",
  "routing.bfdprofile",
  "routing.rpkicache",
  "routing.roa",
  "routing.ethernetsegment",
  "routing.ldpinstance",
  "routing.staticroute",
  "routing.bgpinstance",
  "routing.bgpaddressfamily",
  "routing.bgppeergroup",
  "routing.bgpsession",
  "routing.ospfarea",
  "routing.ospfinstance",
  "routing.ospfinterface",
  "routing.isisinstance",
  "routing.isisinterface",
  "routing.eigrpinstance",
  "routing.eigrpinterface",
  "core.tenant",
  "core.tenantgroup",
  "customization.customfield",
  "customization.customfieldgroup",
  "integrations.automationtarget",
  "integrations.webhook",
])

export function isPlanCapable(objectType: string): boolean {
  return PLAN_CAPABLE.has(objectType)
}

/** `?plan=` without a task: the change stands on its own. */
export const PLAN_NO_TASK = "new"

/** Plan mode, or null in normal editing. `taskId` is the task the change
 *  starts in - null when planned without one (`?plan=new`).
 *
 *  Both ids ride in the URL because an entry point from a task knows them and
 *  the helper needs the board to navigate back to the task afterwards. */
export function usePlanTarget(): {
  taskId: string | null
  boardId: string | null
} | null {
  // Read the LOCATION's search, not the route's validated search. A route that
  // validates its own params returns only those, which would silently drop
  // `plan` - and a form that thinks it isn't planning writes to the live object
  // while the banner promises it won't. The location is unfiltered.
  const search = useRouterState({
    select: (state) => state.location.search as Record<string, unknown>,
  })
  // In a change set the save goes there; a change is not planned twice.
  const collecting = !!useWorkingSet()
  const plan = !collecting && typeof search.plan === "string" ? search.plan : ""
  const boardId = typeof search.planBoard === "string" ? search.planBoard : ""
  if (!plan) return null
  if (plan === PLAN_NO_TASK) return { taskId: null, boardId: null }
  return boardId ? { taskId: plan, boardId } : null
}

/** Search params that put a form into plan mode. Routes that support planning
 *  allow-list these in `validateSearch`. */
export interface PlanSearch {
  plan?: string
  planBoard?: string
}

/** Pull plan params off a route's raw search, for `validateSearch`. */
export function planSearch(s: Record<string, unknown>): PlanSearch {
  return {
    ...(typeof s.plan === "string" ? { plan: s.plan } : {}),
    ...(typeof s.planBoard === "string" ? { planBoard: s.planBoard } : {}),
  }
}

export interface SaveObjectArgs {
  /** RBAC/registry label, e.g. "api.device". */
  objectType: string
  /** List endpoint with a trailing slash, e.g. "/api/devices/". */
  endpoint: string
  /** Present = update, absent = create. */
  id?: string
  /** The object the form was filled from. Its version goes along, so the save
   *  warns instead of putting back what somebody else changed meanwhile. */
  base?: unknown
  payload: unknown
  /** Create-only: forms that expand a name range stage one create per name, so
   *  planning `eth[0-3]` records four new interfaces, not one. */
  names?: string[]
  /** Field the names fan out over. Defaults to "name". */
  nameField?: string
  /** Create-only, and takes precedence over `names`: the complete bodies a range
   *  would have created, for forms whose range advances more than the name -
   *  front ports step the rear strand too. Ignored outside plan mode, where the
   *  form still posts them one at a time so a clash names the offender. */
  bodies?: unknown[]
}

export function useSaveObject(opts: { stay?: boolean } = {}) {
  const plan = usePlanTarget()
  const nav = useNavigate()
  const qc = useQueryClient()
  // A form opened with `?from=` (the device edit page's Add IP) goes back
  // there once the change is planned, like a real save does.
  const from = useRouterState({
    select: (state) => (state.location.search as Record<string, unknown>).from,
  })

  return async function saveObject<T>({
    objectType,
    endpoint,
    id,
    base,
    payload,
    names,
    nameField = "name",
    bodies,
  }: SaveObjectArgs): Promise<T> {
    if (plan) {
      const body = payload as Record<string, unknown>
      const staged =
        !id && bodies && bodies.length
          ? bodies
          : !id && names && names.length > 1
            ? names.map((n) => ({ ...body, [nameField]: n }))
            : [body]
      const details = await askPlanDetails(
        { taskId: plan.taskId, boardId: plan.boardId },
        staged.length
      )
      // Closed without saving: stay on the form, nothing recorded.
      if (!details) throw new PlanStaged(false)
      for (const one of staged) {
        await api("/api/planning/planned-changes/", {
          method: "POST",
          body: JSON.stringify({
            task: details.taskId,
            kind: id ? "update" : "create",
            object_type: objectType,
            ...(id ? { object_id: id } : {}),
            payload: one,
            title: details.title,
            planned_for: details.plannedFor || null,
            responsible: details.responsible,
          }),
        })
      }
      qc.invalidateQueries({ queryKey: ["planning-tasks"] })
      qc.invalidateQueries({ queryKey: ["planned"] })
      qc.invalidateQueries({ queryKey: ["planned-changes-map"] })
      // The per-object query behind the field marks (PendingFieldsProvider) -
      // without this, a detail page kept showing its pre-plan marks until the
      // cache aged out.
      qc.invalidateQueries({ queryKey: ["planned-changes-for"] })
      toast.success(
        staged.length > 1
          ? `${staged.length} changes planned`
          : "Change planned - nothing written yet"
      )
      // `stay`: the caller keeps the person where they are (a dialog on an
      // edit page with unsaved typing). Else back to `from`, else to the task
      // with its sheet open, else to the object's Planning tab, else to the
      // Planned list - so the staged change is right there.
      const detail = OBJECT_DETAIL_ROUTES[objectType]
      if (opts.stay) {
        // The caller stays put; the toast above is the confirmation.
      } else if (isSafeReturn(from)) {
        nav({ href: from })
      } else if (details.taskId && details.boardId) {
        nav({
          to: "/planning/$boardId",
          params: { boardId: details.boardId },
          search: { task: details.taskId },
        })
      } else if (id && detail) {
        nav({
          to: detail.replace("$id", id),
          search: { tab: "planning" },
        } as never)
      } else {
        nav({ to: "/planning" })
      }
      throw new PlanStaged()
    }

    if (id) {
      const saved = await patchVersioned<T>(`${endpoint}${id}/`, payload, base)
      invalidateObjectQueries(qc, id)
      return saved
    }
    return api<T>(endpoint, {
      method: "POST",
      body: JSON.stringify(payload),
    })
  }
}

/** Whether a query is keyed by the object. Users, groups and tags have number
 *  ids, which some keys hold as a number and the route as text. */
export function isAbout(key: readonly unknown[], id: string): boolean {
  return key.some(
    (k) => k === id || (typeof k === "number" && String(k) === id)
  )
}

/**
 * Every cached query keyed by the object - its detail page, the edit form's
 * seed, the tabs that list by it - is stale the moment the object is written.
 * Forms invalidate their list keys; this covers the per-object keys they leave
 * out, which otherwise hand the edit form its pre-save copy for the staleTime
 * window, so the next save writes the old values straight back.
 */
export function invalidateObjectQueries(qc: QueryClient, id: string) {
  void qc.invalidateQueries({ predicate: (q) => isAbout(q.queryKey, id) })
}
