import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { MapPin } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Paginated,
  Site,
  VirtPlaceQuestion,
  VirtualizationSource,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidateSiteViews } from "@/lib/site-cache"
import { useWorkingSet } from "@/lib/change-set"
import { Button } from "@/components/ui/button"
import { FormCombobox } from "@/components/forms"

type Places = {
  results: VirtPlaceQuestion[]
  may_answer: boolean
  may_create: boolean
}

/** One question per place whose site nobody has said yet. The answer is kept
 * as a placement rule, and the servers that waited go on by themselves. */
export function VirtPlaces({ source }: { source: VirtualizationSource }) {
  const query = useQuery({
    queryKey: ["virt-places", source.id, source.unplaced],
    queryFn: () =>
      api<Places>(`/api/virtualization-sources/${source.id}/places/`),
    enabled: source.unplaced.length > 0,
  })
  const data = query.data
  if (!source.unplaced.length || !data?.results.length) return null
  return (
    <div className="divide-y divide-border rounded-lg border border-border">
      {data.results.map((place) => (
        <PlaceQuestion
          key={`${place.scope}/${place.name}`}
          source={source}
          place={place}
          mayAnswer={data.may_answer}
          mayCreate={data.may_create}
        />
      ))}
    </div>
  )
}

/** "2 networks have no site yet", "1 VM and 2 networks have no site yet". */
function withoutSite({ count, networks }: VirtPlaceQuestion): string {
  // The last sync was before they were counted apart.
  if (networks === undefined) return "VMs or networks there have no site yet"
  const vms = count - networks
  const said = [
    vms && `${vms} VM${vms === 1 ? "" : "s"}`,
    networks && `${networks} network${networks === 1 ? "" : "s"}`,
  ].filter(Boolean)
  return `${said.join(" and ")} ${count === 1 ? "has" : "have"} no site yet`
}

function PlaceQuestion({
  source,
  place,
  mayAnswer,
  mayCreate,
}: {
  source: VirtualizationSource
  place: VirtPlaceQuestion
  mayAnswer: boolean
  mayCreate: boolean
}) {
  const qc = useQueryClient()
  const collecting = !!useWorkingSet()
  // A site that sounds like it is offered first; creating one comes second.
  const [siteId, setSiteId] = useState<string | null>(
    place.similar.length ? place.similar[0].id : null
  )
  const [locationId, setLocationId] = useState<string | null>(null)
  const sites = useQuery({
    queryKey: ["sites-picker"],
    queryFn: () => apiAll<{ id: string; name: string }>("/api/sites/?picker=1"),
    staleTime: 5 * 60_000,
    enabled: mayAnswer,
  })
  const locations = useQuery({
    queryKey: ["locations-picker", siteId],
    queryFn: () =>
      api<Paginated<{ id: string; name: string }>>(
        `/api/locations/?site=${siteId}&page_size=200`
      ),
    enabled: !!siteId,
    staleTime: 60_000,
  })
  const answer = useMutation({
    mutationFn: async (create: boolean) => {
      let site = siteId
      if (create) {
        const made = await api<Site>("/api/sites/", {
          method: "POST",
          // The site form's own starting values.
          body: JSON.stringify({ name: place.label, gateway_policy: "first" }),
        })
        invalidateSiteViews(qc, [made.id])
        void qc.invalidateQueries({ queryKey: ["sites-picker"] })
        site = made.id
        setSiteId(made.id)
      }
      return api(`/api/virtualization-sources/${source.id}/places/`, {
        method: "POST",
        body: JSON.stringify({
          scope: place.scope,
          name: place.name,
          site_id: site,
          location_id: create ? null : locationId,
        }),
      })
    },
    onSuccess: () => {
      toast.success(
        source.kind === "azure"
          ? "Site saved, sync started"
          : "Saved, the servers go on now"
      )
    },
    onError: (e) => apiErrorToast(e),
    onSettled: () => {
      for (const key of [
        "virtualization-source",
        "virt-places",
        "virt-placement-rules",
        "datalix-services",
      ])
        void qc.invalidateQueries({ queryKey: [key, source.id] })
    },
  })
  const one = place.count === 1
  // At Azure nothing waits: a VM or network without a site comes in anyway.
  const waiting =
    source.kind === "azure"
      ? withoutSite(place)
      : `${place.count} server${one ? "" : "s"} ${one ? "waits" : "wait"} for the answer`
  const siteName = sites.data?.results.find((s) => s.id === siteId)?.name

  return (
    <div className="flex flex-wrap items-end gap-3 px-4 py-3">
      <div className="mr-auto min-w-64 self-center">
        <div className="flex items-center gap-2 text-sm font-medium">
          <MapPin className="h-4 w-4 text-muted-foreground" />
          Where is {place.label}?
        </div>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {collecting
            ? "Leave the change set to answer this."
            : mayAnswer
              ? `${waiting}.`
              : `${waiting}. Somebody who may change this source can give it.`}
        </p>
      </div>
      {mayAnswer && !collecting && (
        <>
          {mayCreate && place.similar.length === 0 && !siteId && (
            <Button
              disabled={answer.isPending}
              writes="POST /api/virtualization-sources/{}/places/"
              onClick={() => answer.mutate(true)}
            >
              {answer.isPending ? "Saving…" : `Create site “${place.label}”`}
            </Button>
          )}
          <div className="w-52">
            <FormCombobox
              label="Site"
              value={siteId}
              onChange={(v) => {
                setSiteId(v)
                setLocationId(null)
              }}
              placeholder={
                mayCreate && !place.similar.length
                  ? "Or pick one you have"
                  : "Pick a site"
              }
              options={(sites.data?.results ?? []).map((s) => ({
                value: s.id,
                label: s.name,
              }))}
              searchPlaceholder="Search sites…"
              emptyText="No sites."
            />
          </div>
          {siteId && !!locations.data?.results.length && (
            <div className="w-44">
              <FormCombobox
                label="Location"
                value={locationId}
                onChange={setLocationId}
                placeholder="Whole site"
                noneLabel="Whole site"
                options={locations.data.results.map((l) => ({
                  value: l.id,
                  label: l.name,
                }))}
                searchPlaceholder="Search locations…"
                emptyText="No locations."
              />
            </div>
          )}
          {siteId && (
            <Button
              disabled={answer.isPending}
              writes="POST /api/virtualization-sources/{}/places/"
              onClick={() => answer.mutate(false)}
            >
              {answer.isPending ? "Saving…" : `Use ${siteName ?? "this site"}`}
            </Button>
          )}
          {mayCreate && place.similar.length > 0 && (
            <Button
              variant="outline"
              disabled={answer.isPending}
              writes="POST /api/virtualization-sources/{}/places/"
              onClick={() => answer.mutate(true)}
            >
              Create “{place.label}”
            </Button>
          )}
        </>
      )}
    </div>
  )
}
