import { useCallback, useEffect, useRef, useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ModelPackDetail, SetupState, SetupStep } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMenuLook } from "@/lib/menu-look"
import { invalidateSiteViews } from "@/lib/site-cache"
import { useTheme } from "@/components/theme-provider"
import {
  afterSiteAccess,
  applySiteAccess,
  useSettled,
  useSiteAccessPreview,
} from "@/components/site-access/site-access"
import { directoryTaken } from "@/components/site-access/site-access-fields"
import {
  INTEGRATION_SETTINGS_KEY,
  afterIntegrationsSaved,
  getIntegrationSettings,
  putIntegrationSettings,
} from "@/components/settings/integration-catalog"

import {
  fieldErrorsOf,
  initialDraft,
  integrationsPatch,
  packsToStart,
  setupPatch,
  siteAccessRequest,
} from "./steps"
import type { SetupDraft } from "./steps"

export const SETUP_KEY = ["setup"] as const

export function fetchSetup() {
  return api<SetupState>("/api/setup/")
}

/**
 * The wizard's state: the server's view of what this user may edit, the
 * draft the steps fill in, where we are, and the save each step runs on
 * Continue. A save that fails keeps the step and fills `errors`.
 */
export function useSetup(open: boolean) {
  const qc = useQueryClient()
  const { mode: theme } = useTheme()
  const { style: menu } = useMenuLook()
  const state = useQuery({
    queryKey: SETUP_KEY,
    queryFn: fetchSetup,
    enabled: open,
  })
  const steps: SetupStep[] = state.data?.steps ?? ["welcome", "done"]
  const integrations = useQuery({
    queryKey: INTEGRATION_SETTINGS_KEY,
    queryFn: getIntegrationSettings,
    enabled: open && steps.includes("integrations"),
  })

  const [index, setIndex] = useState(0)
  const [draft, setDraft] = useState<SetupDraft>(() => initialDraft(undefined))
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)

  // Fill the draft from the server once per opening, so a re-run shows the
  // current values.
  const seeded = useRef(false)
  useEffect(() => {
    if (!open) {
      seeded.current = false
      setIndex(0)
      setErrors({})
      return
    }
    // After this opening's own fetch, not a cached answer from before.
    if (state.data && !state.isFetching && !seeded.current) {
      seeded.current = true
      setDraft(initialDraft(state.data))
    }
  }, [open, state.data, state.isFetching])

  const update = useCallback(
    (patch: Partial<SetupDraft>) => setDraft((d) => ({ ...d, ...patch })),
    []
  )

  const step = steps[Math.min(index, steps.length - 1)]

  // Directory groups are asked for once the typing pauses.
  const directory = useSettled(draft.directory)
  const accessRequest =
    open && step === "access"
      ? siteAccessRequest({ ...draft, directory }, state.data)
      : null
  const access = useSiteAccessPreview(accessRequest)

  const go = (i: number) => {
    setErrors({})
    setIndex(Math.max(0, Math.min(i, steps.length - 1)))
  }

  /** Save the current step; true when it may move on. */
  const save = async (): Promise<boolean> => {
    setErrors({})
    const patch = setupPatch(step, draft, state.data, { theme, menu })
    try {
      if (patch) {
        const next = await api<SetupState>("/api/setup/", {
          method: "POST",
          body: JSON.stringify(patch),
        })
        qc.setQueryData(SETUP_KEY, next)
        void qc.invalidateQueries({ queryKey: ["me"] })
        if (step === "welcome") {
          void qc.invalidateQueries({ queryKey: ["user-prefs"] })
          void qc.invalidateQueries({ queryKey: ["deployment-email"] })
        }
      }
      if (step === "site") await saveSite()
      if (step === "access" && accessRequest) {
        const result = await applySiteAccess(accessRequest)
        const made = result.groups.filter((g) => g.action === "create")
        update({
          madeGroups: [...draft.madeGroups, ...made.map((g) => g.name)],
        })
        afterSiteAccess(qc)
      }
      if (step === "library") return await savePacks()
      if (step === "integrations") {
        const ip = integrationsPatch(draft, integrations.data)
        if (ip) afterIntegrationsSaved(qc, await putIntegrationSettings(ip))
      }
      void qc.invalidateQueries({ queryKey: ["setup-checklist"] })
      return true
    } catch (e) {
      const fe = fieldErrorsOf(e, (e as { prefix?: string }).prefix ?? "")
      if (fe) setErrors(fe)
      // A field error shows by its field too; the toast says the step
      // did not save.
      apiErrorToast(e)
      return false
    }
  }

  const saveSite = async () => {
    const name = draft.siteName.trim()
    const code = draft.siteCode.trim()
    let site = draft.createdSite
    if (name && (!site || site.name !== name || (site.code ?? "") !== code)) {
      type Saved = { id: string; name: string; code: string }
      site = site
        ? await api<Saved>(`/api/sites/${site.id}/`, {
            method: "PATCH",
            body: JSON.stringify({ name, code }),
          })
        : await api<Saved>("/api/sites/", {
            method: "POST",
            body: JSON.stringify({ name, code }),
          })
      update({ createdSite: { id: site.id, name: site.name, code: site.code } })
      invalidateSiteViews(qc, [site.id])
      void qc.invalidateQueries({ queryKey: SETUP_KEY })
    }
    const loc = draft.locationName.trim()
    if (site && loc && loc !== draft.createdLocation) {
      try {
        await api("/api/locations/", {
          method: "POST",
          body: JSON.stringify({ name: loc, site_id: site.id }),
        })
      } catch (e) {
        throw Object.assign(e as object, { prefix: "location_" })
      }
      update({ createdLocation: loc })
    }
  }

  const savePacks = async (): Promise<boolean> => {
    const started = { ...draft.startedPacks }
    const failed: Record<string, string> = {}
    for (const id of packsToStart(draft)) {
      try {
        const row = await api<ModelPackDetail>(
          "/api/model-packs/library/install/",
          { method: "POST", body: JSON.stringify({ id, auto: true }) }
        )
        started[id] = row.id
      } catch (e) {
        failed[`pack:${id}`] = apiErrorToast(e)
      }
    }
    update({ startedPacks: started })
    void qc.invalidateQueries({ queryKey: ["model-packs"] })
    if (Object.keys(failed).length) {
      setErrors(failed)
      return false
    }
    return true
  }

  const next = async () => {
    if (step === "done") return
    setSaving(true)
    try {
      if (await save()) go(index + 1)
    } finally {
      setSaving(false)
    }
  }

  /** Finish or skip: never opens by itself again. */
  const complete = () =>
    api<SetupState>("/api/setup/complete/", { method: "POST" })
      .then((s) => {
        qc.setQueryData(SETUP_KEY, s)
        void qc.invalidateQueries({ queryKey: ["me"] })
        void qc.invalidateQueries({ queryKey: ["onboarding"] })
        void qc.invalidateQueries({ queryKey: ["setup-checklist"] })
      })
      .catch(() => {})

  return {
    state,
    integrations,
    steps,
    step,
    index,
    draft,
    update,
    errors,
    saving,
    access,
    /** Continue waits for the list of what it will make. */
    blocked:
      !!accessRequest &&
      (!access.ready ||
        directory !== draft.directory ||
        directoryTaken(access.data)),
    go,
    next,
    back: () => go(index - 1),
    skip: () => go(index + 1),
    complete,
  }
}

export type SetupController = ReturnType<typeof useSetup>
